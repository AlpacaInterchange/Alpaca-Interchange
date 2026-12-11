"""Snapshots and portable chat files.

Two different jobs, kept together because both are about surviving something.

A snapshot is a copy of the whole database, taken with VACUUM INTO rather than
a file copy. That matters: the database runs in WAL mode, so recent messages
may be sitting in alpaca.db-wal and a plain copy of alpaca.db on its own can
be quietly missing them. VACUUM INTO always writes a consistent single file,
whether or not the application is running.

An export is one conversation as JSON, and it is the only form of your history
that no future schema change can invalidate. It carries the message tree -
parent and sibling index - so alternate versions and edited branches survive
the round trip, which a flat transcript would silently discard. The character
definition travels with it, so the file opens on an install that has never
seen that card.

Nothing here deletes. Snapshots accumulate; at roughly a megabyte each that is
a price worth paying for never having to think about it.
"""

import json
import sqlite3
import time
from pathlib import Path

from . import db

FORMAT = "alpaca_interchange_chat"
FORMAT_VERSION = 1

# Fields copied verbatim out of a character row into an export.
CHARACTER_FIELDS = (
    "title", "name", "chat_name", "bio", "personality", "scenario",
    "initial_message", "example_dialogs", "alternate_greetings", "tags",
    "creator", "spec",
)

MESSAGE_FIELDS = (
    "role", "content", "content_raw", "sibling_index", "token_estimate",
    "speech_words", "narration_words", "created_at", "edited_at",
)


def backups_dir() -> Path:
    path = db.DATA_DIR / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


# --------------------------------------------------------------- snapshots


def snapshot(tag: str = "") -> Path | None:
    """Write a consistent copy of the database. Returns its path.

    One per day for the routine startup copy - taking another on every launch
    would fill the folder with near-identical files without adding safety.
    A tagged snapshot (before a migration) is always written.
    """
    if not db.DB_PATH.exists():
        return None

    stamp = time.strftime("%Y-%m-%d", time.localtime())
    name = f"alpaca-{stamp}-{tag}.db" if tag else f"alpaca-{stamp}.db"
    target = backups_dir() / name

    if target.exists() and not tag:
        return target
    if target.exists():
        # A second migration on the same day must not overwrite the first.
        index = 2
        while target.exists():
            target = backups_dir() / f"alpaca-{stamp}-{tag}-{index}.db"
            index += 1

    conn = sqlite3.connect(db.DB_PATH, timeout=30.0)
    try:
        conn.execute("VACUUM INTO ?", (str(target),))
    finally:
        conn.close()
    return target


# ----------------------------------------------------------------- export


def export_chat(chat_id: int) -> dict:
    """One conversation, whole, as a plain dictionary.

    Message ids are renumbered from one so the file carries no reference to
    this particular database. Parent links are rewritten to match, which is
    what lets an import rebuild the tree anywhere.
    """
    conn = db.connect()
    try:
        chat = conn.execute(
            "SELECT * FROM chats WHERE id = ?", (chat_id,)
        ).fetchone()
        if not chat:
            raise ValueError(f"No chat with id {chat_id}")
        character = conn.execute(
            "SELECT * FROM characters WHERE id = ?", (chat["character_id"],)
        ).fetchone()
        persona = None
        if chat["persona_id"]:
            persona = conn.execute(
                "SELECT * FROM personas WHERE id = ?", (chat["persona_id"],)
            ).fetchone()
        rows = conn.execute(
            "SELECT * FROM messages WHERE chat_id = ? AND deleted_at IS NULL "
            "ORDER BY id",
            (chat_id,),
        ).fetchall()
    finally:
        conn.close()

    keys = {row["id"]: index + 1 for index, row in enumerate(rows)}

    messages = []
    for row in rows:
        entry = {"key": keys[row["id"]],
                 "parent": keys.get(row["parent_id"]) if row["parent_id"] else None}
        entry.update({field: row[field] for field in MESSAGE_FIELDS})
        messages.append(entry)

    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": db.now(),
        "chat": {
            "title": chat["title"],
            "pinned_note": chat["pinned_note"],
            "created_at": chat["created_at"],
            "active_leaf": keys.get(chat["active_leaf_id"]),
        },
        "character": {field: (character[field] if character else None)
                      for field in CHARACTER_FIELDS},
        "persona": ({key: persona[key] for key in
                     ("name", "age", "gender", "description")}
                    if persona else None),
        "messages": messages,
    }


def export_character(character_id: int) -> dict:
    """Every conversation with one character, in a single file."""
    conn = db.connect()
    try:
        character = conn.execute(
            "SELECT * FROM characters WHERE id = ?", (character_id,)
        ).fetchone()
        if not character:
            raise ValueError(f"No character with id {character_id}")
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM chats WHERE character_id = ? AND deleted_at IS NULL "
            "ORDER BY id", (character_id,))]
    finally:
        conn.close()

    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": db.now(),
        "character": {field: character[field] for field in CHARACTER_FIELDS},
        "chats": [export_chat(chat_id) for chat_id in ids],
    }


def safe_stem(text: str) -> str:
    cleaned = "".join(c for c in (text or "") if c.isalnum() or c in " _-").strip()
    return (cleaned[:60] or "chat").replace(" ", "_")


# ----------------------------------------------------------------- import


def _match_character(conn, definition: dict) -> int:
    """Find the character this file belongs to, or create a record for it.

    Matched on name rather than on a file hash: the point of an export is that
    it opens on an install that has never seen the card, and a hash would only
    ever match the machine it came from.
    """
    name = (definition.get("name") or "").strip()
    row = conn.execute(
        "SELECT id FROM characters WHERE name = ? AND deleted_at IS NULL "
        "ORDER BY id LIMIT 1", (name,)
    ).fetchone()
    if row:
        return row["id"]

    import uuid as uuidlib

    stamp = db.now()
    cursor = conn.execute(
        "INSERT INTO characters (uuid, file_path, file_hash, spec, raw_json, "
        "title, name, chat_name, bio, personality, scenario, initial_message, "
        "example_dialogs, alternate_greetings, tags, creator, avatar_path, "
        "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            str(uuidlib.uuid4()), "", "", "imported",
            json.dumps(definition, ensure_ascii=False),
            definition.get("title") or name, name,
            definition.get("chat_name"), definition.get("bio") or "",
            definition.get("personality") or "", definition.get("scenario") or "",
            definition.get("initial_message") or "",
            definition.get("example_dialogs") or "",
            definition.get("alternate_greetings") or "[]",
            definition.get("tags") or "[]", definition.get("creator") or "",
            "", stamp, stamp,
        ),
    )
    return cursor.lastrowid


def import_chat(payload: dict) -> dict:
    """Rebuild an exported conversation, tree and all.

    Always creates a new chat rather than merging into an existing one.
    Importing the same file twice gives two copies, which is confusing but
    recoverable; merging by guesswork would not be.
    """
    if payload.get("format") != FORMAT:
        raise ValueError("Not an Alpaca Interchange chat file.")
    if int(payload.get("format_version", 0)) > FORMAT_VERSION:
        raise ValueError(
            "This file was written by a newer version of Alpaca Interchange."
        )

    chat_meta = payload.get("chat") or {}
    messages = payload.get("messages") or []
    stamp = db.now()

    conn = db.connect()
    try:
        character_id = _match_character(conn, payload.get("character") or {})

        cursor = conn.execute(
            "INSERT INTO chats (character_id, persona_id, title, pinned_note, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (character_id, None,
             chat_meta.get("title") or "Imported chat",
             chat_meta.get("pinned_note"),
             chat_meta.get("created_at") or stamp, stamp),
        )
        chat_id = cursor.lastrowid

        # Parents must exist before their children, so the file is walked in
        # key order and anything whose parent is not yet placed is deferred.
        placed: dict[int, int] = {}
        pending = list(messages)
        for _ in range(len(pending) + 1):
            if not pending:
                break
            deferred = []
            for entry in pending:
                parent_key = entry.get("parent")
                if parent_key is not None and parent_key not in placed:
                    deferred.append(entry)
                    continue
                row = conn.execute(
                    "INSERT INTO messages (chat_id, parent_id, role, content, "
                    "content_raw, sibling_index, token_estimate, speech_words, "
                    "narration_words, created_at, edited_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        chat_id,
                        placed.get(parent_key) if parent_key else None,
                        entry.get("role") or "assistant",
                        entry.get("content") or "",
                        entry.get("content_raw") or entry.get("content") or "",
                        entry.get("sibling_index") or 0,
                        entry.get("token_estimate"),
                        entry.get("speech_words"),
                        entry.get("narration_words"),
                        entry.get("created_at") or stamp,
                        entry.get("edited_at"),
                    ),
                )
                placed[entry.get("key")] = row.lastrowid
            if len(deferred) == len(pending):
                # A parent that never arrives would loop for ever. Attach what
                # is left to the root rather than dropping it.
                for entry in deferred:
                    row = conn.execute(
                        "INSERT INTO messages (chat_id, parent_id, role, content, "
                        "content_raw, sibling_index, created_at) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (chat_id, None, entry.get("role") or "assistant",
                         entry.get("content") or "",
                         entry.get("content_raw") or entry.get("content") or "",
                         entry.get("sibling_index") or 0,
                         entry.get("created_at") or stamp),
                    )
                    placed[entry.get("key")] = row.lastrowid
                pending = []
                break
            pending = deferred

        leaf = placed.get(chat_meta.get("active_leaf"))
        if leaf is None and placed:
            leaf = max(placed.values())
        conn.execute("UPDATE chats SET active_leaf_id = ? WHERE id = ?",
                     (leaf, chat_id))
        conn.commit()
    finally:
        conn.close()

    return {"chat_id": chat_id, "character_id": character_id,
            "messages": len(messages)}


def import_payload(payload: dict) -> dict:
    """Accept either a single chat file or a whole-character file."""
    if isinstance(payload, dict) and payload.get("chats"):
        results = [import_chat(chat) for chat in payload["chats"]]
        return {"chats": len(results),
                "messages": sum(r["messages"] for r in results),
                "chat_id": results[0]["chat_id"] if results else None}
    result = import_chat(payload)
    return {"chats": 1, "messages": result["messages"],
            "chat_id": result["chat_id"]}
