"""SQLite schema and connection handling for Alpaca Interchange."""

import re
import sqlite3
import time
from pathlib import Path

# Resolved relative to the package root, not the working directory,
# so the app runs correctly no matter where it is launched from.
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CARDS_DIR = ROOT / "cards"
AVATARS_DIR = ROOT / "avatars"
DB_PATH = DATA_DIR / "alpaca.db"

# Bumped whenever the shape of the database changes. Its purpose is to let an
# older build recognise a newer file and refuse it, rather than opening it,
# half-understanding it, and writing something incoherent back.
SCHEMA_VERSION = 4
LEGACY_DB_PATH = DATA_DIR / "hearth.db"

SCHEMA = """
-- Index of the cards/ folder. Rebuilt on rescan; never authoritative.
CREATE TABLE IF NOT EXISTS characters (
    id                  INTEGER PRIMARY KEY,
    uuid                TEXT UNIQUE NOT NULL,
    file_path           TEXT NOT NULL,
    file_hash           TEXT NOT NULL,
    spec                TEXT NOT NULL,
    raw_json            TEXT NOT NULL,
    title               TEXT,
    name                TEXT NOT NULL,
    chat_name           TEXT,
    bio                 TEXT,
    personality         TEXT,
    scenario            TEXT,
    initial_message     TEXT,
    example_dialogs     TEXT,
    alternate_greetings TEXT,
    tags                TEXT,
    creator             TEXT,
    avatar_path         TEXT,
    style_digest        TEXT,
    style_digest_hash   TEXT,
    created_at          INTEGER NOT NULL,
    updated_at          INTEGER NOT NULL,
    deleted_at          INTEGER
);

CREATE TABLE IF NOT EXISTS personas (
    id          INTEGER PRIMARY KEY,
    uuid        TEXT,
    file_path   TEXT,
    name        TEXT NOT NULL,
    age         TEXT,
    gender      TEXT,
    description TEXT,
    avatar_path TEXT,
    is_default  INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER,
    updated_at  INTEGER,
    deleted_at  INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS chats (
    id             INTEGER PRIMARY KEY,
    character_id   INTEGER NOT NULL REFERENCES characters(id),
    persona_id     INTEGER REFERENCES personas(id),
    title          TEXT,
    active_leaf_id INTEGER,
    pinned_note    TEXT,
    last_model     TEXT,
    last_num_ctx   INTEGER,
    created_at     INTEGER NOT NULL,
    updated_at     INTEGER NOT NULL,
    deleted_at     INTEGER
);

-- Versioned state tracker. Populated in P2; the table exists now so that
-- P0 chats need no migration when the tracker lands.
CREATE TABLE IF NOT EXISTS chat_state (
    id             INTEGER PRIMARY KEY,
    chat_id        INTEGER NOT NULL REFERENCES chats(id),
    version        INTEGER NOT NULL,
    state_json     TEXT NOT NULL,
    folded_upto_id INTEGER,
    token_estimate INTEGER,
    created_at     INTEGER NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_state_version
    ON chat_state(chat_id, version);

-- Message tree. Siblings are swipes; any node can be branched from.
CREATE TABLE IF NOT EXISTS messages (
    id                INTEGER PRIMARY KEY,
    chat_id           INTEGER NOT NULL REFERENCES chats(id),
    parent_id         INTEGER REFERENCES messages(id),
    role              TEXT NOT NULL,
    content           TEXT NOT NULL,
    content_raw       TEXT NOT NULL,
    sibling_index     INTEGER NOT NULL DEFAULT 0,
    token_estimate    INTEGER,
    speech_words      INTEGER,
    narration_words   INTEGER,
    in_context        INTEGER NOT NULL DEFAULT 1,
    prompt_eval_count INTEGER,
    eval_count        INTEGER,
    eval_duration_ns  INTEGER,
    created_at        INTEGER NOT NULL,
    edited_at         INTEGER,
    deleted_at        INTEGER
);

CREATE INDEX IF NOT EXISTS idx_messages_chat_parent
    ON messages(chat_id, parent_id);
CREATE INDEX IF NOT EXISTS idx_chats_character
    ON chats(character_id);

-- Index of the Lore folder. Like characters, rebuilt on rescan and never
-- authoritative: the file on disk is what counts.
CREATE TABLE IF NOT EXISTS lorebooks (
    id            INTEGER PRIMARY KEY,
    uuid          TEXT UNIQUE NOT NULL,
    file_path     TEXT NOT NULL,
    file_hash     TEXT NOT NULL,
    title         TEXT NOT NULL,
    name          TEXT,
    description   TEXT,
    scan_depth    INTEGER,
    token_budget  INTEGER,
    recursion     INTEGER NOT NULL DEFAULT 1,
    whole_words   INTEGER NOT NULL DEFAULT 1,
    entries_json  TEXT NOT NULL,
    entry_count   INTEGER NOT NULL DEFAULT 0,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    INTEGER NOT NULL,
    updated_at    INTEGER NOT NULL,
    deleted_at    INTEGER
);

-- Index of the Scripts folder. Source is held here as well as on disk so a
-- script can be read and run without touching the filesystem mid-generation.
CREATE TABLE IF NOT EXISTS scripts (
    id          INTEGER PRIMARY KEY,
    uuid        TEXT UNIQUE NOT NULL,
    file_path   TEXT NOT NULL,
    file_hash   TEXT NOT NULL,
    title       TEXT NOT NULL,
    source      TEXT NOT NULL,
    notes       TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    deleted_at  INTEGER
);

-- Which characters a book or a script applies to. Many-to-many: one lorebook
-- can serve a whole cast, and one character can carry several.
CREATE TABLE IF NOT EXISTS lore_links (
    lorebook_id  INTEGER NOT NULL REFERENCES lorebooks(id),
    character_id INTEGER NOT NULL REFERENCES characters(id),
    PRIMARY KEY (lorebook_id, character_id)
);

CREATE TABLE IF NOT EXISTS script_links (
    script_id    INTEGER NOT NULL REFERENCES scripts(id),
    character_id INTEGER NOT NULL REFERENCES characters(id),
    -- Scripts run in this order for a given character, lowest first, so a
    -- script that sets a mood can be made to run before one that reads it.
    run_order    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (script_id, character_id)
);

CREATE INDEX IF NOT EXISTS idx_lore_links_character
    ON lore_links(character_id);
CREATE INDEX IF NOT EXISTS idx_script_links_character
    ON script_links(character_id);
"""


def title_from_path(file_path: str, fallback: str) -> str:
    """Turn a card's filename into a display title.

    Card files are usually named for the scene rather than the character -
    "The_Lighthouse.json" may hold a character called Mara - so the stem is
    the better headline. Alpaca Interchange-authored cards carry a random suffix, which is
    stripped before it reaches the eye.
    """
    stem = Path(file_path).stem
    stem = re.sub(r"-[0-9a-f]{8}$", "", stem)
    cleaned = re.sub(r"[_]+", " ", stem).strip()
    return cleaned or fallback


def now() -> int:
    """Unix seconds. Every timestamp in the database goes through this."""
    return int(time.time())


def connect() -> sqlite3.Connection:
    """Open a connection with row access by column name."""
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init() -> None:
    """Create directories and schema. Safe to call on every launch."""
    for directory in (DATA_DIR, CARDS_DIR, AVATARS_DIR):
        directory.mkdir(parents=True, exist_ok=True)

    # The default drop folder, created on first launch so it is there to use.
    from . import config

    settings_file = config.load()
    wanted = list(settings_file.get("card_folders", []))
    wanted.append(settings_file.get("persona_folder") or "Persona Card")
    wanted.append(settings_file.get("lore_folder") or "Lore")
    wanted.append(settings_file.get("script_folder") or "Scripts")
    for folder in wanted:
        path = Path(folder)
        if not path.is_absolute():
            path = ROOT / path
        path.mkdir(parents=True, exist_ok=True)

    # Carry over a database written under the project's earlier name, so an
    # existing install keeps its chats and settings.
    if not DB_PATH.exists() and LEGACY_DB_PATH.exists():
        LEGACY_DB_PATH.rename(DB_PATH)
        for suffix in ("-wal", "-shm"):
            legacy = LEGACY_DB_PATH.with_name(LEGACY_DB_PATH.name + suffix)
            if legacy.exists():
                legacy.rename(DB_PATH.with_name(DB_PATH.name + suffix))

    # Refuse a database written by a newer build, and take a copy before
    # changing the shape of one written by an older build.
    #
    # Migrations here are additive - columns are only ever added - which is the
    # safe kind. But "safe" is not "guaranteed", and the cost of being wrong is
    # every conversation the user has ever had. A snapshot beforehand turns a
    # bad migration from a catastrophe into an inconvenience.
    existed = DB_PATH.exists()
    if existed:
        probe = connect()
        try:
            found = probe.execute("PRAGMA user_version").fetchone()[0]
        finally:
            probe.close()

        if found > SCHEMA_VERSION:
            raise RuntimeError(
                f"data/alpaca.db was written by a newer version of "
                f"{'Alpaca Interchange'} (schema {found}, this build "
                f"understands {SCHEMA_VERSION}). Update the application rather "
                f"than downgrading the database."
            )
        if found < SCHEMA_VERSION:
            from . import archive

            try:
                copy = archive.snapshot(tag=f"pre-migration-v{SCHEMA_VERSION}")
                if copy:
                    print(f"  Database snapshot before migrating: {copy.name}")
            except Exception as exc:
                print(f"  Could not snapshot before migrating: {exc}")

    conn = connect()
    try:
        # WAL keeps reads from blocking during a streaming generation.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)

        # Columns added after a release; older databases need them created.
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(characters)")}
        for column, kind in (("title", "TEXT"), ("style_digest", "TEXT"),
                             ("style_digest_hash", "TEXT")):
            if column not in columns:
                conn.execute(f"ALTER TABLE characters ADD COLUMN {column} {kind}")

        message_columns = {r["name"] for r in conn.execute("PRAGMA table_info(messages)")}
        for column in ("speech_words", "narration_words"):
            if column not in message_columns:
                conn.execute(f"ALTER TABLE messages ADD COLUMN {column} INTEGER")

        persona_columns = {r["name"] for r in conn.execute("PRAGMA table_info(personas)")}
        for column, kind in (("age", "TEXT"), ("gender", "TEXT"),
                             ("uuid", "TEXT"), ("file_path", "TEXT"),
                             ("created_at", "INTEGER"), ("updated_at", "INTEGER")):
            if column not in persona_columns:
                conn.execute(f"ALTER TABLE personas ADD COLUMN {column} {kind}")

        # Backfill the card title from the source filename, which is where the
        # scene name lives - "The_Lighthouse" for a character called Mara.
        for row in conn.execute(
            "SELECT id, file_path, name FROM characters "
            "WHERE title IS NULL OR title = ''"
        ).fetchall():
            conn.execute(
                "UPDATE characters SET title = ? WHERE id = ?",
                (title_from_path(row["file_path"], row["name"]), row["id"]),
            )

        # One-time migration. file_path used to hold a bare filename relative
        # to cards/; it now holds an absolute path, so folders outside the app
        # can be indexed where they lie. Without this, a rescan would fail to
        # recognise already-indexed cards and duplicate every one of them.
        for row in conn.execute("SELECT id, file_path FROM characters").fetchall():
            if not Path(row["file_path"]).is_absolute():
                conn.execute(
                    "UPDATE characters SET file_path = ? WHERE id = ?",
                    (str((CARDS_DIR / row["file_path"]).resolve()), row["id"]),
                )

        # Stamped last, so a migration that fails partway leaves the old
        # number in place and the work is retried on the next launch rather
        # than skipped.
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()

    # A routine copy once a day, so there is always something recent to fall
    # back to without anyone having to remember to make one.
    if existed:
        from . import archive

        try:
            archive.snapshot()
        except Exception:
            # A backup that cannot be written must never stop the app starting.
            pass


def rows_to_dicts(rows) -> list[dict]:
    """sqlite3.Row objects are not JSON serialisable; plain dicts are."""
    return [dict(row) for row in rows]
