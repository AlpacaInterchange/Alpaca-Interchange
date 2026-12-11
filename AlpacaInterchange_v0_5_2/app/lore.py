"""Lorebooks: reading them, indexing the Lore folder, and deciding which
entries are live on a given turn.

The on-disk format is the one JanitorAI and SillyTavern export - a book object
carrying `entries`, each entry a set of trigger keys and a block of text to
push into the prompt when they fire. Three layouts of the same idea are read
here without asking which one you have:

    {"entries": {"1": {...}, "2": {...}}}   JanitorAI / SillyTavern World Info
    {"entries": [ {...}, {...} ]}           Character Card V3 `character_book`
    [ {...}, {...} ]                        a bare list of entries

Files are only ever read by the scanner. Editing a book through the interface
writes it back in the same shape it arrived in, keeping the previous version
beside it, exactly as the card editor does.
"""

import hashlib
import json
import random
import re
import uuid as uuidlib
from pathlib import Path

from . import config, db, relocate

# Messages scanned for trigger words when a book does not say. JanitorAI books
# usually carry their own scan_depth; this only covers the ones that do not.
DEFAULT_SCAN_DEPTH = 2

# Share of the prompt budget lore may take when a book sets no token budget of
# its own. Lore that crowds out the conversation is worse than lore that does
# not fire, so this is deliberately modest.
DEFAULT_BUDGET_SHARE = 0.15

# A recursion pass lets an entry's own text trigger further entries. Books
# written for JanitorAI set recursion_depth on each entry; 1 means "no
# recursion", which is the common case.
MAX_RECURSION = 4

POSITIONS = ("before_char", "after_char")


# ---------------------------------------------------------------- parsing


def _as_list(value) -> list[str]:
    """Keys arrive as a list, a comma-separated string, or a lone string."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
        return out
    return []


def _as_int(value, fallback: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _as_bool(value, fallback: bool = False) -> bool:
    if value is None:
        return fallback
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return fallback


def _position(value) -> str:
    """Normalise the many spellings of "before or after the character block".

    SillyTavern writes 0/1 and `before_char`/`after_char`; V3 writes
    `before_char`/`after_char`; some exports write `top`/`bottom`.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "before_char" if int(value) == 0 else "after_char"
    text = str(value or "").strip().lower()
    if text in ("0", "before_char", "before", "top", "before_character"):
        return "before_char"
    if text in ("1", "after_char", "after", "bottom", "after_character"):
        return "after_char"
    return "before_char"


def normalise_entry(raw: dict, index: int) -> dict:
    """One lorebook entry, in the shape the activation pass expects.

    Every field a JanitorAI export carries is preserved, including the
    misspelled `stiched_*` group, because a book edited here has to be
    readable by JanitorAI again afterwards.
    """
    keys = _as_list(raw.get("keys")) or _as_list(raw.get("key"))
    # V3 spells them `keys` and `secondary_keys`; older SillyTavern exports use
    # `key` and `keysecondary`.
    secondary = (_as_list(raw.get("secondary_keys"))
                 or _as_list(raw.get("keysecondary")))

    content = raw.get("content")
    if not isinstance(content, str):
        content = str(content or "")

    order = _as_int(raw.get("insertion_order"), _as_int(raw.get("order"), 100))

    return {
        "id": _as_int(raw.get("id"), index),
        "name": (raw.get("name") or raw.get("comment")
                 or (keys[0] if keys else f"entry {index}")),
        "keys": keys,
        "secondary_keys": secondary,
        "exclude_keys": _as_list(raw.get("exclude_keys")),
        "content": content,
        "enabled": _as_bool(raw.get("enabled"), True),
        "constant": _as_bool(raw.get("constant"), False),
        "selective": _as_bool(raw.get("selective"), False),
        # SillyTavern's four-way logic, kept verbatim:
        #   0 AND ANY   1 NOT ALL   2 NOT ANY   3 AND ALL
        "selective_logic": _as_int(raw.get("selective_logic"), 0),
        "case_sensitive": _as_bool(raw.get("case_sensitive"), False),
        "position": _position(raw.get("position")),
        "insertion_order": order,
        "probability": max(0, min(100, _as_int(raw.get("probability"), 100))),
        "recursion_depth": max(1, min(MAX_RECURSION,
                                      _as_int(raw.get("recursion_depth"), 1))),
        "token_budget": _as_int(raw.get("token_budget"),
                                _as_int(raw.get("budget"), 0)),
        # Stitching: this entry rides along whenever the entry it names fires.
        "stiched_to": _as_int(raw.get("stiched_to"),
                              _as_int(raw.get("stitched_to"), -1)),
        "stiched_position": _position(raw.get("stiched_position")
                                      or raw.get("stitched_position")
                                      or "after_char"),
        "stiched_insertion_order": _as_int(
            raw.get("stiched_insertion_order"),
            _as_int(raw.get("stitched_insertion_order"), 0),
        ),
    }


def looks_like_lorebook(raw) -> bool:
    """Whether a file in the Lore folder is a lorebook at all.

    An `entries` key is the test, present but empty included - a book you have
    just created and not written yet is still a book. Anything without one is
    some other JSON that happens to be sitting in the folder, and is left
    alone rather than indexed as an empty lorebook.
    """
    if isinstance(raw, list):
        return True
    if not isinstance(raw, dict):
        return False
    for candidate in (raw, raw.get("character_book"),
                      (raw.get("data") or {}).get("character_book")
                      if isinstance(raw.get("data"), dict) else None):
        if isinstance(candidate, dict) and isinstance(
            candidate.get("entries"), (dict, list)
        ):
            return True
    return False


def parse(raw) -> dict:
    """A lorebook file, in any of the three layouts, as one book dictionary."""
    entries_raw: list = []
    head: dict = {}

    if isinstance(raw, list):
        entries_raw = [e for e in raw if isinstance(e, dict)]
    elif isinstance(raw, dict):
        head = raw
        # A V3 card hands its book over inside `character_book`.
        if isinstance(raw.get("character_book"), dict):
            head = raw["character_book"]
        elif isinstance(raw.get("data"), dict) and \
                isinstance(raw["data"].get("character_book"), dict):
            head = raw["data"]["character_book"]

        found = head.get("entries")
        if isinstance(found, dict):
            # Keyed by string index. Sort numerically where possible so the
            # authored order survives, rather than "10" landing before "2".
            def sort_key(item):
                try:
                    return (0, int(item[0]))
                except (TypeError, ValueError):
                    return (1, 0)

            entries_raw = [value for _, value in sorted(found.items(), key=sort_key)
                           if isinstance(value, dict)]
        elif isinstance(found, list):
            entries_raw = [e for e in found if isinstance(e, dict)]

    entries = [normalise_entry(entry, index)
               for index, entry in enumerate(entries_raw, start=1)]

    return {
        "name": (head.get("name") or "").strip(),
        "description": (head.get("description") or "").strip(),
        "scan_depth": _as_int(head.get("scan_depth"), DEFAULT_SCAN_DEPTH),
        "token_budget": _as_int(head.get("token_budget"), 0),
        # The book's own setting wins when it states one. When it does not -
        # which is every JanitorAI export, since the depth lives on the
        # entries there - it starts at whatever the deepest entry asks for, so
        # an imported book recurses as its author intended. Editing the number
        # here is then authoritative in both directions.
        "recursion": max(1, min(MAX_RECURSION, _as_int(
            head.get("recursion"),
            max((_as_int(e.get("recursion_depth"), 1) for e in entries),
                default=1),
        ))),
        "whole_words": _as_bool(head.get("whole_words"), True),
        "uuid": (head.get("uuid") or "").strip(),
        "entries": entries,
    }


def to_file(book: dict) -> dict:
    """A book dictionary back in the JanitorAI export shape.

    Entries are written as a string-keyed object rather than a list, which is
    what JanitorAI itself produces and what its importer expects.
    """
    entries = {}
    for index, entry in enumerate(book.get("entries") or [], start=1):
        payload = dict(entry)
        # JanitorAI reads `key` as the display key and `keys` as the trigger
        # list. Both are written so a round trip through this editor loses
        # nothing on the way back.
        payload["key"] = entry["keys"][0] if entry.get("keys") else entry.get("name", "")
        payload["order"] = entry.get("insertion_order", index)
        entries[str(index)] = payload

    return {
        "name": book.get("name") or "",
        "description": book.get("description") or "",
        "scan_depth": book.get("scan_depth") or DEFAULT_SCAN_DEPTH,
        "token_budget": book.get("token_budget") or 0,
        "recursion": book.get("recursion") or 1,
        "whole_words": bool(book.get("whole_words", True)),
        "uuid": book.get("uuid") or "",
        "extensions": {},
        "entries": entries,
    }


# ---------------------------------------------------------------- matching


def _normalise_text(text: str, lower: bool) -> str:
    """Flatten punctuation to spaces, collapse whitespace, pad with spaces.

    The padding is what makes whole-word matching a plain substring test: a
    key wrapped in spaces can only match on word boundaries. It is the
    approach the JanitorAI scripting guide teaches, and it is what stops a key
    like "no" from firing on every "know" in the conversation.

    Punctuation has to go for the same reason. Without it, "Yes, Mistress."
    contains "mistress." and not " mistress ", so a perfectly ordinary
    sentence would fail to trigger the entry written for it. Apostrophes and
    hyphens survive, because keys like "kid's" and "non-binary" need them.
    """
    cleaned = (text or "").lower() if lower else (text or "")
    cleaned = re.sub(r"[^\w'\-]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return f" {cleaned} "


class Window:
    """The text trigger keys are searched in, in both cases.

    Both are built once per book rather than per key: almost every entry is
    case-insensitive, but an entry that asks for case sensitivity has to be
    matched against text that was never folded.
    """

    __slots__ = ("lower", "exact")

    def __init__(self, text: str):
        self.lower = _normalise_text(text, lower=True)
        self.exact = _normalise_text(text, lower=False)

    def extend(self, text: str) -> "Window":
        return Window(f"{self.exact} {text}")


def _key_matches(key: str, window: Window, whole_words: bool,
                 case_sensitive: bool) -> bool:
    probe = key if case_sensitive else key.lower()
    # A key is normalised the same way the text was, so a key written with
    # punctuation - "what happens?", "i want to." - still lines up with it.
    probe = re.sub(r"[^\w'\-]+", " ", probe)
    probe = re.sub(r"\s+", " ", probe).strip()
    if not probe:
        return False

    haystack = window.exact if case_sensitive else window.lower
    if whole_words:
        return f" {probe} " in haystack
    return probe in haystack


def _any_match(keys: list[str], window: Window, whole_words: bool,
               case_sensitive: bool) -> bool:
    return any(_key_matches(k, window, whole_words, case_sensitive)
               for k in keys)


def _all_match(keys: list[str], window: Window, whole_words: bool,
               case_sensitive: bool) -> bool:
    return bool(keys) and all(
        _key_matches(k, window, whole_words, case_sensitive) for k in keys
    )


def _selective_ok(entry: dict, haystack: Window, whole_words: bool) -> bool:
    """Apply the secondary-key logic once a primary key has matched."""
    secondary = entry["secondary_keys"]
    if not entry["selective"] or not secondary:
        return True

    case = entry["case_sensitive"]
    logic = entry["selective_logic"]
    if logic == 1:      # NOT ALL
        return not _all_match(secondary, haystack, whole_words, case)
    if logic == 2:      # NOT ANY
        return not _any_match(secondary, haystack, whole_words, case)
    if logic == 3:      # AND ALL
        return _all_match(secondary, haystack, whole_words, case)
    return _any_match(secondary, haystack, whole_words, case)  # 0, AND ANY


# ---------------------------------------------------------------- activation


def _scan_text(messages: list[dict], depth: int, extra: str = "") -> Window:
    """The window trigger keys are searched in.

    Only the newest `depth` messages, which is what scan_depth means: lore
    fires on what is being talked about now, not on something mentioned once
    forty turns ago.
    """
    recent = messages[-depth:] if depth > 0 else []
    body = "\n".join((m.get("content") or "") for m in recent)
    if extra:
        body = f"{body}\n{extra}"
    return Window(body)


def _roll(seed_parts: tuple, probability: int) -> bool:
    """A stable dice roll for one entry on one turn.

    Seeded rather than free-running so the same turn always makes the same
    decision. Without that the context meter would disagree with the prompt
    that actually gets sent, and re-opening a chat would silently change what
    the character knows.
    """
    if probability >= 100:
        return True
    if probability <= 0:
        return False
    rng = random.Random(hash(seed_parts) & 0xFFFFFFFF)
    return rng.randint(1, 100) <= probability


def activate(books: list[dict], messages: list[dict], seed: object = 0,
             extra_text: str = "") -> dict:
    """Work out which entries are live, and in what order.

    Returns the entries split by where they want to sit, plus a report of what
    fired and why - which is what the chat view shows so a book can be
    debugged without guessing.
    """
    fired: list[dict] = []
    report: list[dict] = []

    for book in books:
        if not book.get("enabled", True):
            continue
        entries = book.get("entries") or []
        whole_words = bool(book.get("whole_words", True))
        depth = _as_int(book.get("scan_depth"), DEFAULT_SCAN_DEPTH)
        haystack = _scan_text(messages, depth, extra_text)

        # Recursion: an activated entry's own text joins the search window
        # between passes, so a book can chain one fact into another. The
        # book's setting is the authority - see parse() for where it comes
        # from on an import that does not state one.
        passes = max(1, min(MAX_RECURSION, _as_int(book.get("recursion"), 1)))

        chosen: dict[int, dict] = {}
        for depth_index in range(passes):
            # Collected and folded in at the end of the pass rather than as
            # each one fires. Extending the window mid-pass would let a single
            # pass chain arbitrarily deep, which makes the setting above mean
            # nothing at all.
            new_text: list[str] = []
            added = False
            for entry in entries:
                if entry["id"] in chosen or not entry["enabled"]:
                    continue

                why = None
                if entry["constant"]:
                    why = "always on"
                elif entry["keys"]:
                    if _any_match(entry["keys"], haystack, whole_words,
                                  entry["case_sensitive"]):
                        why = "keyword"

                if not why:
                    continue
                # A recursion pass may only add entries that recursion is
                # allowed to reach.
                if depth_index > 0 and entry["recursion_depth"] <= depth_index:
                    continue

                if entry["exclude_keys"] and _any_match(
                    entry["exclude_keys"], haystack, whole_words,
                    entry["case_sensitive"]
                ):
                    report.append({"name": entry["name"], "fired": False,
                                   "why": "excluded"})
                    continue

                if why == "keyword" and not _selective_ok(entry, haystack,
                                                          whole_words):
                    report.append({"name": entry["name"], "fired": False,
                                   "why": "secondary keys"})
                    continue

                if not _roll((seed, book.get("uuid", ""), entry["id"]),
                             entry["probability"]):
                    report.append({"name": entry["name"], "fired": False,
                                   "why": f"probability {entry['probability']}%"})
                    continue

                chosen[entry["id"]] = entry
                report.append({"name": entry["name"], "fired": True, "why": why})
                added = True

                if depth_index + 1 < passes:
                    new_text.append(entry["content"])

            if not added:
                break
            if new_text:
                haystack = haystack.extend(" ".join(new_text))

        # Stitched entries ride in on their host, at their own position and
        # order rather than the host's.
        by_id = {e["id"]: e for e in entries}
        for entry in list(chosen.values()):
            target = entry.get("stiched_to", -1)
            if target is None or target < 0:
                continue
            partner = by_id.get(target)
            if partner and partner["id"] not in chosen and partner["enabled"]:
                rider = dict(partner)
                rider["position"] = entry["stiched_position"]
                rider["insertion_order"] = entry["stiched_insertion_order"]
                chosen[partner["id"]] = rider
                report.append({"name": partner["name"], "fired": True,
                               "why": f"stitched to {entry['name']}"})

        for entry in chosen.values():
            item = dict(entry)
            item["book"] = book.get("title") or book.get("name") or "lore"
            item["book_budget"] = _as_int(book.get("token_budget"), 0)
            fired.append(item)

    # Lowest insertion_order first, which is the convention every one of these
    # formats shares: a low number means "closer to the character".
    fired.sort(key=lambda e: (e["insertion_order"], e["id"]))
    return {"entries": fired, "report": report}


def within_budget(entries: list[dict], budget: int, estimate) -> tuple[list[dict], int]:
    """Trim one set of entries to a token budget, least important first.

    Entries arrive sorted by insertion order, so the ones dropped are the ones
    their author placed furthest from the character. Smaller entries further
    down are still taken if they fit - an oversized entry near the front
    should not shut out everything behind it.

    The first entry is always kept, whatever it costs. A budget too small for
    any entry at all should still let the most important one through rather
    than silently emptying the book.
    """
    if budget <= 0:
        return entries, sum(estimate(e["content"]) for e in entries)

    kept, used = [], 0
    for entry in entries:
        cost = estimate(entry["content"])
        if used + cost > budget and kept:
            continue
        kept.append(entry)
        used += cost
    return kept, used


def apply_budgets(entries: list[dict], overall: int,
                  estimate) -> tuple[list[dict], int]:
    """Enforce each book's own token budget, then the overall ceiling.

    Two limits, because they answer different questions. A book's
    `token_budget` is the author saying how much of the prompt this particular
    body of lore is worth - it travels in the file and means the same thing
    here as it does wherever the book came from. The overall ceiling is this
    application protecting the conversation: however many books are attached,
    lore does not get to crowd out the messages.

    A book that sets no budget of its own is limited only by the ceiling.
    """
    by_book: dict[str, list[dict]] = {}
    for entry in entries:
        by_book.setdefault(entry.get("book", ""), []).append(entry)

    survivors: list[dict] = []
    for book_entries in by_book.values():
        budget = _as_int(book_entries[0].get("book_budget"), 0)
        kept, _ = within_budget(book_entries, budget, estimate)
        survivors.extend(kept)

    # Re-sorted, because grouping by book broke the ordering the books agreed
    # on between them.
    survivors.sort(key=lambda e: (e["insertion_order"], e["id"]))
    return within_budget(survivors, overall, estimate)


def render(entries: list[dict]) -> str:
    """Activated entries as one block of prompt text.

    Entry names are not written out. They are authoring labels - "walk-in",
    "voice" - and putting them in front of the model only invites it to talk
    about its own lorebook.
    """
    parts = [(entry.get("content") or "").strip() for entry in entries]
    return "\n\n".join(part for part in parts if part)


# ---------------------------------------------------------------- library


def _book_uuid(path: Path, declared: str) -> str:
    """A stable identity for a book file.

    A file that declares its own id keeps it. One that does not - which is
    every JanitorAI export - is given an id derived from where it lies, so it
    is recognised as the same book on every rescan and keeps whichever
    characters it has been attached to.
    """
    if declared:
        return declared
    return str(uuidlib.uuid5(uuidlib.NAMESPACE_URL,
                             f"alpaca-lore:{path.resolve()}"))


def _upsert(conn, path: Path, book: dict, raw_text: str) -> int:
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    identity = _book_uuid(path, book.get("uuid", ""))
    title = book.get("name") or db.title_from_path(str(path), path.stem)
    stamp = db.now()

    row = conn.execute(
        "SELECT id FROM lorebooks WHERE uuid = ?", (identity,)
    ).fetchone()
    if row is None:
        # Indexed before from a folder that has since moved: the same book,
        # which keeps its links, under the identity of where it lies now.
        moved = relocate.relink(conn, "lorebooks", path)
        if moved is not None:
            conn.execute("UPDATE lorebooks SET uuid = ? WHERE id = ?",
                         (identity, moved))
            row = {"id": moved}

    values = (
        str(path.resolve()), digest, title, book.get("name", ""),
        book.get("description", ""), book.get("scan_depth", DEFAULT_SCAN_DEPTH),
        book.get("token_budget", 0), book.get("recursion", 1),
        1 if book.get("whole_words", True) else 0,
        json.dumps(book.get("entries") or [], ensure_ascii=False),
        len(book.get("entries") or []), stamp,
    )

    if row:
        conn.execute(
            "UPDATE lorebooks SET file_path=?, file_hash=?, title=?, name=?, "
            "description=?, scan_depth=?, token_budget=?, recursion=?, "
            "whole_words=?, entries_json=?, entry_count=?, updated_at=?, "
            "deleted_at=NULL WHERE id=?",
            values + (row["id"],),
        )
        return row["id"]

    cursor = conn.execute(
        "INSERT INTO lorebooks (uuid, file_path, file_hash, title, name, "
        "description, scan_depth, token_budget, recursion, whole_words, "
        "entries_json, entry_count, updated_at, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (identity,) + values + (stamp,),
    )
    return cursor.lastrowid


def scan() -> int:
    """Index every lorebook in the Lore folder. Files are only read."""
    root = config.lore_folder()
    seen = 0
    conn = db.connect()
    try:
        # Books indexed twice by earlier versions after the folder was moved
        # are merged back into one (see relocate.py).
        relocate.repair(conn, "lorebooks")
        for path in sorted(root.glob("*.json")):
            try:
                text = path.read_text(encoding="utf-8")
                raw = json.loads(text)
            except Exception:
                # One malformed book must never stop the scan.
                continue
            if not looks_like_lorebook(raw):
                continue
            _upsert(conn, path, parse(raw), text)
            seen += 1
        # Again after the scan, for old entries the scan left over.
        relocate.repair(conn, "lorebooks")
        conn.commit()
    finally:
        conn.close()
    return seen


def row_to_book(row: dict) -> dict:
    """A database row as the dictionary the activation pass wants."""
    book = dict(row)
    try:
        book["entries"] = json.loads(row["entries_json"] or "[]")
    except (TypeError, json.JSONDecodeError):
        book["entries"] = []
    book["enabled"] = bool(row.get("enabled", 1))
    book["whole_words"] = bool(row.get("whole_words", 1))
    return book


def for_character(character_id: int) -> list[dict]:
    """Every enabled book attached to one character."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT b.* FROM lorebooks b "
            "JOIN lore_links l ON l.lorebook_id = b.id "
            "WHERE l.character_id = ? AND b.deleted_at IS NULL AND b.enabled = 1 "
            "ORDER BY b.title COLLATE NOCASE",
            (character_id,),
        ).fetchall()
    finally:
        conn.close()
    return [row_to_book(dict(row)) for row in rows]


def save(book_id: int, existing: dict, book: dict) -> None:
    """Write an edited book back to its file, then to the index.

    The file is the source of truth, so it is written first and the previous
    version is kept beside it - the same contract the card editor honours.
    """
    from . import cards

    path = Path(existing["file_path"])
    payload = dict(book)
    payload["uuid"] = existing["uuid"]

    cards._keep_previous(path)
    text = json.dumps(to_file(payload), ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8")

    conn = db.connect()
    try:
        _upsert(conn, path, payload, text)
        conn.commit()
    finally:
        conn.close()


def create(title: str) -> Path:
    """Start an empty book in the Lore folder."""
    root = config.lore_folder()
    stem = re.sub(r"[^A-Za-z0-9 _.-]", "", title or "").strip() or "lorebook"
    stem = stem.replace(" ", "_")[:60]
    path, index = root / f"{stem}.json", 2
    while path.exists():
        path = root / f"{stem}-{index}.json"
        index += 1

    path.write_text(
        json.dumps(to_file({"name": title or stem, "entries": []}),
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path
