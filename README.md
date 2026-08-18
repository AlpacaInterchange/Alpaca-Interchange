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
- **Per-character chat history** — with start date, message count, size, and
  delete-with-confirmation
- **Branching conversations** — regenerate for alternatives, edit without
  destroying the original
- **Context management** — a live meter, and infrequent bulk trimming that
  keeps the prompt cache warm instead of discarding it every turn
- **Consistent prose style** — italic narration, plain dialogue, enforced on
  import, on replies, and optionally on your own messages
- **Reasoning models handled** — thinking is disabled at the request, so the
  reply budget is spent on the reply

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

## License

MIT. See [LICENSE](LICENSE).

