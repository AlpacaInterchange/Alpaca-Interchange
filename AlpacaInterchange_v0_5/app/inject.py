"""Where lore and script output are placed in the prompt.

This is the one decision that has to be made carefully, because the whole of
prompt.py is built around a single rule: nothing before the newest turn may
change between requests, or Ollama's KV cache is thrown away and the entire
prompt is reprocessed from the start.

Lore breaks that rule by design - which entries fire depends on what was just
said. So the placement is split:

    constant entries        the system block, at their declared position.
                            They are identical on every turn, so they cost the
                            cache nothing and can be honoured literally.

    keyword-triggered       the tail, after the newest message. This changes
    entries, and anything    every turn, which is exactly why it must not sit
    a script appended        in the cached prefix - and the tail is the
                            strongest position in the prompt anyway.

Turning on `lore_faithful` puts everything at its declared position instead,
matching JanitorAI exactly at the cost of a full reprocess on any turn where
the active set changes. It is off by default because the difference in output
is small and the difference in speed is not.
"""

from . import lore, prompt, scripts, settings

LORE_HEADING = "# What is true right now"
SCRIPT_PERSONALITY_HEADING = "# About the character, on this turn"
SCRIPT_SCENARIO_HEADING = "# About the scene, on this turn"


def _budget(cfg: dict) -> int:
    """How many tokens lore may occupy.

    A share of the prompt budget rather than a flat number, so raising the
    context size raises what lore is allowed to spend along with it.
    """
    num_ctx = int(cfg["num_ctx"])
    room = num_ctx - settings.derived_cap(cfg) - prompt.SAFETY_MARGIN
    return max(256, int(room * lore.DEFAULT_BUDGET_SHARE))


def collect(chat: dict, character: dict, persona: dict | None,
            history: list[dict], cfg: dict,
            run_scripts: bool = True) -> dict:
    """Everything the attached books and scripts contribute to this turn.

    `run_scripts` is false wherever the answer is only wanted for display -
    drawing the context meter, opening a chat - so that reading a conversation
    never executes a card's JavaScript. Scripts run when a reply is generated,
    and only then.
    """
    character_id = character["id"]
    factor = float(cfg.get("token_factor", 1.0))

    def estimate(text: str) -> int:
        return prompt.estimate(text, factor)

    extras = {"system_before": "", "system_after": "", "tail": "",
              "active": [], "report": [], "script_report": []}
    faithful = bool(cfg.get("lore_faithful"))

    # ---------------------------------------------------------- scripts
    personality_add = scenario_add = ""
    if run_scripts:
        attached = scripts.for_character(character_id)
        if attached:
            outcome = scripts.run_all(attached, character, persona, history)
            personality_add = outcome["personality_add"]
            scenario_add = outcome["scenario_add"]
            extras["script_report"] = outcome["report"]

    # ---------------------------------------------------------- lorebooks
    books = lore.for_character(character_id)
    tail_parts: list[str] = []
    before_parts: list[str] = []
    after_parts: list[str] = []

    if books:
        # Seeded on the turn, so the same turn always makes the same
        # probability rolls - the meter and the prompt cannot disagree.
        seed = (chat.get("id"), len(history))
        result = lore.activate(books, history, seed=seed)
        entries, _ = lore.apply_budgets(result["entries"], _budget(cfg),
                                        estimate)

        extras["report"] = result["report"]
        extras["active"] = [e["name"] for e in entries]

        for entry in entries:
            # A constant entry is the same on every turn, so it belongs in the
            # cached prefix where its declared position can be honoured.
            in_prefix = faithful or entry["constant"]
            if not in_prefix:
                tail_parts.append(entry["content"].strip())
            elif entry["position"] == "before_char":
                before_parts.append(entry["content"].strip())
            else:
                after_parts.append(entry["content"].strip())

    # Each region gets the lore heading once, above whatever entries landed
    # there, rather than one heading per entry.
    system_after: list[str] = []
    if before_parts:
        extras["system_before"] = f"{LORE_HEADING}\n" + "\n\n".join(before_parts)
    if after_parts:
        system_after.append(f"{LORE_HEADING}\n" + "\n\n".join(after_parts))

    tail: list[str] = []
    if tail_parts:
        tail.append(f"{LORE_HEADING}\n" + "\n\n".join(tail_parts))

    # A script appends to personality and scenario, which live in the system
    # block. Faithful mode puts its output back there, where JanitorAI would
    # have it; otherwise it joins the lore at the tail.
    for heading, text in ((SCRIPT_PERSONALITY_HEADING, personality_add),
                          (SCRIPT_SCENARIO_HEADING, scenario_add)):
        if not text:
            continue
        (system_after if faithful else tail).append(f"{heading}\n{text}")

    extras["system_after"] = "\n\n".join(system_after)
    extras["tail"] = "\n\n".join(tail)

    return extras
