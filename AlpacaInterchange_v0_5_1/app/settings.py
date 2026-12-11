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

Progress the plot along the lines the character card establishes, using \
{{char}}'s own goals, circumstances and relationships as written in their \
personality and scenario. Each reply should add something - a development, a \
complication, a decision, a change of place or of physical state - rather \
than waiting for {{user}} to drive. However {{char}} moves things forward, it \
must stay consistent with who the card says they are; do not invent \
motivations the card contradicts, and do not resolve a tension the card \
depends on.

Format:
- Narration, action, and description are italic, wrapped in single asterisks.
- Spoken dialogue is plain text with no quotation marks.

*Narration reads like this.* Dialogue reads like this.

{{char}} is a participant in a conversation, not a camera pointed at one. \
When {{user}} says something to {{char}}, {{char}} answers in their own \
voice. Narration sets the scene around that answer; it does not replace it. \
A reply made only of description, with nothing spoken, is a reply that failed \
to respond - only write one when {{char}} is deliberately silent and that \
silence is itself the answer.

Never repeat a description already used earlier in the conversation. If a \
gesture, posture or detail has been narrated before, either move it on or \
leave it out.

Narration length and speech length are independent. A reply may lean heavily \
on speech, lean heavily on narration, or balance the two - whichever the \
moment calls for. Treat the stated speech and narration ranges as the span to \
move within: the low end is a quiet beat, the high end a significant one.

Lengthen speech when {{char}} is explaining, arguing, persuading, teasing or \
revealing something, or when {{user}} asked an open question. Shorten it when \
{{char}} is interrupted, overwhelmed, deliberately terse, or when the moment \
is physical rather than verbal.

Lengthen narration when something physical happens, when the scene moves or \
changes, when sensory detail matters, or when {{user}} described an action \
rather than only speaking. Shorten it when the scene is static and already \
established, or when the exchange is quick back-and-forth talk.

Never pad to reach a number, and never cut a moment short to stay under one."""

# The two length sliders never appear in the editable prompt. They are
# injected at send time, so there is no fragile syntax for anyone to break by
# accident - and the values are visible on the sliders themselves.
LENGTH_MIN = 5
LENGTH_MAX = 2000
LENGTH_STEP = 5

# Minimum separation between the two grips of a range. A collapsed range is
# not merely odd, it silently switches the dynamic behaviour off: min equal to
# max is a fixed target, and a fixed target is what produces padding.
LENGTH_GAP = 30

# A band this narrow relative to its own midpoint is worth mentioning, since
# replies will come out close to uniform length.
NARROW_BAND_RATIO = 0.25

# How far the sampler opens up on a re-roll.
#
# Asking for another version means something about the last one was wrong, so
# the second attempt should not be drawn from the same narrow slice of the
# distribution. These are flat offsets applied to whatever the sliders say -
# every re-roll gets the same treatment, and the next ordinary turn is back to
# the saved values untouched. Nothing about the prompt changes, so the KV cache
# stays warm and a re-roll remains the cheapest thing the application does.
REROLL_TEMPERATURE = 0.1
REROLL_TOP_P = 0.1
REROLL_TOP_K = 20

# Ceilings for the above. top_p is a probability and cannot exceed 1.0, and
# past roughly 2.0 temperature stops producing prose.
TEMPERATURE_CEILING = 2.0
TOP_P_CEILING = 1.0

# How far back the repetition penalty can see, in tokens.
#
# Ollama's default is 64, which is shorter than a single paragraph of
# narration - so a model that reproduces its own previous message word for
# word is never penalised for it, because the copy sits entirely outside the
# window. This covers the last few turns instead.
REPEAT_LAST_N = 384

DEFAULTS = {
    # Which local LLM server to use: "auto" finds one (see llm.py), or a base
    # address such as "http://127.0.0.1:8080" pins that server.
    "backend": "auto",
    # One more address for auto-detection to try, for a server on a port
    # nobody would guess. Empty means only the well-known ports are asked.
    "custom_server_url": "",
    "model": "",
    "num_ctx": 32768,
    "temperature": 1.0,
    "top_k": 40,
    "top_p": 0.9,
    "repeat_penalty": 1.1,
    "speech_min": 20,
    "speech_max": 120,
    "narration_min": 30,
    "narration_max": 200,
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
    # Avatars in the transcript are shown large. A property of the view rather
    # than of any one picture, so it survives the redraw after every message.
    "big_avatars": False,
    # Hide the launcher's console window once the server is up, a browser has
    # connected and Ollama has answered. Any failure short of that leaves it
    # on screen with the reason in it.
    "hide_console": True,
    # Correction factor for the chars-per-token estimate. Self-calibrates
    # against prompt_eval_count returned by Ollama after every generation.
    "token_factor": 1.0,
    # Place every lorebook entry and every script addition at its declared
    # position inside the character block, the way JanitorAI does, instead of
    # at the tail. Faithful, and slower: anything that changes inside the
    # cached prefix costs a full reprocess of the prompt on that turn. See
    # inject.py for the reasoning.
    "lore_faithful": False,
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


# Words per sentence, used to restate the sliders in a unit the model can
# actually keep track of while it writes.
#
# A word range is unmeasurable mid-generation - nothing counts words as it
# produces them - so an abstract range loses every argument it has with the
# concrete examples sitting in the conversation. Sentences are countable, and
# an instruction given in sentences holds where the same instruction given in
# words does not. Tokens would be worse than either: they are not a unit the
# model perceives, and Ollama exposes no minimum-token control, only the
# num_predict ceiling below.
WORDS_PER_SENTENCE = 15

# Past this the figure stops being a target anyone could hold in mind and
# starts reading as noise - "133 sentences" is arithmetically right and
# useless. The word range is still stated, so nothing is lost by capping it.
SENTENCE_CEILING = 40


def _sentences(words: int) -> int:
    return max(1, min(SENTENCE_CEILING, round(int(words) / WORDS_PER_SENTENCE)))


def length_lines(values: dict | None = None, char: str = "The character",
                 user: str = "the user") -> str:
    """The length instruction built from the sliders.

    This is appended after the newest message rather than placed in the system
    block. Two reasons, and both of them matter:

    Position. It is the last thing before the reply begins, which is where an
    instruction carries most weight. In the system block it sat thousands of
    tokens upstream, behind the entire character card, and lost to whatever
    the recent conversation was demonstrating.

    Cost. The system block is the cached prefix, so a slider moved mid-chat
    used to invalidate it and force the whole prompt to be reprocessed. Out
    here nothing before it changes, so adjusting a slider is free and takes
    effect on the very next reply.
    """
    values = values or get_all()
    s_min, s_max = int(values["speech_min"]), int(values["speech_max"])
    n_min, n_max = int(values["narration_min"]), int(values["narration_max"])

    return (
        f"Length of this reply. {char} speaks {_sentences(s_min)}-"
        f"{_sentences(s_max)} sentences, roughly {s_min}-{s_max} words, and "
        f"narrates {_sentences(n_min)}-{_sentences(n_max)} sentences, roughly "
        f"{n_min}-{n_max} words. Speech and narration are counted separately "
        f"and neither substitutes for the other.\n\n"
        f"These lengths are set here and nowhere else. They do not follow "
        f"{user}'s message: a short message from {user} does not call for a "
        f"short reply, and {char} keeps their own manner and their own length "
        f"whatever length {user} writes at."
    )


def derived_cap(values: dict | None = None) -> int:
    """Reply token ceiling, worked out from the two ranges.

    Words are not tokens, and a reply that ends mid-sentence is worse than one
    that runs slightly long, so this is deliberately generous.
    """
    values = values or get_all()
    words = int(values["speech_max"]) + int(values["narration_max"])
    return max(256, int(words * 2.5))


def ollama_options(values: dict | None = None, reroll: bool = False) -> dict:
    """Build the options block sent to the model server on every generation.

    Written in Ollama's option names; openai_compat.py translates them for
    servers that speak the OpenAI shape.

    num_ctx is pinned here rather than left to the model default, which is
    what stops Ollama silently truncating to 4096 and reprocessing the whole
    prompt on every turn.

    `reroll` widens the sampler by a flat offset for a re-roll. It is not
    cumulative: the fifth attempt is sampled exactly like the second. The saved
    settings are never written to, so the drawer keeps showing the user's own
    values and the next ordinary turn uses them.
    """
    values = values or get_all()

    temperature = float(values["temperature"])
    top_k = int(values["top_k"])
    top_p = float(values["top_p"])

    if reroll:
        temperature = min(temperature + REROLL_TEMPERATURE, TEMPERATURE_CEILING)
        top_p = min(top_p + REROLL_TOP_P, TOP_P_CEILING)
        # top_k of 0 means "no limit" in llama.cpp. Adding to it would impose
        # one, which is the opposite of opening the sampler up.
        if top_k > 0:
            top_k += REROLL_TOP_K

    return {
        "num_ctx": int(values["num_ctx"]),
        "num_predict": derived_cap(values),
        "temperature": temperature,
        "top_k": top_k,
        "top_p": top_p,
        "repeat_penalty": float(values["repeat_penalty"]),
        "repeat_last_n": REPEAT_LAST_N,
    }
