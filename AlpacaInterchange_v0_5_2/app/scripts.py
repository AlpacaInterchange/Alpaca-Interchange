"""Card scripts: the Scripts folder, and running what is in it.

A script is a plain `.js` file written against the JanitorAI sandbox. It runs
once before every reply, is handed a `context` object describing the chat, and
earns its keep by appending to two fields:

    context.character.personality
    context.character.scenario

Everything else on `context` is there to be read. That is the whole contract,
and it is the same one JanitorAI documents, so a script written for a bot
there runs here unchanged and vice versa.

What this module adds beyond that contract is `context.chat.history`, an array
of the recent turns. JanitorAI does not provide it - a script that reads it
there sees `undefined` and, if it was written defensively with `|| []`,
quietly does nothing. Scripts that use it are flagged in the interface so the
difference is never a surprise.
"""

import hashlib
import re
import uuid as uuidlib
from pathlib import Path

from . import config, db, jsbox, relocate

# How many turns of the conversation the script can see. Enough for a script
# that reacts to the last few exchanges; short enough that handing it over
# costs nothing.
HISTORY_TURNS = 40

# Marks a script as relying on something JanitorAI does not supply, so the
# interface can say so rather than letting it fail silently over there.
EXTENSION_PATTERN = re.compile(r"context\s*\.\s*chat\s*\.\s*(history|messages)")

# ES2015 and later constructs. Duktape runs some of these, JanitorAI's sandbox
# runs none of them - a script using one may work here and do nothing there.
MODERN_PATTERNS = (
    (re.compile(r"=>"), "arrow function"),
    (re.compile(r"`"), "template string"),
    (re.compile(r"\.\s*(map|filter|reduce|forEach)\s*\("), "array iteration method"),
    (re.compile(r"\.\.\."), "spread operator"),
    (re.compile(r"\b(let|const)\s"), "let/const"),
    (re.compile(r"\b(async|await)\s"), "async/await"),
    (re.compile(r"\.\s*includes\s*\("), ".includes()"),
)


# Strings and comments, so they can be blanked before the patterns above are
# applied. Without this, the ellipsis in a piece of prose - "[Text written on
# the laptop screen] ..." - reads as a spread operator, and every script with
# a comment about arrow functions gets reported for using one.
_STRINGS_AND_COMMENTS = re.compile(
    r"""
    "(?:[^"\\\n]|\\.)*"       |   # double-quoted string
    '(?:[^'\\\n]|\\.)*'       |   # single-quoted string
    `(?:[^`\\]|\\.)*`         |   # template string
    //[^\n]*                  |   # line comment
    /\*.*?\*/                     # block comment
    """,
    re.VERBOSE | re.DOTALL,
)


def _code_only(source: str) -> str:
    """The script with its strings and comments blanked out.

    Backticks are kept as a marker, since a template string is exactly what
    the portability check is looking for; everything else collapses to spaces
    so line and column positions are undisturbed.
    """
    def blank(match: re.Match) -> str:
        text = match.group(0)
        keep = "`" if text.startswith("`") else ""
        return keep + " " * (len(text) - len(keep)) + keep[:0]

    return _STRINGS_AND_COMMENTS.sub(blank, source or "")


def lint(source: str) -> list[dict]:
    """Portability notes for a script, not errors.

    Everything here runs perfectly well in this application. The point is to
    say which parts of it would not survive a move back to JanitorAI, whose
    sandbox is ES5 and fails silently rather than complaining.
    """
    notes = []
    code = _code_only(source)

    if EXTENSION_PATTERN.search(code):
        notes.append({
            "level": "extension",
            "text": "Uses context.chat.history, which this application "
                    "supplies and JanitorAI does not.",
        })
    for pattern, label in MODERN_PATTERNS:
        if pattern.search(code):
            notes.append({
                "level": "portability",
                "text": f"Uses {label}. JanitorAI's sandbox is ES5 and would "
                        f"fail silently on it.",
            })
    return notes


# ---------------------------------------------------------------- context


def build_context(character: dict, persona: dict | None,
                  history: list[dict]) -> dict:
    """The `context` object handed to a script.

    Field for field the JanitorAI toolbox, with the two writable fields
    carrying whatever the card currently says, so a script that appends is
    appending to the real thing.
    """
    turns = history[-HISTORY_TURNS:]

    last_user = ""
    for message in reversed(turns):
        if message.get("role") == "user":
            last_user = message.get("content") or ""
            break

    first_at = turns[0].get("created_at") if turns else None
    last_bot_at = None
    for message in reversed(turns):
        if message.get("role") == "assistant":
            last_bot_at = message.get("created_at")
            break

    def stamp(value) -> str:
        if not value:
            return ""
        import datetime
        return datetime.datetime.fromtimestamp(value).isoformat()

    return {
        "character": {
            "name": character.get("name") or "",
            "chat_name": character.get("chat_name") or character.get("name") or "",
            "example_dialogs": character.get("example_dialogs") or "",
            "personality": character.get("personality") or "",
            "scenario": character.get("scenario") or "",
        },
        "chat": {
            "message_count": len(history),
            "last_message": last_user,
            "first_message_date": stamp(first_at),
            "last_bot_message_date": stamp(last_bot_at),
            # Not part of the JanitorAI toolbox. See the module docstring.
            "history": [
                {"role": m.get("role") or "", "content": m.get("content") or ""}
                for m in turns
            ],
        },
        "user": {
            "name": (persona or {}).get("name") or "user",
            "age": (persona or {}).get("age") or "",
            "gender": (persona or {}).get("gender") or "",
            "description": (persona or {}).get("description") or "",
        },
    }


def run_all(scripts: list[dict], character: dict, persona: dict | None,
            history: list[dict]) -> dict:
    """Run every script attached to a character, in order.

    Each script sees what the one before it left behind, which is what lets a
    pair of scripts cooperate - one setting a mood, the next reading it. The
    additions are collected separately from the card's own text so they can be
    placed in the prompt without disturbing its cached prefix.
    """
    context = build_context(character, persona, history)
    base_personality = context["character"]["personality"]
    base_scenario = context["character"]["scenario"]

    report: list[dict] = []
    for script in scripts:
        before_personality = context["character"]["personality"]
        before_scenario = context["character"]["scenario"]

        result = jsbox.evaluate(script.get("source") or "", context)

        entry = {
            "id": script.get("id"),
            "title": script.get("title") or "script",
            "ok": bool(result.get("ok")),
            "logs": result.get("logs") or [],
            "error": result.get("error"),
            "changed": False,
        }

        if not result.get("ok"):
            report.append(entry)
            continue

        personality = result.get("personality", before_personality)
        scenario = result.get("scenario", before_scenario)
        entry["changed"] = (personality != before_personality
                            or scenario != before_scenario)
        # A script that overwrote rather than appended is honoured but called
        # out, since it is outside what the JanitorAI contract describes.
        _, replaced_p = jsbox.addition(before_personality, personality)
        _, replaced_s = jsbox.addition(before_scenario, scenario)
        entry["replaced"] = replaced_p or replaced_s

        context["character"]["personality"] = personality
        context["character"]["scenario"] = scenario
        report.append(entry)

    personality_add, _ = jsbox.addition(
        base_personality, context["character"]["personality"]
    )
    scenario_add, _ = jsbox.addition(
        base_scenario, context["character"]["scenario"]
    )

    return {
        "personality_add": personality_add,
        "scenario_add": scenario_add,
        "report": report,
    }


# ---------------------------------------------------------------- library


def _script_uuid(path: Path) -> str:
    """Identity derived from where the file lies, so links survive a rescan."""
    return str(uuidlib.uuid5(uuidlib.NAMESPACE_URL,
                             f"alpaca-script:{path.resolve()}"))


def _upsert(conn, path: Path, source: str) -> int:
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    identity = _script_uuid(path)
    title = db.title_from_path(str(path), path.stem)
    stamp = db.now()

    row = conn.execute(
        "SELECT id FROM scripts WHERE uuid = ?", (identity,)
    ).fetchone()
    if row is None:
        # Indexed before from a folder that has since moved: the same script,
        # which keeps its links, under the identity of where it lies now.
        moved = relocate.relink(conn, "scripts", path)
        if moved is not None:
            conn.execute("UPDATE scripts SET uuid = ? WHERE id = ?",
                         (identity, moved))
            row = {"id": moved}

    if row:
        conn.execute(
            "UPDATE scripts SET file_path=?, file_hash=?, title=?, source=?, "
            "updated_at=?, deleted_at=NULL WHERE id=?",
            (str(path.resolve()), digest, title, source, stamp, row["id"]),
        )
        return row["id"]

    cursor = conn.execute(
        "INSERT INTO scripts (uuid, file_path, file_hash, title, source, "
        "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
        (identity, str(path.resolve()), digest, title, source, stamp, stamp),
    )
    return cursor.lastrowid


def scan() -> int:
    """Index every script in the Scripts folder. Files are only read."""
    root = config.script_folder()
    seen = 0
    conn = db.connect()
    try:
        # Scripts indexed twice by earlier versions after the folder was
        # moved are merged back into one (see relocate.py).
        relocate.repair(conn, "scripts")
        for path in sorted(root.glob("*.js")):
            try:
                source = path.read_text(encoding="utf-8")
            except Exception:
                continue
            if not source.strip():
                continue
            _upsert(conn, path, source)
            seen += 1
        # Again after the scan, for old entries the scan left over.
        relocate.repair(conn, "scripts")
        conn.commit()
    finally:
        conn.close()
    return seen


def for_character(character_id: int) -> list[dict]:
    """Every enabled script attached to one character, in run order."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT s.*, l.run_order FROM scripts s "
            "JOIN script_links l ON l.script_id = s.id "
            "WHERE l.character_id = ? AND s.deleted_at IS NULL AND s.enabled = 1 "
            "ORDER BY l.run_order, s.title COLLATE NOCASE",
            (character_id,),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def save(script_id: int, existing: dict, title: str, source: str) -> None:
    """Write an edited script back to its file, keeping the version replaced."""
    from . import cards

    path = Path(existing["file_path"])
    cards._keep_previous(path)
    path.write_text(source, encoding="utf-8")

    conn = db.connect()
    try:
        _upsert(conn, path, source)
        conn.execute(
            "UPDATE scripts SET title = ?, updated_at = ? WHERE id = ?",
            (title or existing["title"], db.now(), script_id),
        )
        conn.commit()
    finally:
        conn.close()


STARTER = """// Runs once before every reply.
//
// Read from context.chat, append to context.character.personality or
// context.character.scenario. Keep to ES5 - no arrow functions, no template
// strings - if this script is also meant to run on JanitorAI.

(function () {
  try {
    if (!context || !context.chat || !context.character) return;

    var msg = String(context.chat.last_message || "").toLowerCase();
    if (msg.indexOf("hello") === -1) return;

    context.character.personality += "\\n\\n[Mood] Warm and welcoming.";
  } catch (e) {
    // Fail silent, the way the JanitorAI sandbox does.
  }
})();
"""


def create(title: str) -> Path:
    """Start a new script in the Scripts folder."""
    root = config.script_folder()
    stem = re.sub(r"[^A-Za-z0-9 _.-]", "", title or "").strip() or "script"
    stem = stem.replace(" ", "_")[:60]
    path, index = root / f"{stem}.js", 2
    while path.exists():
        path = root / f"{stem}-{index}.js"
        index += 1

    path.write_text(STARTER, encoding="utf-8")
    return path
