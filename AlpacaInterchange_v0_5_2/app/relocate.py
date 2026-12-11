"""Keeping the index attached to its files when the install folder moves.

Cards, lorebooks and scripts are remembered by the full path of their file.
Move or copy the whole Alpaca Interchange folder somewhere else and every
remembered path stops matching. Before 0.5.2 the next scan then indexed every
file again as something new: each card appeared twice in the library, the old
entry holding the chats and the new one holding the file. Lorebooks and
scripts doubled the same way.

Two things here put that right:

  relink()  Used by the scanners. A file the index does not know is first
            matched, by file name, against entries whose own file has gone,
            and that entry is pointed at the file instead of a new one being
            made. Its chats and links come with it.

  repair()  Run at the start of every scan. Pairs the old behaviour already
            made are merged back into the older entry, which keeps its chats;
            anything attached to the newer one moves across, and the newer
            one is retired. Retired, not deleted: the row stays in the
            database, and no file is touched.
"""

import os
from pathlib import Path

from . import db

# What points at an entry of each table, and so moves when two are merged.
_LINKS = {
    "characters": [("chats", "character_id"), ("lore_links", "character_id"),
                   ("script_links", "character_id")],
    "lorebooks": [("lore_links", "lorebook_id")],
    "scripts": [("script_links", "script_id")],
}

# Prefixed to a retired entry's file path. "|" cannot appear in a Windows
# path, so the result never names a real file and the scanner's revive pass
# (which brings back deleted entries whose file reappears) leaves it alone.
RETIRED_MARK = "merged-into-#{}|"


def _folder_key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _gone(file_path: str | None, roots: set[str]) -> bool:
    """Whether an entry has lost its file - in this install, that is.

    A file that still exists but lies outside every folder this install
    watches counts as gone too. That is what a copied (rather than moved)
    install looks like: the entries still point into the original folder,
    whose files are all still there, while this copy indexes its own.
    """
    if not file_path:
        return True
    path = Path(file_path)
    return _folder_key(path.parent) not in roots or not path.is_file()


def _roots(table: str) -> set[str]:
    """The folders this install indexes for one table."""
    from . import config
    if table == "characters":
        folders = config.card_folders()
    elif table == "lorebooks":
        folders = [config.lore_folder()]
    else:
        folders = [config.script_folder()]
    return {_folder_key(Path(f).resolve()) for f in folders}


def _key(file_path: str) -> tuple[str, str]:
    """File name and the folder it sits in, both case-folded."""
    path = Path(file_path)
    return path.name.casefold(), path.parent.name.casefold()


def _pick(candidates: list, key: tuple[str, str]):
    """Prefer a match from a folder of the same name, then the oldest."""
    same_folder = [r for r in candidates if _key(r["file_path"])[1] == key[1]]
    pool = same_folder or candidates
    return min(pool, key=lambda r: r["id"]) if pool else None


def relink(conn, table: str, path: Path, name: str | None = None) -> int | None:
    """Point an entry whose file has gone at `path`, if one matches.

    Matches on the file name (and, for characters, the character's name too,
    so a different card that happens to reuse a file name is not mistaken for
    a moved one). Returns the entry's id, or None when nothing matched and the
    caller should index the file as new. The caller commits.
    """
    key = _key(str(path))
    roots = _roots(table)
    rows = conn.execute(
        f"SELECT * FROM {table} WHERE deleted_at IS NULL"
    ).fetchall()
    candidates = [
        r for r in rows
        if _key(r["file_path"] or "")[0] == key[0]
        and _gone(r["file_path"], roots)
        and (name is None or (r["name"] or "").strip().casefold()
             == name.strip().casefold())
    ]
    row = _pick(candidates, key)
    if row is None:
        return None
    conn.execute(
        f"UPDATE {table} SET file_path = ?, updated_at = ? WHERE id = ?",
        (str(path.resolve()), db.now(), row["id"]),
    )
    return row["id"]


def _fold(conn, table: str, keeper_id: int, other) -> None:
    """Move everything attached to `other` onto the keeper; retire `other`."""
    stamp = db.now()
    for link_table, column in _LINKS[table]:
        if link_table == "chats":
            conn.execute(
                "UPDATE chats SET character_id = ? WHERE character_id = ?",
                (keeper_id, other["id"]),
            )
            continue
        columns = [c["name"] for c in
                   conn.execute(f"PRAGMA table_info({link_table})")]
        chosen = ", ".join("?" if c == column else c for c in columns)
        # A link the keeper already has stays as it is.
        conn.execute(
            f"INSERT OR IGNORE INTO {link_table} ({', '.join(columns)}) "
            f"SELECT {chosen} FROM {link_table} WHERE {column} = ?",
            (keeper_id, other["id"]),
        )
        conn.execute(f"DELETE FROM {link_table} WHERE {column} = ?",
                     (other["id"],))

    # The uuid changes too: it is unique, and the keeper may be about to take
    # this one's.
    conn.execute(
        f"UPDATE {table} SET file_path = ?, uuid = ?, deleted_at = ?, "
        "updated_at = ? WHERE id = ?",
        (RETIRED_MARK.format(keeper_id) + (other["file_path"] or ""),
         f"merged-{other['id']}-{other['uuid']}", stamp, stamp, other["id"]),
    )


def _adopt(conn, table: str, keeper, source) -> None:
    """The keeper takes over the file `source` was indexed from.

    Called after `source` has been folded in and retired.
    """
    stamp = db.now()
    if table == "characters":
        # The card's own id stays; its picture is the freshly made one.
        conn.execute(
            "UPDATE characters SET file_path = ?, file_hash = ?, "
            "avatar_path = ?, updated_at = ? WHERE id = ?",
            (source["file_path"], source["file_hash"],
             source["avatar_path"] or keeper["avatar_path"], stamp,
             keeper["id"]),
        )
    else:
        # Lorebooks and scripts without an id of their own are identified by
        # where they lie, so the keeper takes that identity too and is found
        # by it on the next scan.
        conn.execute(
            f"UPDATE {table} SET file_path = ?, file_hash = ?, uuid = ?, "
            "updated_at = ? WHERE id = ?",
            (source["file_path"], source["file_hash"], source["uuid"], stamp,
             keeper["id"]),
        )


def _group(table: str, row) -> tuple[str, str]:
    """Entries with the same key are the same card (or book, or script)."""
    name = (row["name"] or "").strip().casefold() if table == "characters" else ""
    return _key(row["file_path"] or "")[0], name


def repair(conn, table: str) -> int:
    """Merge every moved- or copied-folder duplicate in one table.

    For each card whose entries have lost their files (in this install), the
    entry indexed from the file that is here now is found, and all of them
    become one: the oldest, which is the one that has been in use longest,
    keeps its id and takes the file; chats and links from the rest move to it.
    Returns how many entries were retired. The caller commits.
    """
    rows = conn.execute(
        f"SELECT * FROM {table} WHERE deleted_at IS NULL ORDER BY id"
    ).fetchall()
    roots = _roots(table)
    stale_groups: dict[tuple[str, str], list] = {}
    present = []
    for row in rows:
        if _gone(row["file_path"], roots):
            stale_groups.setdefault(_group(table, row), []).append(row)
        else:
            present.append(row)
    if not stale_groups:
        return 0

    used: set[int] = set()
    retired = 0
    for group, stale in stale_groups.items():
        candidates = [r for r in present
                      if r["id"] not in used and _group(table, r) == group]
        source = _pick(candidates, _key(stale[0]["file_path"] or ""))
        if source is None:
            # No file for it here at all: leave it be.
            continue
        used.add(source["id"])
        members = stale + [source]
        keeper = min(members, key=lambda r: r["id"])
        for other in members:
            if other["id"] != keeper["id"]:
                _fold(conn, table, keeper["id"], other)
                retired += 1
        if keeper["id"] != source["id"]:
            _adopt(conn, table, keeper, source)
    return retired
