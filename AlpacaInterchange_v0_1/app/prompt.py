"""Prompt assembly, context budgeting and the sliding window.

The whole module is organised around one rule: nothing before the newest turn
may change between requests. That is what keeps Ollama's KV cache warm, and it
is why trimming happens in deep, infrequent chunks rather than one message at
a time.
"""

import json
import re

from . import cards, db

# Starting estimate before calibration. Corrected against prompt_eval_count.
CHARS_PER_TOKEN = 3.5
SAFETY_MARGIN = 256


def estimate(text: str, factor: float = 1.0) -> int:
    if not text:
        return 0
    return max(1, int(len(text) / CHARS_PER_TOKEN * factor))


def calibrate(estimated: int, actual: int, factor: float) -> float:
    """Fold a real token count into the running correction factor.

    Ollama reports prompt_eval_count after every generation, so the estimator
    converges on the loaded model's real tokenisation within a few turns and
    Alpaca Interchange never needs a tokeniser dependency.
    """
    if estimated <= 0 or actual <= 0:
        return factor
    observed = actual / estimated * factor
    observed = min(max(observed, 0.5), 2.0)
    blended = factor * 0.7 + observed * 0.3
    # Clamp the running factor too, not just each sample. An unclamped EMA
    # could compound across turns; drifting low is the dangerous direction,
    # since underestimating tokens lets the prompt exceed num_ctx and get
    # truncated by Ollama.
    return round(min(max(blended, 0.5), 2.0), 4)


def parse_example_dialogs(text: str, char: str, user: str) -> list[dict]:
    """Turn a card's example dialogs into alternating chat turns."""
    if not text.strip():
        return []

    messages: list[dict] = []
    for block in re.split(r"<START>", text, flags=re.IGNORECASE):
        for line in block.split("\n"):
            line = line.strip()
            if not line:
                continue
            lowered = line.lower()
            if lowered.startswith(f"{char.lower()}:"):
                messages.append(
                    {"role": "assistant", "content": line[len(char) + 1 :].strip()}
                )
            elif lowered.startswith(f"{user.lower()}:"):
                messages.append(
                    {"role": "user", "content": line[len(user) + 1 :].strip()}
                )
            elif messages:
                messages[-1]["content"] += "\n" + line
    return [m for m in messages if m["content"]]


def active_path(conn, chat_id: int, leaf_id: int | None) -> list[dict]:
    """Walk from the active leaf up to the root, then reverse.

    This is the whole rendering algorithm. Swipes are siblings, branches are
    alternate paths, and neither needs a special case.
    """
    if not leaf_id:
        return []
    by_id = {
        row["id"]: dict(row)
        for row in conn.execute(
            "SELECT * FROM messages WHERE chat_id = ? AND deleted_at IS NULL",
            (chat_id,),
        )
    }
    path = []
    node = by_id.get(leaf_id)
    while node:
        path.append(node)
        node = by_id.get(node["parent_id"]) if node["parent_id"] else None
    path.reverse()
    return path


def persona_block(persona: dict | None) -> str:
    """Render the active persona for the prompt.

    Age and gender are only stated when filled in, so a half-finished persona
    contributes what it has instead of a row of empty labels.
    """
    if not persona:
        return ""
    parts = []
    facts = []
    if (persona.get("age") or "").strip():
        facts.append(f"Age: {persona['age'].strip()}")
    if (persona.get("gender") or "").strip():
        facts.append(f"Gender: {persona['gender'].strip()}")
    if facts:
        parts.append(". ".join(facts) + ".")
    if (persona.get("description") or "").strip():
        parts.append(persona["description"].strip())
    return "\n".join(parts)


def build_system_block(character: dict, persona: dict | None, cfg: dict) -> str:
    """The stable prefix. Identical for the whole life of a chat."""
    char_name = character.get("chat_name") or character["name"]
    user_name = ((persona or {}).get("name") or "").strip() or "user"
    persona_text = persona_block(persona)

    def expand(text: str) -> str:
        return cards.apply_macros(text, char_name, user_name, persona_text)

    parts = [expand(cfg["system_prompt"])]

    if character.get("personality"):
        parts.append(f"# {char_name}\n{expand(character['personality'])}")
    if character.get("scenario"):
        # The card's Scenario field is the setting. There is no separate
        # world-settings concept anywhere in the application.
        parts.append(f"# Scenario\n{expand(character['scenario'])}")
    if persona_text:
        parts.append(f"# {user_name}\n{expand(persona_text)}")

    return "\n\n".join(part for part in parts if part.strip())


def build(chat: dict, character: dict, persona: dict | None, history: list[dict],
          cfg: dict) -> tuple[list[dict], dict]:
    """Assemble the message list for Ollama and report what fitted.

    Returns (messages, meta) where meta carries the token accounting the UI
    shows in the context meter and the ids that were evicted this turn.
    """
    factor = float(cfg.get("token_factor", 1.0))
    num_ctx = int(cfg["num_ctx"])
    budget = num_ctx - int(cfg["max_new_tokens"]) - SAFETY_MARGIN
    high = budget * float(cfg["trim_high_watermark"])
    low = budget * float(cfg["trim_low_watermark"])
    keep_recent = int(cfg["keep_recent_messages"])

    char_name = character.get("chat_name") or character["name"]
    user_name = ((persona or {}).get("name") or "").strip() or "user"

    system_text = build_system_block(character, persona, cfg)
    if chat.get("pinned_note"):
        system_text += f"\n\n# Always remember\n{chat['pinned_note']}"

    # The state tracker renders in here in P2. The slot exists now so the
    # assembly order never has to change.
    state_text = ""
    if state_text:
        system_text += f"\n\n# Story so far\n{state_text}"

    fixed_tokens = estimate(system_text, factor)

    examples = parse_example_dialogs(
        cards.apply_macros(
            character.get("example_dialogs") or "", char_name, user_name, ""
        ),
        char_name,
        user_name,
    )
    example_tokens = sum(estimate(m["content"], factor) for m in examples)

    turns = [
        {
            "id": m["id"],
            "role": m["role"],
            "content": m["content"],
            "tokens": m["token_estimate"] or estimate(m["content"], factor),
        }
        for m in history
    ]

    def total() -> int:
        return fixed_tokens + example_tokens + sum(t["tokens"] for t in turns)

    evicted: list[int] = []
    dropped_examples = False

    if total() > high:
        # Examples have done their work by now; they go first.
        if examples:
            examples, example_tokens, dropped_examples = [], 0, True

        # Trim deep, not shallow. Eviction from the front invalidates the
        # entire prefix cache no matter how little is removed, so paying that
        # cost once per fifty exchanges beats paying it every single turn.
        while total() > low and len(turns) > keep_recent:
            evicted.append(turns[0]["id"])
            turns.pop(0)

        # History must open on a user turn; some chat templates behave badly
        # when the first message is from the assistant.
        while len(turns) > keep_recent and turns and turns[0]["role"] != "user":
            evicted.append(turns[0]["id"])
            turns.pop(0)

    messages = [{"role": "system", "content": system_text}]
    messages.extend({"role": m["role"], "content": m["content"]} for m in examples)
    messages.extend({"role": t["role"], "content": t["content"]} for t in turns)

    meta = {
        "used": total(),
        "budget": budget,
        "num_ctx": num_ctx,
        "system_tokens": fixed_tokens,
        "in_context_ids": [t["id"] for t in turns],
        "evicted_ids": evicted,
        "dropped_examples": dropped_examples,
    }
    return messages, meta


def mark_context(conn, chat_id: int, in_context_ids: list[int]) -> None:
    """Record which messages made the last prompt.

    Eviction is a prompt-assembly decision, not a data decision. Nothing is
    deleted; this flag only drives the faded divider in the transcript.
    """
    keep = set(in_context_ids)
    for row in conn.execute(
        "SELECT id FROM messages WHERE chat_id = ? AND deleted_at IS NULL",
        (chat_id,),
    ).fetchall():
        conn.execute(
            "UPDATE messages SET in_context = ? WHERE id = ?",
            (1 if row["id"] in keep else 0, row["id"]),
        )
