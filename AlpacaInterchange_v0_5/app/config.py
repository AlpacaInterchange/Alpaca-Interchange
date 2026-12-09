"""Launch configuration, read from config.json at the app root."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8787,
    # Local LLM servers are found automatically on their usual ports (see
    # llm.py). These two only add addresses for detection to try first:
    # ollama_url is kept from earlier versions, and llm_servers takes any
    # number more, e.g. ["http://127.0.0.1:9090"].
    "ollama_url": "http://127.0.0.1:11434",
    "llm_servers": [],
    # Extra folders scanned for cards, in addition to cards/. Relative paths
    # resolve against the app root. Files in these folders are indexed where
    # they lie - never copied, moved, converted or written to.
    "card_folders": ["Character Card"],
    # Where personas are stored. This folder is authoritative: a rescan reads
    # every file in it over the database.
    "persona_folder": "Persona Card",
    # Lorebooks and scripts, in the JanitorAI shape. Both folders are watched
    # the same way the card folders are: drop a file in, rescan, and it is
    # indexed where it lies. Neither is copied, moved or rewritten by a scan.
    "lore_folder": "Lore",
    "script_folder": "Scripts",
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


def _resolved(key: str, fallback: str) -> Path:
    """One configured folder, made absolute and created if it is not there."""
    configured = load().get(key) or fallback
    path = Path(configured)
    if not path.is_absolute():
        path = ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def lore_folder() -> Path:
    return _resolved("lore_folder", "Lore")


def script_folder() -> Path:
    return _resolved("script_folder", "Scripts")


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
