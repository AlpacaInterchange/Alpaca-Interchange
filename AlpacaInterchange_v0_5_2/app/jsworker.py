"""The child process that actually runs card scripts.

It exists as a separate process for one reason: a script with a runaway loop
has to be stoppable, and Duktape holds the interpreter for the whole of an
evaluation. A thread could not be killed, so a hung script would take the
whole application down with it. Here the parent simply kills the process and
starts another one - see jsbox.py.

Protocol is one JSON object per line on stdin, one per line on stdout. The
process handles jobs until its input closes.
"""

import json
import re
import sys

# Host bridges Duktape or dukpy leave on the global object. None of them are
# part of the JanitorAI sandbox, and `require` in particular would let a card
# script reach the filesystem, so they are removed before user code is
# compiled rather than merely left undocumented.
STRIPPED = (
    "require", "Duktape", "dukpy", "__dukpy__", "print", "alert",
    "readFile", "writeFile", "modSearch", "Proxy", "Reflect",
)

# The harness the script runs inside. `context` is the JanitorAI toolbox:
# character.personality and character.scenario are writable, everything else is
# there to be read.
HARNESS = """
var __globals = this;
var __out = { logs: [], error: null };

(function () {
  var strip = %(stripped)s;
  for (var i = 0; i < strip.length; i++) {
    try { __globals[strip[i]] = undefined; } catch (e) {}
    try { delete __globals[strip[i]]; } catch (e) {}
  }
})();

function __render(value) {
  if (typeof value === "string") return value;
  try { return JSON.stringify(value); } catch (e) { return String(value); }
}

function __log(level, args) {
  if (__out.logs.length >= 200) return;
  var parts = [];
  for (var i = 0; i < args.length; i++) parts.push(__render(args[i]));
  __out.logs.push({ level: level, text: parts.join(" ") });
}

console = {
  log:   function () { __log("log", arguments); },
  info:  function () { __log("info", arguments); },
  warn:  function () { __log("warn", arguments); },
  error: function () { __log("error", arguments); },
  debug: function () { __log("debug", arguments); }
};

var context = %(context)s;

try {
  (function () {
%(source)s
  })();
} catch (__err) {
  __out.error = String(__err && __err.stack ? __err.stack : __err);
}

JSON.stringify({
  personality: String(context.character.personality),
  scenario: String(context.character.scenario),
  logs: __out.logs,
  error: __out.error
});
"""


def build_program(source: str, context: dict) -> tuple[str, int]:
    """The program to evaluate, and how far it pushed the script down it.

    The offset is what makes an error message useful. Duktape reports the line
    it failed on in the program it was given, which includes this harness -
    so a mistake on line 5 of a card script is reported as line 42, and the
    author goes looking at a part of the file that is not theirs.
    """
    values = {
        "stripped": json.dumps(list(STRIPPED)),
        "context": json.dumps(context, ensure_ascii=False),
        "source": source,
    }
    # json.dumps produces no newlines, so the prefix length is fixed and can
    # be measured directly rather than guessed at.
    prefix = HARNESS.split("%(source)s")[0] % {
        "stripped": values["stripped"], "context": values["context"],
    }
    return HARNESS % values, prefix.count("\n")


# Duktape writes positions as `<dukpy>:12` and `(<dukpy>:12:5)`.
_POSITION = re.compile(r"<dukpy>:(\d+)")


def rebase(message: str, offset: int) -> str:
    """Rewrite engine line numbers to line numbers in the card script."""
    def shift(match: re.Match) -> str:
        line = int(match.group(1)) - offset
        return f"line {line}" if line > 0 else "the script harness"

    return _POSITION.sub(shift, message or "")


def run(job: dict) -> dict:
    try:
        import dukpy
    except ImportError as exc:
        return {"ok": False, "logs": [],
                "error": f"No JavaScript engine installed: {exc}"}

    source = job.get("source") or ""
    context = job.get("context") or {}

    program, offset = build_program(source, context)

    try:
        raw = dukpy.evaljs(program)
    except Exception as exc:
        # A syntax error in the card script lands here, before any of it runs.
        return {"ok": False, "logs": [],
                "error": rebase(f"{type(exc).__name__}: {exc}", offset)}

    if not raw:
        return {"ok": False, "logs": [], "error": "The script returned nothing."}
    try:
        result = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as exc:
        return {"ok": False, "logs": [], "error": f"Unreadable script result: {exc}"}

    # An error thrown while the script ran is reported the same way, so both
    # kinds of failure point at the same line numbers.
    if result.get("error"):
        result["error"] = rebase(result["error"], offset)
    return {"ok": True, **result}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            job = json.loads(line)
        except json.JSONDecodeError:
            payload = {"ok": False, "logs": [], "error": "Malformed job."}
        else:
            try:
                payload = run(job)
            except Exception as exc:          # never let the worker die quietly
                payload = {"ok": False, "logs": [], "error": f"{type(exc).__name__}: {exc}"}

        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
