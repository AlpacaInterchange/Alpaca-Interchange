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


# Card authors often annotate their examples for a human reader: notes about
# notation, "(this is a narration example)", OOC asides. Fed to the model as
# though the character had said them, they teach nothing useful and occupy the
# first, most influential example slots.
_META_LINE = re.compile(
    r"^\s*[\(\[\*_\s]*"
    r"(?:ooc\b|note\s*[:\-]|this\s+is\s+(?:an?|the)\b[^\n]{0,80}?"
    r"\b(?:example|notation|format|template)\b)",
    re.IGNORECASE,
)


def _is_meta(text: str) -> bool:
    """True for author commentary rather than something the character says."""
    return bool(_META_LINE.match(text.strip()))


def _speaker_patterns(char: str, user: str) -> list[tuple[re.Pattern, str]]:
    """Every way a card might label who is speaking.

    Cards in the wild are loose about this. The same file may write
    "{{user}} Hi", "Mara : text", "{{Mara}}: text" or "You - text". A parser
    that insists on one exact form silently discards the whole block, which
    costs the model its only demonstration of how the character actually
    writes.
    """
    patterns: list[tuple[re.Pattern, str]] = []

    def add(label: str, role: str) -> None:
        if not label:
            return
        escaped = re.escape(label.strip())
        # Speaker, then an optional separator, then the line. The separator may
        # be a colon (with or without a space before it), a dash, or nothing
        # at all beyond the space.
        patterns.append((
            re.compile(rf"^\s*{escaped}\s*(?::|-|–|—)?\s+(.*)$", re.IGNORECASE),
            role,
        ))
        patterns.append((
            re.compile(rf"^\s*{escaped}\s*(?::|-|–|—)\s*(.*)$", re.IGNORECASE),
            role,
        ))

    for label in (f"{{{{{char}}}}}", "{{char}}", char):
        add(label, "assistant")
    for label in (f"{{{{{user}}}}}", "{{user}}", user, "You"):
        add(label, "user")
    return patterns


def parse_example_dialogs(text: str, char: str, user: str) -> list[dict]:
    """Turn a card's example dialogs into alternating chat turns.

    Called with the raw field, before macro substitution, so that {{user}} and
    {{char}} are still recognisable as speaker labels.
    """
    if not text.strip():
        return []

    patterns = _speaker_patterns(char, user)
    messages: list[dict] = []

    for block in re.split(r"<START>", text, flags=re.IGNORECASE):
        for line in block.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue

            matched = False
            for pattern, role in patterns:
                found = pattern.match(stripped)
                if found:
                    content = found.group(1).strip()
                    if content:
                        messages.append({"role": role, "content": content})
                        matched = True
                    break
            if matched:
                continue

            # No speaker on this line. It continues the current turn, or - if
            # nothing has started yet - it is scene-setting written in the
            # character's own voice.
            if messages:
                messages[-1]["content"] += "\n" + stripped
            else:
                messages.append({"role": "assistant", "content": stripped})

    return [
        m for m in messages
        if m["content"].strip() and not _is_meta(m["content"])
    ]


def example_messages(character: dict, char_name: str, user_name: str,
                     persona_text: str) -> list[dict]:
    """Example dialogs, parsed and macro-expanded, ready for the prompt.

    If a card's examples cannot be split into turns at all, the whole block is
    passed through as a single sample rather than dropped. Losing a thousand
    tokens of the author's own demonstration - quietly - is much worse than
    including it in an imperfect shape.
    """
    raw = character.get("example_dialogs") or ""
    if not raw.strip():
        return []

    turns = parse_example_dialogs(raw, char_name, user_name)
    if not turns:
        turns = [{"role": "assistant", "content": raw.strip()}]

    return [
        {
            "role": turn["role"],
            "content": cards.apply_macros(
                turn["content"], char_name, user_name, persona_text
            ),
        }
        for turn in turns
    ]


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


def render_examples(character: dict, char_name: str, user_name: str,
                    persona_text: str) -> str:
    """Example dialogs as a labelled reference block.

    They used to be injected as conversation turns, which meant the model read
    them as the recent rhythm of this conversation and copied their length.
    Their job is voice and phrasing, so they are presented as a reference
    instead - the model still learns how the character talks without being
    told how long every reply should be.
    """
    turns = example_messages(character, char_name, user_name, persona_text)
    lines = []
    for turn in turns:
        who = char_name if turn["role"] == "assistant" else user_name
        lines.append(f"{who}: {turn['content']}")
    return "\n".join(lines)


def build_system_block(character: dict, persona: dict | None, cfg: dict,
                       style: str = "examples",
                       extras: dict | None = None) -> str:
    """The stable prefix. Identical for the whole life of a chat.

    `style` selects what carries the character's voice: the full example
    dialogs, the distilled digest that replaces them once context fills, or
    nothing at all when a card has neither.

    `extras` carries lorebook text that has earned a place inside the block
    rather than at the tail: entries marked constant, which are the same on
    every turn and therefore cost the cache nothing. `before_char` and
    `after_char` are honoured here literally - that is what those positions
    mean, and this is the only place they can be honoured.
    """
    char_name = character["name"]
    user_name = ((persona or {}).get("name") or "").strip() or "user"
    persona_text = persona_block(persona)
    extras = extras or {}

    def expand(text: str) -> str:
        return cards.apply_macros(text, char_name, user_name, persona_text)

    parts = [expand(cfg["system_prompt"])]

    if (extras.get("system_before") or "").strip():
        parts.append(expand(extras["system_before"].strip()))

    # The length instruction used to live here, second in the block. It has
    # moved to the tail - see length_tail() below - because an instruction
    # placed ahead of the whole character card is both the weakest position
    # available and part of the cached prefix, which made every slider
    # adjustment cost a full reprocess.

    if character.get("personality"):
        parts.append(f"# {char_name}\n{expand(character['personality'])}")
    if character.get("scenario"):
        # The card's Scenario field is the setting. There is no separate
        # world-settings concept anywhere in the application.
        parts.append(f"# Scenario\n{expand(character['scenario'])}")

    if (extras.get("system_after") or "").strip():
        parts.append(expand(extras["system_after"].strip()))
    # The persona is authoritative about who the reader is. Cards frequently
    # carry their own idea of "you" - a name, a job, a history - written for
    # whoever the author had in mind. Without an explicit ruling the model has
    # two candidates and picks whichever is nearer, which is how a character
    # ends up addressing someone who is not there.
    if persona_text:
        parts.append(
            f"# {user_name}\n"
            f"{user_name} is the person {char_name} is speaking to, and this "
            f"description of them is correct. If the character card describes "
            f"the other person differently, or calls them by another name, "
            f"this section wins. Address them as {user_name}.\n\n"
            f"{expand(persona_text)}"
        )
    elif user_name != "user":
        # A persona with a name but no description still settles the question
        # of what to call the reader.
        parts.append(
            f"# {user_name}\n"
            f"{char_name} is speaking to {user_name}. Address them as "
            f"{user_name}, whatever name the character card may use for the "
            f"other person."
        )

    if style == "examples":
        rendered = render_examples(character, char_name, user_name, persona_text)
        if rendered.strip():
            parts.append(f"# How {char_name} speaks\n{rendered}")
    elif style == "digest":
        digest = (character.get("style_digest") or "").strip()
        if digest:
            parts.append(f"# How {char_name} speaks\n{expand(digest)}")

    return "\n\n".join(part for part in parts if part.strip())


def length_tail(character: dict, persona: dict | None, cfg: dict) -> str:
    """The length instruction, addressed to this character and this reader.

    Sent as the final message on every turn. Because nothing follows it, and
    because it is rebuilt each time rather than stored in the transcript, it
    never drifts backwards in the context the way a system-block instruction
    does as the conversation grows in front of it.

    It costs its own length in prefill and nothing else: every message before
    it is unchanged from the previous turn, so the cache is still warm right
    up to the newest one.
    """
    from . import settings as settings_module

    char_name = character["name"]
    user_name = ((persona or {}).get("name") or "").strip() or "the user"
    return settings_module.length_lines(cfg, char=char_name, user=user_name)


def build(chat: dict, character: dict, persona: dict | None,
          history: list[dict], cfg: dict,
          extras: dict | None = None) -> tuple[list[dict], dict]:
    """Assemble the message list for Ollama and report what fitted.

    `extras` is what the lorebooks and scripts attached to this character had
    to say about this turn - see inject.py, which decides which parts of it
    belong in the cached prefix and which belong at the tail.
    """
    factor = float(cfg.get("token_factor", 1.0))
    num_ctx = int(cfg["num_ctx"])
    extras = extras or {}

    from . import settings as settings_module

    budget = num_ctx - settings_module.derived_cap(cfg) - SAFETY_MARGIN
    high = budget * float(cfg["trim_high_watermark"])
    low = budget * float(cfg["trim_low_watermark"])
    keep_recent = int(cfg["keep_recent_messages"])

    def assemble(style: str) -> str:
        text = build_system_block(character, persona, cfg, style, extras)
        if chat.get("pinned_note"):
            text += f"\n\n# Always remember\n{chat['pinned_note']}"
        return text

    style = "examples"
    system_text = assemble(style)
    fixed_tokens = estimate(system_text, factor)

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
        return fixed_tokens + sum(t["tokens"] for t in turns)

    evicted: list[int] = []
    dropped_examples = False

    if total() > high:
        # Voice is worth keeping even when the examples themselves are not.
        # The digest carries speech style at a fraction of the size, so a long
        # conversation stops sounding like a different character.
        style = "digest" if (character.get("style_digest") or "").strip() else "none"
        system_text = assemble(style)
        fixed_tokens = estimate(system_text, factor)
        dropped_examples = True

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
    messages.extend({"role": t["role"], "content": t["content"]} for t in turns)

    # Last, after the newest message, where it carries the most weight and
    # costs the least. It is never written to the transcript, so it does not
    # accumulate and it is rebuilt from the current slider values every turn.
    #
    # Joined onto the final user message rather than sent as a message of its
    # own. A trailing system message is the obvious way to express this and it
    # does not work: Ollama renders the model's chat template, and a great
    # many templates only handle a system role at position zero. Anything else
    # raises inside the template and comes back as a bare 500 from /api/chat
    # with no clue as to why. Joining it on introduces no new role and no
    # change of alternation, so it renders under every template.
    # Lore that fired on this turn, and anything the scripts appended, ride in
    # here rather than in the system block. Both change from turn to turn, and
    # anything that changes inside the cached prefix costs a full reprocess of
    # the whole prompt - so the one position that is free is also the one that
    # carries the most weight. The length instruction stays last of all.
    char_name = character["name"]
    user_name = ((persona or {}).get("name") or "").strip() or "user"
    persona_text = persona_block(persona)
    turn_extras = cards.apply_macros(
        (extras.get("tail") or "").strip(), char_name, user_name, persona_text
    )

    tail = length_tail(character, persona, cfg)
    if turn_extras:
        tail = f"{turn_extras}\n\n{tail}"

    if messages and messages[-1]["role"] == "user":
        messages[-1] = {
            "role": "user",
            "content": f"{messages[-1]['content']}\n\n{tail}",
        }
    else:
        # No user turn to join it to - a continuation, or a chat sitting on
        # its opening message.
        messages.append({"role": "user", "content": tail})
    tail_tokens = estimate(tail, factor)

    meta = {
        "used": total() + tail_tokens,
        "tail_tokens": tail_tokens,
        "budget": budget,
        "num_ctx": num_ctx,
        "system_tokens": fixed_tokens,
        "in_context_ids": [t["id"] for t in turns],
        "evicted_ids": evicted,
        "dropped_examples": dropped_examples,
        "style_source": style,
        "lore_tokens": estimate(turn_extras, factor),
        "lore_active": extras.get("active") or [],
        "script_report": extras.get("script_report") or [],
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
