"""Launch configuration, read from config.json at the app root."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8787,
    "ollama_url": "http://127.0.0.1:11434",
    # Extra folders scanned for cards, in addition to cards/. Relative paths
    # resolve against the app root. Files in these folders are indexed where
    # they lie - never copied, moved, converted or written to.
    "card_folders": ["Character Card"],
    # Where personas are stored. This folder is authoritative: a rescan reads
    # every file in it over the database.
    "persona_folder": "Persona Card",
    # Region of the logo used for the browser icon and the 32px header mark,
    # as fractions of the square edge: [left, top, size].
    "icon_crop": [0.28, 0.02, 0.50],
}


def load() -> dict:
    values = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            values.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return values


def card_folders() -> list[Path]:
    """Every folder to scan, deduplicated, existing ones only."""
    from . import db

    folders, seen = [], set()
    for entry in [db.CARDS_DIR] + list(load().get("card_folders", [])):
        path = Path(entry)
        if not path.is_absolute():
            path = ROOT / path
        resolved = path.resolve()
        if resolved.exists() and resolved not in seen:
            seen.add(resolved)
            folders.append(resolved)
    return folders
