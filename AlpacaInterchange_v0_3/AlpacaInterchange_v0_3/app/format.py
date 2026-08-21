"""House prose style: italic narration, plain unquoted dialogue.

Enforcement runs in four layers. This module is layer three - a conservative
post-processor. Layer one is the instruction in the system prompt, layer two
is example anchoring (imported greetings and example dialogs are normalised so
the in-context examples demonstrate the target format, which holds a format
far better than a stated rule), and layer four is the renderer.

Nothing here is destructive: callers keep the model's raw output alongside the
normalised text, so a rule change can be replayed and any message reverted.
"""

import re

# Some models emit reasoning inline rather than in Ollama's thinking field.
_THINK_BLOCK = re.compile(
    r"<(think|thinking|reasoning)>.*?</\1>", re.DOTALL | re.IGNORECASE
)
_FENCE = re.compile(r"^\s*```")
_BOLD = re.compile(r"\*\*[^*]+\*\*")
# Underscore italics, but not underscores inside identifiers like snake_case.
_UNDERSCORE_ITALIC = re.compile(r"(?<![A-Za-z0-9_])_([^_\n]{1,300})_(?![A-Za-z0-9_])")
_QUOTED = re.compile(r"“([^”\n]+)”|\"([^\"\n]+)\"")


def _protect(text: str, pattern: re.Pattern, store: list) -> str:
    """Swap matches for placeholders so later rules cannot touch them."""

    def replace(match: re.Match) -> str:
        store.append(match.group(0))
        return f"\x00{len(store) - 1}\x00"

    return pattern.sub(replace, text)


def _restore(text: str, store: list) -> str:
    for index, value in enumerate(store):
        text = text.replace(f"\x00{index}\x00", value)
    return text


_ITALIC_SPAN = re.compile(r"\*[^*\n]*\*")
_TRIVIAL = re.compile(r"[\s.,;:!?—–\-]*$")


def _strip_quotes(line: str) -> str:
    """Unwrap spoken dialogue, but only when the line is clearly dialogue.

    The test is what remains once narration and the quoted spans themselves
    are taken out. If nothing substantive is left, the quotes were wrapping
    speech and come off:

        *She looks up.* "You're late."   ->  *She looks up.* You're late.

    If plain prose remains outside the quotes, the quoted span is being
    reported rather than spoken, and it is left alone:

        *He shrugs.* She said "go home" and shut the door.

    That asymmetry is deliberate. A blanket strip mangles the second case, and
    the first case is the one models actually produce when they drift.
    """
    matches = list(_QUOTED.finditer(line))
    if not matches:
        return line

    remainder = _QUOTED.sub("", line)
    remainder = _ITALIC_SPAN.sub("", remainder)
    if not _TRIVIAL.fullmatch(remainder.strip()):
        return line

    result = line
    for match in reversed(matches):
        inner = match.group(1) if match.group(1) is not None else match.group(2)
        result = result[: match.start()] + inner + result[match.end() :]
    return result


def _balance_asterisks(line: str) -> str:
    """Close a narration span the model left open at end of line."""
    if line.count("*") % 2 == 1:
        return line.rstrip() + "*"
    return line


def strip_reasoning(text: str) -> str:
    """Remove inline chain-of-thought blocks, wherever the model put them."""
    if not text:
        return text
    cleaned = _THINK_BLOCK.sub("", text)
    # An unclosed opening tag means everything after it is reasoning.
    match = re.search(r"<(think|thinking|reasoning)>", cleaned, re.IGNORECASE)
    if match:
        cleaned = cleaned[: match.start()]
    return cleaned.strip()


def normalise(text: str) -> str:
    """Apply house style to a completed message."""
    if not text:
        return text

    text = strip_reasoning(text)
    out_lines = []
    in_fence = False

    for line in text.split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
            out_lines.append(line)
            continue
        if in_fence or not line.strip():
            out_lines.append(line)
            continue

        bold: list[str] = []
        working = _protect(line, _BOLD, bold)
        working = _UNDERSCORE_ITALIC.sub(r"*\1*", working)
        working = _strip_quotes(working)
        working = _balance_asterisks(working)
        working = _restore(working, bold)
        out_lines.append(working)

    return "\n".join(out_lines)


def normalise_if(text: str, enabled: bool) -> str:
    return normalise(text) if enabled else text


_NARRATION_SPAN = re.compile(r"\*([^*]+)\*")


def count_prose(text: str) -> tuple[int, int]:
    """Return (speech words, narration words).

    The house style makes this separable: narration is wrapped in asterisks
    and everything else is spoken. Recording both is what lets the length
    ranges be checked against reality rather than assumed to work.
    """
    if not text:
        return 0, 0
    cleaned = strip_reasoning(text)
    narration = " ".join(_NARRATION_SPAN.findall(cleaned))
    speech = _NARRATION_SPAN.sub(" ", cleaned)

    def words(value: str) -> int:
        return len([w for w in re.split(r"\s+", value.strip()) if w])

    return words(speech), words(narration)
