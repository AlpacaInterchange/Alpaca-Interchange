"""Character card reading, writing and library indexing.

On-disk format is the standard Character Card V2/V3 PNG so that Chub
downloads import unchanged and cards authored here can leave again. The field
names used above this module are the editor's; the mapping lives in
`normalise()`.
"""

import base64
import hashlib
import io
import json
import re
import uuid as uuidlib
import zipfile
from pathlib import Path

from PIL import Image, PngImagePlugin

from . import db

V2_CHUNK = "chara"
V3_CHUNK = "ccv3"

# Cards are stored at a sane size; originals are often needlessly large.
MAX_AVATAR_EDGE = 1024


# ---------------------------------------------------------------- reading


def _decode_chunk(value: str) -> dict | None:
    """A card chunk is base64-encoded UTF-8 JSON."""
    try:
        return json.loads(base64.b64decode(value).decode("utf-8"))
    except Exception:
        return None


def read_png(data: bytes) -> tuple[dict | None, str]:
    """Return (raw card dict, spec) from PNG bytes.

    V3 wins when both chunks are present, per the V3 specification.
    """
    image = Image.open(io.BytesIO(data))
    chunks = dict(getattr(image, "text", {}) or {})
    for key, value in (image.info or {}).items():
        if isinstance(value, str):
            chunks.setdefault(key, value)

    if V3_CHUNK in chunks:
        card = _decode_chunk(chunks[V3_CHUNK])
        if card:
            return card, "v3"
    if V2_CHUNK in chunks:
        card = _decode_chunk(chunks[V2_CHUNK])
        if card:
            return card, "v2"
    return None, ""


def read_charx(data: bytes) -> tuple[dict | None, bytes | None]:
    """Return (raw card dict, icon bytes) from a .charx archive."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if "card.json" not in names:
            return None, None
        card = json.loads(archive.read("card.json").decode("utf-8"))

        # Prefer a declared icon asset; fall back to the first image found.
        icon = None
        for name in names:
            if name.startswith("assets/icon/") and name.lower().endswith(
                (".png", ".jpg", ".jpeg", ".webp")
            ):
                icon = archive.read(name)
                break
        if icon is None:
            for name in names:
                if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    icon = archive.read(name)
                    break
        return card, icon


def normalise(raw: dict) -> dict:
    """Map a V1/V2/V3 card onto the field names this application uses.

    The field model follows the convention popularised by browser-based
    character chat sites, which differs from the raw spec in two places worth
    knowing about. `creator_notes` is excluded from the prompt, which makes it
    the right home for a reader-facing Bio. And the main definition block maps
    to the spec's `description` rather than its smaller `personality` field -
    the latter is appended, so nothing is lost on import.
    """
    data = raw.get("data") if isinstance(raw.get("data"), dict) else raw

    # Some exports are not spec-wrapped and use their own field names.
    # Map them onto the V2 names before anything else looks at the card.
    aliases = {
        "first_message": "first_mes",
        "initial_message": "first_mes",
        "greeting": "first_mes",
        "example_dialogs": "mes_example",
        "example_dialogue": "mes_example",
        "chat_name": "nickname",
        "bio": "creator_notes",
        "char_name": "name",
        "char_persona": "description",
        "char_greeting": "first_mes",
        "example_dialogue_v1": "mes_example",
        "world_scenario": "scenario",
    }
    data = dict(data)
    for source, target in aliases.items():
        if data.get(source) and not data.get(target):
            data[target] = data[source]

    description = (data.get("description") or "").strip()
    extra_personality = (data.get("personality") or "").strip()
    if extra_personality and extra_personality not in description:
        personality = f"{description}\n\n{extra_personality}".strip()
    else:
        personality = description

    tags = data.get("tags") or []
    greetings = data.get("alternate_greetings") or []

    return {
        "name": (data.get("name") or "Unnamed").strip(),
        "chat_name": (data.get("nickname") or "").strip() or None,
        "bio": data.get("creator_notes") or "",
        "personality": personality,
        "scenario": data.get("scenario") or "",
        "initial_message": data.get("first_mes") or "",
        "example_dialogs": data.get("mes_example") or "",
        "alternate_greetings": json.dumps(
            [g for g in greetings if isinstance(g, str)]
        ),
        "tags": json.dumps([str(t) for t in tags][:10]),
        "creator": data.get("creator") or "",
    }


# ---------------------------------------------------------------- writing


def to_spec(card: dict) -> dict:
    """Build a V3 card object from the editor's fields."""
    return {
        "spec": "chara_card_v3",
        "spec_version": "3.0",
        "data": {
            "name": card.get("name") or "",
            "nickname": card.get("chat_name") or "",
            "description": card.get("personality") or "",
            "personality": "",
            "scenario": card.get("scenario") or "",
            "first_mes": card.get("initial_message") or "",
            "mes_example": card.get("example_dialogs") or "",
            "creator_notes": card.get("bio") or "",
            "system_prompt": "",
            "post_history_instructions": "",
            "alternate_greetings": json.loads(
                card.get("alternate_greetings") or "[]"
            ),
            "tags": json.loads(card.get("tags") or "[]"),
            "creator": card.get("creator") or "",
            "character_version": "",
            "extensions": {},
        },
    }


def write_png(card: dict, image_bytes: bytes | None) -> bytes:
    """Embed a card into PNG bytes, writing both chunks for portability."""
    if image_bytes:
        image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    else:
        image = Image.new("RGBA", (512, 768), (32, 32, 38, 255))
    image.thumbnail((MAX_AVATAR_EDGE, MAX_AVATAR_EDGE))

    spec_v3 = to_spec(card)
    spec_v2 = {
        "spec": "chara_card_v2",
        "spec_version": "2.0",
        "data": dict(spec_v3["data"]),
    }

    def encode(payload: dict) -> str:
        return base64.b64encode(
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")

    info = PngImagePlugin.PngInfo()
    info.add_text(V2_CHUNK, encode(spec_v2))
    info.add_text(V3_CHUNK, encode(spec_v3))

    out = io.BytesIO()
    image.save(out, format="PNG", pnginfo=info)
    return out.getvalue()


# ---------------------------------------------------------------- library


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]", "", name).strip() or "card"
    return cleaned[:60]


def _save_avatar(png_bytes: bytes, stem: str) -> str:
    """Cache a display-sized copy so the grid does not decode full cards."""
    image = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    image.thumbnail((512, 512))
    path = db.AVATARS_DIR / f"{stem}.jpg"
    image.save(path, format="JPEG", quality=88)
    return path.name


def import_bytes(data: bytes, filename: str) -> dict:
    """Import a card file and index it. Returns the stored character row."""
    suffix = Path(filename).suffix.lower()
    image_bytes: bytes | None = None

    if suffix == ".charx":
        raw, image_bytes = read_charx(data)
        spec = "v3"
    elif suffix == ".json":
        raw, spec = json.loads(data.decode("utf-8")), "v2"
    else:
        raw, spec = read_png(data)
        image_bytes = data

    if not raw:
        raise ValueError("No character data found in that file.")

    fields = normalise(raw)
    png_bytes = write_png(fields, image_bytes)

    stem = f"{_safe_filename(fields['name'])}-{uuidlib.uuid4().hex[:8]}"
    file_path = db.CARDS_DIR / f"{stem}.png"
    file_path.write_bytes(png_bytes)
    avatar = _save_avatar(png_bytes, stem)

    return _index(file_path, fields, raw, spec, avatar)


def create(fields: dict, image_bytes: bytes | None = None) -> dict:
    """Author a new card from the editor."""
    png_bytes = write_png(fields, image_bytes)
    stem = f"{_safe_filename(fields.get('name', 'card'))}-{uuidlib.uuid4().hex[:8]}"
    file_path = db.CARDS_DIR / f"{stem}.png"
    file_path.write_bytes(png_bytes)
    avatar = _save_avatar(png_bytes, stem)
    return _index(file_path, fields, to_spec(fields), "native", avatar)


def _index(file_path: Path, fields: dict, raw: dict, spec: str, avatar: str) -> dict:
    # Absolute paths, so cards indexed from a watched folder outside the app
    # can be found again without copying them anywhere.
    stored_path = str(file_path.resolve())
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
    stamp = db.now()
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO characters (uuid, file_path, file_hash, spec, raw_json, "
            "title, name, chat_name, bio, personality, scenario, initial_message, "
            "example_dialogs, alternate_greetings, tags, creator, avatar_path, "
            "created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(uuidlib.uuid4()),
                stored_path,
                digest,
                spec,
                json.dumps(raw, ensure_ascii=False),
                # The filename carries the scene name; the card carries the
                # character name. Both are kept and shown separately.
                fields.get("title")
                or db.title_from_path(stored_path, fields["name"]),
                fields["name"],
                fields.get("chat_name"),
                fields.get("bio", ""),
                fields.get("personality", ""),
                fields.get("scenario", ""),
                fields.get("initial_message", ""),
                fields.get("example_dialogs", ""),
                fields.get("alternate_greetings", "[]"),
                fields.get("tags", "[]"),
                fields.get("creator", ""),
                avatar,
                stamp,
                stamp,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM characters WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def update(character_id: int, existing: dict, fields: dict,
           image_bytes: bytes | None) -> dict:
    """Save an edited definition.

    Cards this application authored get their PNG in cards/ rewritten. Cards indexed
    from a watched folder are updated in the application's record only - the file you
    placed there is never touched, so your folder stays as you arranged it.
    """
    avatar = existing.get("avatar_path") or ""
    source = Path(existing["file_path"])
    owned = existing["spec"] == "native" and source.is_file()

    if image_bytes:
        stem = source.stem or _safe_filename(fields["name"])
        avatar = _save_avatar(write_png(fields, image_bytes), stem)

    if owned:
        current_image = image_bytes
        if current_image is None and source.exists():
            current_image = source.read_bytes()
        source.write_bytes(write_png(fields, current_image))

    conn = db.connect()
    try:
        conn.execute(
            "UPDATE characters SET title=?, name=?, chat_name=?, bio=?, "
            "personality=?, scenario=?, initial_message=?, example_dialogs=?, "
            "tags=?, alternate_greetings=?, avatar_path=?, raw_json=?, "
            "updated_at=? WHERE id=?",
            (
                (fields.get("title") or "").strip() or existing.get("title")
                or fields["name"],
                fields["name"],
                fields.get("chat_name"),
                fields.get("bio", ""),
                fields.get("personality", ""),
                fields.get("scenario", ""),
                fields.get("initial_message", ""),
                fields.get("example_dialogs", ""),
                fields.get("tags", "[]"),
                fields.get("alternate_greetings", "[]"),
                avatar,
                json.dumps(to_spec(fields), ensure_ascii=False),
                db.now(),
                character_id,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM characters WHERE id = ?", (character_id,)
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def _sibling_image(json_path: Path) -> Path | None:
    """Find the thumbnail paired with a sidecar .json by matching stem."""
    for suffix in IMAGE_SUFFIXES:
        candidate = json_path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def scan_folder(folder: Path, known: set[str]) -> int:
    """Index every card in one folder, in place.

    Two layouts are supported. A sidecar pair - Name.json holding the
    definition next to Name.png holding the thumbnail - and a self-contained
    PNG with the definition in its tEXt chunk. Sidecar pairs win when both
    exist for the same stem, because the .json is the stated source of truth.

    Source files are only ever read. Nothing is copied, moved, rewritten or
    deleted, so the folder stays exactly as its owner arranged it.
    """
    added = 0
    paired_images: set[Path] = set()

    for path in sorted(folder.glob("*.json")):
        if str(path.resolve()) in known:
            image = _sibling_image(path)
            if image:
                paired_images.add(image.resolve())
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            fields = normalise(raw)
            image = _sibling_image(path)
            avatar = ""
            if image:
                paired_images.add(image.resolve())
                avatar = _save_avatar(image.read_bytes(), path.stem)
            _index(path, fields, raw, "sidecar", avatar)
            known.add(str(path.resolve()))
            added += 1
        except Exception:
            # One malformed card must never stop the scan.
            continue

    for path in sorted(folder.glob("*.png")):
        resolved = path.resolve()
        if str(resolved) in known or resolved in paired_images:
            continue
        try:
            data = path.read_bytes()
            raw, spec = read_png(data)
            if not raw:
                continue
            fields = normalise(raw)
            avatar = _save_avatar(data, path.stem)
            _index(path, fields, raw, spec or "v2", avatar)
            known.add(str(resolved))
            added += 1
        except Exception:
            continue

    return added


def rescan() -> int:
    """Index new cards across cards/ and every watched folder.

    Nothing is ever removed from the index or from disk by this function.
    """
    from . import config

    conn = db.connect()
    try:
        known = {
            row["file_path"]
            for row in conn.execute("SELECT file_path FROM characters")
        }
    finally:
        conn.close()

    return sum(scan_folder(folder, known) for folder in config.card_folders())


# ---------------------------------------------------------------- macros


def apply_macros(text: str, char: str, user: str, persona: str) -> str:
    """Substitute the supported macros, case-insensitively.

    {{random}}, {{roll}}, {{time}} and {{date}} are deliberately absent: they
    would change the prompt prefix every turn and discard the KV cache.
    """
    if not text:
        return ""
    # An unfinished persona still has to render. A blank name becomes "user"
    # so a card that greets {{user}} never shows an empty gap.
    replacements = {
        "char": (char or "").strip() or "Character",
        "user": (user or "").strip() or "user",
        "persona": persona or "",
    }

    def substitute(match: re.Match) -> str:
        key = match.group(1).strip().lower()
        return replacements.get(key, match.group(0))

    # Double braces are the spec. Single braces are not, but plenty of cards
    # use them anyway, so the known keys are substituted in that form too -
    # narrowly, so ordinary prose in curly brackets is left alone.
    text = re.sub(r"\{\{\s*(\w+)\s*\}\}", substitute, text)
    known = "|".join(replacements)
    return re.sub(rf"\{{\s*({known})\s*\}}", substitute, text, flags=re.IGNORECASE)
