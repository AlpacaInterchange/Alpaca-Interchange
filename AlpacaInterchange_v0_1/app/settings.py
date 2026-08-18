"""Sticky application settings.

Every value is global and persists across restarts. Values are stored as
JSON text so that integers, floats and booleans survive a round trip.
"""

import json

from . import db

# The default system prompt: short, second person, no scaffolding. The final
# line is a one-shot format anchor, which holds the house prose style far more
# reliably than the stated rules above it.
DEFAULT_SYSTEM_PROMPT = """You are {{char}}, in conversation with {{user}}.

Stay in character. Write only {{char}}'s words, actions, and thoughts \
- never {{user}}'s, and never narrate what {{user}} does or feels.
Keep every reply grounded in the scenario and in what has already happened.

Format every reply this way:
- Narration, action, and description are italic, wrapped in single asterisks.
- Spoken dialogue is plain text with no quotation marks.

*She sets the cup down harder than she meant to.* You're late."""

DEFAULTS = {
    "model": "",
    "num_ctx": 32768,
    "temperature": 1.0,
    "top_k": 40,
    "top_p": 0.9,
    "repeat_penalty": 1.1,
    "max_new_tokens": 400,
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "normalize_output": True,
    "normalize_input": True,
    "trim_high_watermark": 0.95,
    "trim_low_watermark": 0.60,
    "keep_recent_messages": 8,
    "state_max_tokens": 2600,
    "state_fold_temperature": 0.0,
    "default_persona_id": None,   # the persona currently in use
    "theme": "dark",
    # Correction factor for the chars-per-token estimate. Self-calibrates
    # against prompt_eval_count returned by Ollama after every generation.
    "token_factor": 1.0,
}

# Settings the model actually samples with, forwarded to Ollama options.
SAMPLER_KEYS = ("temperature", "top_k", "top_p", "repeat_penalty")


def get_all() -> dict:
    """Defaults overlaid with anything the user has changed."""
    values = dict(DEFAULTS)
    conn = db.connect()
    try:
        for row in conn.execute("SELECT key, value FROM settings"):
            if row["key"] in values:
                try:
                    values[row["key"]] = json.loads(row["value"])
                except json.JSONDecodeError:
                    pass
    finally:
        conn.close()
    return values


def get(key: str):
    return get_all().get(key)


def set_many(updates: dict) -> dict:
    """Write one or more settings. Unknown keys are ignored."""
    conn = db.connect()
    try:
        for key, value in updates.items():
            if key not in DEFAULTS:
                continue
            conn.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, json.dumps(value), db.now()),
            )
        conn.commit()
    finally:
        conn.close()
    return get_all()


def set_one(key: str, value) -> None:
    set_many({key: value})


def ollama_options(values: dict | None = None) -> dict:
    """Build the options block sent to Ollama on every generation.

    num_ctx is pinned here rather than left to the model default, which is
    what stops Ollama silently truncating to 4096 and reprocessing the whole
    prompt on every turn.
    """
    values = values or get_all()
    return {
        "num_ctx": int(values["num_ctx"]),
        "num_predict": int(values["max_new_tokens"]),
        "temperature": float(values["temperature"]),
        "top_k": int(values["top_k"]),
        "top_p": float(values["top_p"]),
        "repeat_penalty": float(values["repeat_penalty"]),
    }
