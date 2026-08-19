# Alpaca-Interchange
Alpaca Interchange is a minimal, local, free chat application for Windows OS that provides a character card structure for interactive local chat purposes. Ollama and appropriate text models are required to be installed. (ollama, llm, character-cards, local-ai, self-hosted)
# Alpaca Interchange

A local character-chat application for [Ollama](https://ollama.com). Clean
card-gallery interface, standard character card support, and everything —
interface, cards, conversations — running on your own machine.

Binds to `127.0.0.1` only. No accounts, no telemetry, no outbound network
calls.

---

## Requirements

- **Python 3.10 or newer**
- **Ollama**, running at `127.0.0.1:11434`
- At least one model pulled, e.g. `ollama pull qwen3:8b`

A GPU is not required, but replies are far faster with one.

## Install

Download the release, unzip it anywhere, and run:

```
install.bat
```

That builds a virtual environment, installs dependencies, creates the
`Character Card` folder, generates the icon, and puts an **Alpaca Interchange**
shortcut in the folder and on your Desktop. It verifies every step and refuses
to report success if anything failed.

Launch from the shortcut. The interface opens at `http://127.0.0.1:8787`.

A bundled help character ships with the install — open **Alpaca Interchange
Help** in the library and ask it anything about the application.

### Other platforms

There is no launcher script for Linux or macOS yet, but nothing in the
application is Windows-specific:

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8787
```

## Features

- **Standard character cards** — V2 PNG, V3 PNG, `.charx`, and `.json`,
  including sidecar `.json` + `.png` pairs
- **Watched folders** — cards are indexed where they lie and never copied,
  moved, rewritten or deleted
- **Card editor** — every field, with live token counts and image upload
- **Independent length ranges** — two dual-grip sliders, one for character
  speech and one for narration, so a reply can be mostly narration, mostly
  speech, or balanced as the scene demands
- **Persona cards** — your side of the conversation, on a Persona tab beside
  Characters. Name, Age, Gender, Description; the name replaces `{{user}}`
- **Per-character chat history** — with start date, message count, size, and
  delete-with-confirmation
- **Branching conversations** — arrows step through versions and roll a new
  one from the end of the list, and editing forks rather than overwrites
- **Inline editing** — messages are edited in place, with every line visible
- **Continue** — a `»` control carries a reply on from where it stopped,
  keeping the shorter original as a version
- **Voice that survives long chats** — when context fills, example dialogs are
  replaced by a distilled style note rather than dropped entirely
- **Context management** — a live meter, and infrequent bulk trimming that
  keeps the prompt cache warm instead of discarding it every turn
- **Consistent prose style** — italic narration, plain dialogue, enforced on
  import, on replies, and optionally on your own messages
- **Reasoning models handled** — thinking is disabled at the request, so the
  reply budget is spent on the reply

## Personas

The main window has two folder tabs: **Characters** and **Persona**. A persona
is optional — without one, characters call you "user" and nothing breaks.

Persona cards look like character cards with a blue edge, and carry four
fields: Name, Age, Gender, Description. Only what you fill in reaches the
model. The Name replaces `{{user}}` and `{user}` anywhere a card uses them.

One persona is active at a time; press **Use** to switch, and the choice is
remembered. Each character's page states which name that character will call
you.

Personas live in the `Persona Card` folder, created at install beside
`Character Card` — one small `.json` each, optionally with a `.png` of the
same name. **That folder is authoritative**: saving in the app writes the
file, and Rescan reads every file back over the database, so a persona edited
in a text editor wins. Deleting one moves its files to `Persona Card/_removed`
rather than erasing them.

## Adding cards

Drop them into the `Character Card` folder beside the application and press
**Rescan**. Both layouts work:

```
Character Card/
  Valentines_Rose.json      <- definition
  Valentines_Rose.png       <- picture
  Some_Other_Card.png       <- or a single PNG with the definition embedded
```

Files in watched folders are **read only** — nothing is copied, moved,
rewritten or deleted, so your collection stays exactly as you arranged it.
Rescan only ever adds.

The **Import** button is the other route. It takes one file, converts it to an
embedded PNG, and stores a copy in `cards/`. Use it for one-offs. A bare
`.json` imported this way carries no picture, since a `.json` holds no image —
pair it with a `.png` in the watched folder instead.

`config.json` controls which folders are scanned:

```json
"card_folders": ["Character Card"]
```

Relative paths resolve against the application root; absolute paths work too,
and you can list as many as you like.

## Configuration

`config.json`:

| Key | Purpose |
|---|---|
| `port` | Interface port. Default `8787`. |
| `ollama_url` | Where Ollama is listening. |
| `card_folders` | Folders scanned for cards. |
| `persona_folder` | Where personas are stored. Authoritative on rescan. |
| `persona_folder` | Where personas are stored. Authoritative on rescan. |
| `icon_crop` | Region of the logo used for the icon: `[left, top, size]` as fractions. |

Everything else — model, context size, sampling, system prompt, format
switches — lives in the Settings drawer and persists between sessions.

## Branding

`AlpacaInterchange.png` at the application root is the source for the browser
tab icon and the header mark. Replace it and relaunch; both are regenerated
automatically. A `.bat` file cannot carry its own icon, which is why setup
creates a shortcut — the shortcut is what wears it.

## Where things live

```
app/                  backend
  cards.py            card parsing, writing, library indexing
  prompt.py           prompt assembly, budgeting, trimming
  format.py           prose style normaliser
  ollama.py           streaming client
  branding.py         icon generation
  main.py             routes
web/                  frontend, no build step - edit and refresh
Character Card/       your cards
Persona Card/         your personas
cards/                cards added via Import
avatars/              cached thumbnails
data/alpaca.db        chats, settings, library index
```

## Notes on behaviour

**Nothing is ever deleted.** Deleting a chat hides it; the rows stay in the
database. Trimming removes messages from the *prompt*, not from the transcript
— scroll up and the whole conversation is still there, with a divider marking
where the character's memory ends. Card files on disk are never modified.

**Both versions of every message are kept.** `content` is normalised to the
house prose style; `content_raw` is exactly what the model produced, so a
formatting change is never destructive.

**Trimming is deliberately infrequent and deep.** Evicting from the front of a
prompt invalidates the whole cache no matter how little comes out, so the
application waits until 95% of budget and then cuts back to 60%. That is one
slow turn roughly every fifty exchanges instead of a slow turn every time.

**Regenerating is nearly free.** It re-sends an identical prompt, so the cache
is fully warm and the reply starts immediately.

## Troubleshooting

**"Python was not found"** — Windows ships a placeholder `python.exe` that only
prints a message about the Microsoft Store. `install.bat` tries the `py`
launcher first to route around it. If it still fails, install Python from
python.org with **Add python.exe to PATH** ticked, or switch off the aliases
under Settings → Apps → Advanced app settings → App execution aliases.

**"Only one usage of each socket address is normally permitted"** — an earlier
copy is still running and holding port 8787. Close any other Alpaca
Interchange console window and launch again. The launcher detects this: if the
application is already running it opens that window rather than starting a
second one, and if a different program holds the port it moves to the next
free one and tells you. A browser tab showing an old interface, missing cards,
or the wrong icon is the same problem from the other end — that tab is
connected to the older copy.

**A banner says no model is selected** — Ollama is probably not running. Start
it, pull a model with `ollama pull`, then reopen Settings.

**Replies are slow** — check the line under the model dropdown in Settings.
Anything below `100% on GPU` means part of the model spilled into system
memory. On Windows the usual cause is the NVIDIA driver's sysmem fallback:
NVIDIA Control Panel → Manage 3D Settings → **CUDA - Sysmem Fallback Policy** →
**Prefer No Sysmem Fallback**.

**Replies come back empty** — some reasoning models spend their entire token
budget thinking. Thinking is disabled automatically, but if a model ignores
that, raise **Max new tokens** in Settings or choose a non-reasoning model.

## Reply length

Two sliders in Settings, each with a low and a high grip: **character speech**
and **narration**. They are independent — a reply can be mostly narration,
mostly speech, or balanced, depending on the scene.

Treat each range as the span the character moves *within*, not a limit on
every reply: the low end is a quiet beat, the high end a significant one. The
bars are logarithmic, so everyday settings sit mid-travel while 2,000 words
stays reachable, and the two grips can never come within 30 words of each
other — a collapsed range is a fixed target, and a fixed target produces
padding.

The reply token ceiling is derived from the two maximums and shown beneath the
bars; there is no separate token setting to keep in step.

The line the sliders produce is injected at send time and is deliberately not
part of the editable prompt, so there's no syntax to break by accident. Its
exact wording is displayed under the bars. *When* to be long or brief is
ordinary text in the system prompt and can be rewritten freely.

## Version history

**v0.2** — reply length replaced by two independent dual-grip ranges for
speech and narration, with a logarithmic scale, an enforced 30-word minimum
separation and a derived token ceiling; the length line injected at send time
rather than kept in the editable prompt; a rewritten default system prompt
covering plot progression and independent dynamic length; example dialogs
presented as a labelled style reference instead of fake conversation turns; a
distilled style digest that replaces examples when context fills so voice
survives long chats; per-reply speech and narration word counts recorded.

Later fixes in the same release: the active persona now applies to every
conversation, including those started before it existed, instead of being
frozen into a chat at the moment it was created — a chat that began without
one was previously left permanently anonymous, so the character was never
told who it was talking to; the persona is also stated as authoritative in
the prompt, overruling a card's own idea of who the reader is. Whether a
message is still in the character's memory is worked out for the branch on
screen rather than read from a flag left by the last generation, so stepping
back to an earlier version no longer shows it faded. `repeat_last_n` is set
to 384: Ollama's default of 64 tokens is shorter than a paragraph, which let
a model reproduce its own previous message word for word without the
repetition penalty ever seeing it. A re-roll widens the sampler by a fixed
step above the saved values, reverting on the next ordinary message. The
separate Regenerate button is gone — the forward arrow already did the same
thing from the end of the version list.

The length instruction moved out of the system block and is now sent last,
after the newest message. In the system block it sat ahead of the entire
character card, thousands of tokens from where the reply begins, and it was
part of the cached prefix — so it carried the least weight of anything in the
prompt *and* every slider adjustment invalidated the cache and forced a full
reprocess. Sent last it costs only its own length in prefill, applies to the
next reply immediately, and cannot drift backwards as the conversation grows.
It now states lengths in sentences as well as words, because nothing counts
words while it writes, and states explicitly that the character's reply length
does not follow the user's — measurement across a real chat showed narration
holding its range while speech collapsed to a third of its floor by mirroring
the user's own short messages.

Closing the browser tab now shuts the application down, within about five
seconds, after checkpointing the write-ahead log. The page holds one
`EventSource` open for its lifetime rather than sending a heartbeat —
browsers throttle timers in a background tab to roughly once a minute, so a
timed ping would be indistinguishable from a closed tab every time the window
was minimised, whereas a held connection is not throttled and drops the
instant the tab goes. A refresh reconnects inside the grace period, two tabs
are two connections, a generation in flight always finishes and is saved
first, and nothing shuts down before a browser has ever connected. The same
connection carries the Ollama status, so the new green/amber/red dot in the
top bar costs no extra requests and Ollama is probed at most every fifteen
seconds. The console window hides itself once the server is listening, the
page has connected and Ollama has answered — any failure short of that leaves
it visible with the reason in it — and there is a switch for it under Window
in Settings.

**v0.1** — persona cards with a Characters/Persona tab, stored as files in a
`Persona Card` folder created at install; a launcher that handles a busy port
and opens the browser only once the server answers; message bubbles sized
from the column rather than a percentage of themselves, which removes the
stray horizontal scrollbar; slim themed scrollbars; version arrows for
stepping through regenerated replies; in-place message editing; editing your
own last message now continues the conversation instead of leaving it without
a reply; short messages no longer wrap; settings close on save or on clicking
back into the window.

**v0.1.1** — example dialogs are parsed tolerantly. Cards label speakers in
many ways (`{{user}} text`, `Name : text`, `{{Name}}: text`, dashes, no colon
at all); the earlier parser accepted only `Name:` and silently discarded the
whole block when a card used anything else. Examples are the strongest
influence a card has on reply length and voice, so losing them made replies
noticeably shorter and flatter. If a card still cannot be split into turns,
the block is now passed through whole rather than dropped.

**v0** — first release.

## License

MIT. See [LICENSE](LICENSE).
