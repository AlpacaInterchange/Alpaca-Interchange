# Alpaca-Interchange
Alpaca Interchange is a minimal, local, free chat application for Windows OS that provides a character card structure for interactive local chat purposes. It works with Ollama, xOllama, llama.cpp, LM Studio and other local LLM servers, which it finds automatically; one of them and a suitable text model need to be installed. (ollama, llama-cpp, llm, character-cards, local-ai, self-hosted)
# Alpaca Interchange

A local character-chat application for the LLM server already on your
machine — [Ollama](https://ollama.com), xOllama, llama.cpp, LM Studio and the
other popular ones, found automatically. Clean card-gallery interface, standard character card support, and everything —
interface, cards, conversations — running on your own machine.

Binds to `127.0.0.1` only. No accounts, no telemetry, no outbound network
calls.

---

## Requirements

- **Python 3.10 or newer**
- **A local LLM server** with at least one model — for example Ollama with
  `ollama pull qwen3:8b`, or llama.cpp's `llama-server -m model.gguf`

## Model servers

Nothing to configure: on launch, and whenever Settings is opened, Alpaca
Interchange asks every well-known local port at once and lists whatever
answers. A scan takes about a second.

| Server | Port | Protocol |
|---|---|---|
| Ollama | 11434 | Ollama |
| xOllama | 22434 | Ollama |
| llama.cpp (`llama-server`) | 8080 | OpenAI-compatible |
| LM Studio | 1234 | OpenAI-compatible |
| KoboldCpp | 5001 | OpenAI-compatible |
| text-generation-webui | 5000 | OpenAI-compatible |
| vLLM | 8000 | OpenAI-compatible |
| Jan | 1337 | OpenAI-compatible |
| GPT4All | 4891 | OpenAI-compatible |

Anything else that speaks the OpenAI API (LocalAI, TabbyAPI, a server on an
unusual port) works too: type its address into **Other server address** in
Settings, or list it under `llm_servers` in `config.json`.

**Server** in Settings is *Auto-detect* by default: it uses whichever running
server has the selected model, and otherwise the first one found, Ollama-style
servers first. Choosing a server pins it — a pinned server that is down shows
red rather than being quietly swapped for another. **Rescan** looks again after
you start or stop one.

What differs between the two protocols:

- **Context size.** Ollama and xOllama take the Context size slider on every
  request. llama.cpp, LM Studio and the other OpenAI-style servers fix it when
  they load the model (llama.cpp's `-c`). Where the server reports its window,
  prompts are built to fit whichever of the two is smaller, and Settings says
  so under the slider.
- **Sampling.** Temperature, Top P and max tokens are standard. Top K and the
  repeat penalty are sent as the extra fields local servers accept; a strict
  server that refuses them is sent a plain request instead.
- **Thinking.** Switched off on both: `think=false` for Ollama, and
  `enable_thinking: false` in the chat template arguments for llama.cpp and
  vLLM.
- **GPU note.** Ollama-style servers report how much of the model is on the
  GPU. OpenAI-style servers do not, so Settings shows the loaded model only.

A GPU is not required, but replies are far faster with one.

## Install

Download the release, unzip it anywhere, and run:

```
install.bat
```

That builds a virtual environment, installs dependencies, creates the
`Character Card`, `Persona Card`, `Lore` and `Scripts` folders, generates the
icon, and puts an **Alpaca Interchange** shortcut in the folder and on your
Desktop. It verifies every step and refuses to report success if anything
failed.

The script engine (`dukpy`) is installed separately and its failure is not
fatal. Without it, lorebooks still work and the Scripts tab says plainly that
it cannot run anything.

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
- **Lorebooks** — JanitorAI-format keyword lore on its own tab, from its own
  watched folder, attachable to as many characters as you like
- **Card scripts** — JanitorAI-format JavaScript that runs before every reply,
  in a real sandbox, with a test runner and a portability check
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

The main window has four folder tabs: **Characters**, **Persona**, **Lore**
and **Scripts**. A persona is optional — without one, characters call you
"user" and nothing breaks.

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
  Example_Card.json         <- definition
  Example_Card.png          <- picture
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

## Lore and Scripts

Two more folder tabs, beside Characters and Persona, each backed by its own
watched folder. Both formats are JanitorAI's, so anything written for a bot
there works here and anything written here can go back.

Neither belongs to one character. A book or a script is a thing in your
library that says which characters it applies to — one book can serve a whole
cast, and one character can carry several of each.

```
Lore/
  Example_Lore.json         <- a JanitorAI or SillyTavern lorebook export
Scripts/
  Example_Script.js         <- plain JavaScript
```

Drop files in, press **Rescan**, then open one and tick the characters it
applies to. Nothing happens until you do — a book attached to nobody says so
on its card.

### Lorebooks

An entry fires when one of its keys turns up in the recent conversation, and
its text joins the prompt for that turn only. Every field a JanitorAI export
carries is honoured: primary and secondary keys with the four-way selective
logic, excluded keys, `constant`, `probability`, `position`, `insertion_order`,
`scan_depth`, token budgets, recursion, and entry stitching.

Three file layouts are read without being asked which you have: entries as a
string-keyed object (JanitorAI, SillyTavern World Info), entries as a list
(Character Card V3 `character_book`), or a bare list of entries.

**Whole-word matching is on by default.** Without it a key like `no` also
fires on "know" and "nothing", which in practice means half a book triggers on
every message. Turn it off per book if you actually want partial matches.

### Scripts

A script runs once before every reply and is handed the JanitorAI toolbox:

```js
context.character.name            // read only
context.character.chat_name       // read only
context.character.example_dialogs // read only
context.character.personality     // append to this
context.character.scenario        // append to this

context.chat.message_count
context.chat.last_message
context.chat.first_message_date
context.chat.last_bot_message_date
```

Two additions beyond that contract, both flagged in the interface so the
difference is never a surprise: `context.chat.history`, an array of recent
`{role, content}` turns, and `context.user`, the active persona. JanitorAI
supplies neither — a script that reads them there sees `undefined` and, if it
was written defensively with `|| []`, quietly does nothing.

The engine is Duktape, which is ES5 like JanitorAI's sandbox but more
forgiving — arrow functions and template strings run here and fail silently
there. The editor lists anything in a script that would not survive the trip
back.

Scripts run in a separate process that can be killed, so a runaway loop is
stopped after three seconds and costs you a warning rather than the
application. `require`, `Duktape` and the other host bridges are removed
before your code is compiled; there is no filesystem or network access.
`console.log` works and its output appears in the test panel.

**Test run** takes a message count and a last message, runs the script against
that made-up turn, and shows what it appended, what it logged, and how long it
took — so you find out whether a script works without spending a reply on it.

Scripts run only when a reply is generated. Opening a chat or reading the
context meter never executes one.

### Where it lands in the prompt

JanitorAI puts every entry at its declared position, before or after the
character definition. Here that position is inside the part of the prompt
Ollama keeps cached between turns, and anything that changes in there costs a
full reprocess of the whole prompt on that turn.

So the placement is split. Entries marked `constant` are identical every turn,
cost the cache nothing, and sit exactly where they say. Keyword-triggered
entries and script output go after your newest message instead — free, and the
strongest position in the prompt anyway.

**Place lore inside the character block** in Settings turns that off and puts
everything at its declared position, matching JanitorAI exactly. Turn it on if
a book genuinely depends on being read before the character definition; the
cost is a slow turn whenever the active set changes.

## Configuration

`config.json`:

| Key | Purpose |
|---|---|
| `port` | Interface port. Default `8787`. |
| `ollama_url` | An extra address for server detection to try first. Kept from earlier versions; servers are found automatically. |
| `llm_servers` | More addresses to try, e.g. `["http://127.0.0.1:9090"]`. |
| `card_folders` | Folders scanned for cards. |
| `persona_folder` | Where personas are stored. Authoritative on rescan. |
| `lore_folder` | Folder scanned for lorebooks. Default `Lore`. |
| `script_folder` | Folder scanned for card scripts. Default `Scripts`. |
| `icon_crop` | Region of the logo used for the icon: `[left, top, size]` as fractions. |

Everything else — server, model, context size, sampling, system prompt, format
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
  inject.py           where lore and script output land in the prompt
  lore.py             lorebook parsing and the activation pass
  scripts.py          the Scripts folder and the context object
  relocate.py         keeps the library attached to its files if the folder moves
  jsbox.py            script sandbox supervisor - starts and kills the child
  jsworker.py         the child process that runs the JavaScript
  format.py           prose style normaliser
  llm.py              finds local LLM servers and routes requests to one
  ollama.py           client for Ollama's API (Ollama, xOllama)
  openai_compat.py    client for OpenAI-style servers (llama.cpp, LM Studio...)
  branding.py         icon generation
  main.py             routes
web/                  frontend, no build step - edit and refresh
Character Card/       your cards
Persona Card/         your personas
Lore/                 your lorebooks
Scripts/              your card scripts
cards/                cards added via Import
avatars/              cached thumbnails
data/alpaca.db        chats, settings, library index, attachments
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

**A broken script never costs you a reply.** If it throws, hangs, or was never
runnable, the reason is reported and the character answers without it.

**Deleting a lorebook or a script does not erase it.** The file moves into a
`_removed` folder beside it, which the scanner ignores. Drag it back out and
Rescan to bring it back. Editing one keeps the version it replaced in
`_previous`, exactly as the card editor does.

**Lore probability rolls are stable within a turn.** An entry set to 40% is
decided once for a given turn rather than re-rolled on every read, so the
context meter always agrees with the prompt that gets sent and reopening a
chat cannot silently change what the character knows.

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

**A banner says no model is selected** — no LLM server is running, or none
has a model. Start one (Ollama, xOllama, llama.cpp, LM Studio...), then reopen
Settings and press Rescan.

**The dot is amber and says the model is not available** — the server that
answered does not have the model last selected (it was chosen on a different
server). Pick one of its models in Settings, or start the server that has it.

**llama.cpp replies are cut short or forget the start of the chat** — its
context window was set when it started. Restart `llama-server` with a larger
`-c`, then press Rescan; prompts are built to the window it reports.

**The Scripts tab says no JavaScript engine is installed** — `dukpy` did not
install. Add it and relaunch:

```
.venv\Scripts\python.exe -m pip install dukpy
```

**A lorebook is attached but nothing fires** — hover the context meter during
a chat; it lists the entries firing on the current turn. If it is empty, the
usual causes are an entry with no keys, a `scan_depth` shorter than the number
of messages since the keyword was last said, or a key that only appears inside
a longer word while whole-word matching is on.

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

**v0.5.2** — No more doubled cards after moving or copying the app folder.
Cards, lorebooks and scripts are remembered by the full path of their file, so
an install that had been moved or copied somewhere else indexed every file a
second time on its next launch: each card appeared twice, the old entry holding
the chats. A file the index does not know is now first matched by name against
entries whose file has gone from this install, and that entry is re-attached.
Duplicates made by earlier versions are merged back on launch: the oldest entry
keeps its id and takes the file, chats and lorebook and script links move to
it, and the rest are retired (kept in the database, not deleted; no file is
touched). Personas are re-read before any missing persona file is written, so a
moved install no longer gives each persona a second file.

**v0.5.1** — The browser opens and the console hides again on launch. In
v0.5.0 every health check rescanned all the known server ports, which took
longer than the launcher waited, so the browser never opened and the console
never hid. Health checks now use the last scan and one request to the server
in use, and the launcher waits on a new /api/ping that answers as soon as the
application is up.

**v0.5.0** — Any local LLM server, found automatically. Ollama, xOllama,
llama.cpp, LM Studio, KoboldCpp, text-generation-webui, vLLM, Jan and GPT4All
are detected on their usual ports in a single sub-second scan, identified by
what they answer, and listed in a new Server picker in Settings with a Rescan
button and a field for one more address. Auto-detect follows the selected
model to the server that has it; a pinned server stays pinned. Two protocol
clients sit behind one interface: Ollama's API, and the OpenAI-compatible API
with sampler extras, thinking switched off, token counts for calibration, and
schema-constrained JSON. For servers that fix their context window at load,
prompts are built to the window they report. Embedding-only and decision-only
models are left out of the model list. The status dot names the server, and
goes amber when the selected model is not on it.

**v0.4.0** — Lore and Scripts, in JanitorAI's formats, on two new folder tabs
with two new watched folders. A lorebook or a script is a library item in its
own right rather than a property of one card, and says which characters it
applies to; one book can serve a cast and one character can carry several of
each. The lorebook engine honours every field an export carries — secondary
keys with the four-way selective logic, excluded keys, `constant`,
`probability`, `position`, `insertion_order`, `scan_depth`, token budgets,
recursion and stitching — and reads all three layouts these files come in.
Scripts run in Duktape inside a separate process that can be killed, so a
runaway loop is stopped after three seconds instead of taking the application
with it; the host bridges are stripped before any card code is compiled. The
script editor has a test runner and flags anything that would not survive the
trip back to JanitorAI's ES5 sandbox. Placement is split so the prompt cache
survives: always-on entries sit in the cached prefix at their declared
position, triggered entries and script output go after your newest message,
and a setting restores JanitorAI's exact placement for anyone who needs it.

**v0.3.4** — a chat row on a character's page is now labelled with the persona
used in that conversation rather than the character's name, which was already
the heading directly above it and so distinguished nothing.

**v0.3.3** — opening messages are editable on tabs in the character editor:
First, then Alt 1, Alt 2 and so on, with + to add and x to delete after
confirming. This also closes a data-loss bug — the editor never sent
`alternate_greetings`, and the backend defaulted the field to empty, so
editing a card with alternate openings silently destroyed them. Avatar size in
the transcript is now a remembered, chat-wide toggle rather than per-image
state that was discarded on every redraw.

**v0.3.2** — a character's page has Delete, with confirmation. It hides the
record, hides that character's chats, and moves the card's files into a
`_removed` folder beside them — both halves matter, since hiding the row alone
leaves the file to be re-indexed as a new card on the next rescan. Nothing is
erased: put the files back and Rescan restores the character as itself, same
row and same identity, rather than as a duplicate. A card with no picture now
shows an empty frame instead of the browser's broken-image glyph.

**v0.3.1** — the card folder is now the source of truth for editing as well as
reading. New character writes a `.json` and `.png` pair into `Character Card`
instead of a lone PNG in `cards/`, and editing writes back to the file the card
came from — including a newly chosen picture, which previously reached the
database and nowhere else and so vanished as soon as anything re-read the
folder. The version being replaced is copied to `_previous` alongside it; the
scanner globs one level, so those copies never surface as duplicates. Avatars
are served with caching off: replacing a picture reuses its filename, so the
browser kept showing the old one and a saved image looked like a failed save.
The second name field is gone — `Character Name` is the only name, and it is
what the model is told; an imported card's nickname is preserved but no longer
editable.

**v0.3** — durability and portability for chat history. A copy of the database
is made once a day at launch, before any schema change, and on demand from
Settings; snapshots go to `data/backups` and none is ever removed. They use
`VACUUM INTO` rather than a file copy, which is the difference that matters:
the database runs in WAL mode, so copying `alpaca.db` by hand mid-session can
silently produce a file missing the most recent messages. The schema now
carries a `user_version` stamp, so a build that does not understand a database
refuses it instead of half-reading it and writing something incoherent back.

Chats can be saved to a `.json` file — one conversation from the arrow beside
it, or every conversation with a character from that character's page. The
export carries the full message tree, so alternate versions and edited
branches survive the round trip where a flat transcript would discard them,
and the character definition travels with it so the file opens on an install
that has never seen that card. Import recognises a saved chat and rebuilds it
rather than treating it as a card. An export depends on no database structure
at all, which makes it the one form of the history that no future change can
invalidate.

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
