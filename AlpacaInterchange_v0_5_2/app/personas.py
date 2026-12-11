"""Persona storage.

Personas live as files in the Persona Card folder, mirroring how character
cards work, so they can be backed up, hand-edited, and carried between
installs. The database holds an index of them.

The folder is authoritative. Saving in the application writes the file first
and then the row, so the two stay in step; a rescan re-reads every file over
the database, which means a persona edited in a text editor while the
application is closed simply wins.

Nothing here deletes. Removing a persona moves its files into a `_removed`
subfolder, which the scanner ignores - drag them back out to restore one.
"""

import json
import re
import uuid as uuidlib
from pathlib import Path

from PIL import Image

from . import config, db

SPEC = "alpaca_persona"
SPEC_VERSION = "1.0"
FIELDS = ("name", "age", "gender", "description")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
REMOVED_DIR = "_removed"


def folder() -> Path:
    """The Persona Card folder, created if it is not there yet."""
    configured = config.load().get("persona_folder") or "Persona Card"
    path = Path(configured)
    if not path.is_absolute():
        path = config.ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]", "", (name or "").strip())
    return (cleaned[:60] or "persona").strip()


def _sibling_image(json_path: Path) -> Path | None:
    for suffix in IMAGE_SUFFIXES:
        candidate = json_path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


# ------------------------------------------------------------------ writing


def write(persona: dict, image_bytes: bytes | None = None) -> str:
    """Write a persona to disk and return its file path.

    Renaming a persona renames its file too; the old one is moved aside rather
    than overwritten or removed.
    """
    root = folder()
    previous = Path(persona["file_path"]) if persona.get("file_path") else None

    target = root / f"{_safe_name(persona.get('name'))}.json"
    if previous and previous.resolve() != target.resolve() and target.exists():
        # Two personas want the same filename. Keep both by numbering.
        stem, index = target.stem, 2
        while target.exists():
            target = root / f"{stem}-{index}.json"
            index += 1

    payload = {
        "spec": SPEC,
        "spec_version": SPEC_VERSION,
        "uuid": persona["uuid"],
    }
    payload.update({key: persona.get(key) or "" for key in FIELDS})
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if image_bytes:
        picture = Image.open(__import__("io").BytesIO(image_bytes)).convert("RGB")
        picture.thumbnail((768, 768))
        picture.save(target.with_suffix(".png"), format="PNG")
    elif previous and previous.resolve() != target.resolve():
        old_image = _sibling_image(previous)
        if old_image:
            old_image.replace(target.with_suffix(old_image.suffix))

    if previous and previous.exists() and previous.resolve() != target.resolve():
        _move_aside(previous)

    return str(target.resolve())


def _move_aside(json_path: Path) -> None:
    """Retire a persona file without destroying it."""
    graveyard = folder() / REMOVED_DIR
    graveyard.mkdir(parents=True, exist_ok=True)

    for path in [json_path, _sibling_image(json_path)]:
        if not path or not path.exists():
            continue
        destination = graveyard / path.name
        index = 2
        while destination.exists():
            destination = graveyard / f"{path.stem}-{index}{path.suffix}"
            index += 1
        path.replace(destination)


def retire(persona: dict) -> None:
    if persona.get("file_path"):
        _move_aside(Path(persona["file_path"]))


def cache_avatar(persona_id: int, image_path: Path) -> str:
    """Cache a display-sized copy so the card grid loads quickly."""
    picture = Image.open(image_path).convert("RGB")
    picture.thumbnail((512, 512))
    name = f"persona-{persona_id}.jpg"
    picture.save(db.AVATARS_DIR / name, format="JPEG", quality=88)
    return name


# ------------------------------------------------------------------ reading


def _upsert(conn, data: dict, path: Path) -> int:
    row = conn.execute(
        "SELECT id, avatar_path FROM personas WHERE uuid = ?", (data["uuid"],)
    ).fetchone()
    stamp = db.now()

    if row:
        conn.execute(
            "UPDATE personas SET name=?, age=?, gender=?, description=?, "
            "file_path=?, updated_at=?, deleted_at=NULL WHERE id=?",
            (data.get("name", ""), data.get("age", ""), data.get("gender", ""),
             data.get("description", ""), str(path.resolve()), stamp, row["id"]),
        )
        persona_id = row["id"]
    else:
        cursor = conn.execute(
            "INSERT INTO personas (uuid, name, age, gender, description, "
            "file_path, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (data["uuid"], data.get("name", ""), data.get("age", ""),
             data.get("gender", ""), data.get("description", ""),
             str(path.resolve()), stamp, stamp),
        )
        persona_id = cursor.lastrowid

    image = _sibling_image(path)
    if image:
        conn.execute(
            "UPDATE personas SET avatar_path = ? WHERE id = ?",
            (cache_avatar(persona_id, image), persona_id),
        )
    return persona_id


def scan() -> int:
    """Read every persona file over the database. The folder wins."""
    root = folder()
    seen = 0
    conn = db.connect()
    try:
        for path in sorted(root.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                # One unreadable file must never stop the scan.
                continue
            if not data.get("uuid"):
                # A hand-written file without an id gets one, written back so
                # it keeps its identity from now on.
                data["uuid"] = str(uuidlib.uuid4())
                data.setdefault("spec", SPEC)
                data.setdefault("spec_version", SPEC_VERSION)
                path.write_text(
                    json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            _upsert(conn, data, path)
            seen += 1
        conn.commit()
    finally:
        conn.close()
    return seen


def export_missing() -> int:
    """Give a file to any persona that does not have one.

    This is what carries personas created before the folder existed onto disk,
    so nothing is lost the first time the folder becomes authoritative.
    """
    written = 0
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM personas WHERE deleted_at IS NULL"
        ).fetchall()
    finally:
        conn.close()

    for row in rows:
        persona = dict(row)
        if persona.get("file_path") and Path(persona["file_path"]).exists():
            continue
        if not persona.get("uuid"):
            persona["uuid"] = str(uuidlib.uuid4())
        path = write(persona)
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE personas SET uuid = ?, file_path = ? WHERE id = ?",
                (persona["uuid"], path, persona["id"]),
            )
            conn.commit()
        finally:
            conn.close()
        written += 1
    return written


def sync() -> dict:
    """Read the folder, export anything still file-less, then read it again.

    The first read comes before the export so that personas whose files are
    still there - just under a new path because the app folder was moved -
    are found by their id and given their new path. Exporting first would
    have seen those paths as gone and written every persona a second file.
    """
    indexed = scan()
    exported = export_missing()
    if exported:
        indexed = scan()
    return {"exported": exported, "indexed": indexed}
