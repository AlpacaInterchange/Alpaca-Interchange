"""Alpaca Interchange - a local character-chat frontend over Ollama.

Binds to 127.0.0.1 only. Makes no outbound network calls of any kind.
"""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import (archive, branding, cards, console, db, format as house,
               lifecycle, ollama, personas as persona_store, prompt, settings)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    branding.refresh()
    cards.rescan()
    # Give any file-less persona a file, then let the folder win.
    persona_store.sync()
    await ensure_model()
    yield


async def ensure_model() -> None:
    """Select a model on first run so a fresh install can just be used.

    Without this the app starts with no model set and every generation stops
    before it reaches Ollama - which reads as "the output is broken" rather
    than "nothing is configured yet".
    """
    if settings.get("model"):
        return
    try:
        available = await ollama.list_models()
    except Exception:
        return
    if available:
        settings.set_one("model", available[0]["name"])


app = FastAPI(title=branding.APP_NAME, lifespan=lifespan)


# ------------------------------------------------------------- helpers


def fetch_one(table: str, row_id: int) -> dict:
    conn = db.connect()
    try:
        row = conn.execute(
            f"SELECT * FROM {table} WHERE id = ? AND deleted_at IS NULL", (row_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(404, f"No {table[:-1]} with id {row_id}")
    return dict(row)


def resolve_persona(chat: dict) -> dict | None:
    """The persona this chat should be using, right now.

    A chat used to keep whichever persona was active on the day it was
    created, for ever. A conversation started before a persona existed -
    or before one was made active - therefore had no persona for the rest of
    its life: the character was never told who it was talking to, and the
    transcript showed a nameless "U" beside every message the user sent.

    The active persona is resolved on every read and every send instead, and
    an orphaned chat is quietly adopted by it, so switching personas takes
    effect immediately rather than only in new conversations.
    """
    persona_id = chat.get("persona_id")
    if not persona_id:
        persona_id = settings.get("default_persona_id")
        if not persona_id:
            return None
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE chats SET persona_id = ? WHERE id = ?",
                (persona_id, chat["id"]),
            )
            conn.commit()
        finally:
            conn.close()
        chat["persona_id"] = persona_id

    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT * FROM personas WHERE id = ? AND deleted_at IS NULL",
            (persona_id,),
        ).fetchone()
    finally:
        conn.close()
    # A retired persona leaves the chat without one rather than raising.
    return dict(row) if row else None


def sse(event: str, payload: dict) -> str:
    return f"data: {json.dumps({'event': event, **payload})}\n\n"


# ------------------------------------------------------- connection status

# How often Ollama is actually asked. The page is told on every push, but
# there is no reason to probe the server every second to draw one dot.
STATUS_CACHE_SECONDS = 15.0
STATUS_PUSH_SECONDS = 5.0

_status: dict = {"state": "red", "model": "", "detail": "Not checked yet."}
_status_at = 0.0
_console_settled = False


async def connection_status(force: bool = False) -> dict:
    """Green, amber or red, with something useful in the tooltip.

    Amber and red are different problems with different fixes - Ollama not
    running versus running with nothing chosen - so they are worth telling
    apart at a glance rather than both reading as "broken".
    """
    global _status, _status_at, _console_settled

    now = time.monotonic()
    if not force and _status_at and now - _status_at < STATUS_CACHE_SECONDS:
        return _status

    health = await ollama.health()
    model = settings.get("model") or ""

    if not health.get("ok"):
        _status = {
            "state": "red",
            "model": model,
            "detail": f"Cannot reach Ollama. {health.get('error', '')}".strip(),
        }
    elif not model:
        _status = {
            "state": "amber",
            "model": "",
            "detail": "Ollama is running, but no model is selected.",
        }
    else:
        _status = {
            "state": "green",
            "model": model,
            "detail": f"Connected to Ollama. Model: {model}",
        }
    _status_at = now

    # The console hides only once everything it might have had to report is
    # known to be working: the server is up, a browser has arrived, and Ollama
    # answered. A failure at any of those stages leaves the window on screen
    # with the reason in it.
    if (not _console_settled and _status["state"] == "green"
            and lifecycle.client_count() > 0):
        _console_settled = True
        if settings.get("hide_console"):
            console.hide()

    return _status


@app.get("/api/live")
async def live(request: Request):
    """The connection that keeps the application alive.

    Held open for the life of the page. It carries the status of the Ollama
    connection downstream, and its existence is what says a browser is still
    watching - see lifecycle.py for why this is a held connection rather than
    a heartbeat.
    """
    token = lifecycle.connect()

    async def stream():
        try:
            yield sse("status", await connection_status(force=True))
            while True:
                await asyncio.sleep(STATUS_PUSH_SECONDS)
                if await request.is_disconnected():
                    break
                yield sse("status", await connection_status())
        finally:
            lifecycle.disconnect(token)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                 "Connection": "keep-alive"},
    )


# ------------------------------------------------------- archive and export


def _download(payload: dict, filename: str) -> Response:
    """Hand a dictionary to the browser as a file."""
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/chats/{chat_id}/export")
async def export_chat(chat_id: int):
    """One conversation as a portable file, message tree and all."""
    try:
        payload = archive.export_chat(chat_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    stem = archive.safe_stem(
        payload["chat"].get("title") or payload["character"].get("name") or "chat"
    )
    return _download(payload, f"{stem}-chat.json")


@app.get("/api/characters/{character_id}/export")
async def export_character(character_id: int):
    """Every conversation with one character, in a single file."""
    try:
        payload = archive.export_character(character_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    stem = archive.safe_stem(payload["character"].get("name") or "character")
    return _download(payload, f"{stem}-chats.json")


@app.post("/api/chats/import")
async def import_chats(file: UploadFile = File(...)):
    """Rebuild an exported conversation. Always creates a new chat."""
    try:
        payload = json.loads((await file.read()).decode("utf-8"))
        return archive.import_payload(payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(400, f"Could not read that file: {exc}")


@app.get("/api/backups")
async def list_backups():
    folder = archive.backups_dir()
    files = sorted(folder.glob("*.db"), reverse=True)
    return {"backups": [{"name": f.name, "bytes": f.stat().st_size}
                        for f in files]}


@app.post("/api/backups")
async def make_backup():
    """Take a snapshot on demand. Safe while the application is running."""
    try:
        path = archive.snapshot(tag="manual")
    except Exception as exc:
        raise HTTPException(500, f"Backup failed: {exc}")
    if path is None:
        raise HTTPException(400, "There is no database to back up yet.")
    return {"name": path.name, "bytes": path.stat().st_size}


@app.get("/api/console")
async def console_state():
    return {"available": console.available(), "visible": console.is_visible()}


@app.post("/api/console")
async def set_console(request: Request):
    """Show or hide the console window, and remember the choice."""
    body = await request.json()
    visible = bool(body.get("visible"))
    settings.set_one("hide_console", not visible)
    applied = console.set_visible(visible)
    return {"available": console.available(), "visible": visible,
            "applied": applied}


# ------------------------------------------------------------- system


@app.get("/api/health")
async def health():
    status = await ollama.health()
    status["settings"] = settings.get_all()
    return status


@app.get("/api/models")
async def models():
    try:
        return {"models": await ollama.list_models()}
    except Exception as exc:
        return {"models": [], "error": str(exc)}


@app.get("/api/settings")
async def read_settings():
    return settings.get_all()


@app.patch("/api/settings")
async def write_settings(request: Request):
    return settings.set_many(await request.json())


# ------------------------------------------------------------- library


@app.get("/api/characters")
async def list_characters(q: str = "", tag: str = ""):
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM characters WHERE deleted_at IS NULL "
            "ORDER BY COALESCE(NULLIF(title,''), name) COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()

    out = []
    for row in db.rows_to_dicts(rows):
        row["tags"] = json.loads(row["tags"] or "[]")
        row["alternate_greetings"] = json.loads(row["alternate_greetings"] or "[]")
        # A card whose definition was hidden by its creator exports with an
        # empty Personality. It will chat, badly, from the greeting alone, so
        # the library flags it rather than letting you find out mid-scene.
        row["has_definition"] = bool((row.get("personality") or "").strip())
        haystack = f"{row.get('title') or ''} {row['name']} {row['bio']}".lower()
        if q and q.lower() not in haystack:
            continue
        if tag and tag not in row["tags"]:
            continue
        out.append(row)
    return {"characters": out}


@app.get("/api/characters/{character_id}")
async def read_character(character_id: int):
    row = fetch_one("characters", character_id)
    row["tags"] = json.loads(row["tags"] or "[]")
    row["alternate_greetings"] = json.loads(row["alternate_greetings"] or "[]")
    row["has_definition"] = bool((row.get("personality") or "").strip())
    return row


@app.post("/api/characters/import")
async def import_character(file: UploadFile = File(...)):
    data = await file.read()
    try:
        return cards.import_bytes(data, file.filename or "card.png")
    except Exception as exc:
        raise HTTPException(400, str(exc))


CARD_FIELDS = (
    "title",
    "name",
    "bio",
    "personality",
    "scenario",
    "initial_message",
    "example_dialogs",
    "tags",
)


async def _card_form(request: Request) -> tuple[dict, bytes | None]:
    """Read the editor form, with an optional image."""
    form = await request.form()
    fields = {key: (form.get(key) or "") for key in CARD_FIELDS}

    # Tags arrive as a comma-separated string and are capped at ten, as in JAI.
    raw_tags = [t.strip() for t in (fields["tags"] or "").split(",")]
    fields["tags"] = json.dumps([t for t in raw_tags if t][:10])
    fields["alternate_greetings"] = form.get("alternate_greetings") or "[]"
    fields["creator"] = form.get("creator") or ""

    upload = form.get("image")
    image = await upload.read() if hasattr(upload, "read") else None
    return fields, image


@app.post("/api/characters")
async def create_character(request: Request):
    """Author a new card. Written into cards/ as a portable V2+V3 PNG."""
    fields, image = await _card_form(request)
    if not fields["name"].strip():
        raise HTTPException(400, "A character needs a name.")
    return cards.create(fields, image)


@app.put("/api/characters/{character_id}")
async def update_character(character_id: int, request: Request):
    """Edit a card's definition.

    For cards this application authored, the PNG in cards/ is rewritten too. For cards
    indexed from a watched folder, only the application's own record changes - the
    source file you put there is never modified.
    """
    existing = fetch_one("characters", character_id)
    fields, image = await _card_form(request)
    if not fields["name"].strip():
        raise HTTPException(400, "A character needs a name.")
    return cards.update(character_id, existing, fields, image)


@app.post("/api/library/rescan")
async def rescan_library():
    """Reindex both folders. Persona files are read over the database."""
    added = cards.rescan()
    persona_result = persona_store.sync()
    return {"added": added, "personas": persona_result["indexed"]}


@app.get("/api/avatars/{name}")
async def avatar(name: str):
    path = db.AVATARS_DIR / Path(name).name
    if not path.exists():
        raise HTTPException(404, "No such avatar")
    # Replacing a picture reuses the filename, so without this the browser
    # keeps showing the old one and the new image looks like it never saved.
    return FileResponse(path, headers={"Cache-Control": "no-store, must-revalidate"})


# ------------------------------------------------------------- personas


@app.get("/api/personas")
async def list_personas():
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM personas WHERE deleted_at IS NULL "
            "ORDER BY name COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()
    active = settings.get("default_persona_id")
    personas = db.rows_to_dicts(rows)
    for persona in personas:
        persona["is_active"] = persona["id"] == active
    return {"personas": personas, "active_id": active}


PERSONA_FIELDS = ("name", "age", "gender", "description")


async def _persona_form(request: Request) -> tuple[dict, bytes | None]:
    form = await request.form()
    fields = {key: (form.get(key) or "").strip() for key in PERSONA_FIELDS}
    upload = form.get("image")
    image = await upload.read() if hasattr(upload, "read") else None
    return fields, image


@app.post("/api/personas")
async def create_persona(request: Request):
    """Create a persona.

    Every field is optional. An unnamed persona still works - it simply
    resolves to "user" wherever a card asks for the reader's name.
    """
    import uuid as uuidlib

    fields, image = await _persona_form(request)
    fields["uuid"] = str(uuidlib.uuid4())
    # The file is written first, so the folder is never behind the database.
    file_path = persona_store.write(fields, image)

    stamp = db.now()
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO personas (uuid, file_path, name, age, gender, "
            "description, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (fields["uuid"], file_path, fields["name"], fields["age"],
             fields["gender"], fields["description"], stamp, stamp),
        )
        persona_id = cursor.lastrowid
        if image:
            conn.execute(
                "UPDATE personas SET avatar_path = ? WHERE id = ?",
                (persona_store.cache_avatar(persona_id, Path(file_path).with_suffix(".png")),
                 persona_id),
            )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM personas WHERE id = ?", (persona_id,)
        ).fetchone()
    finally:
        conn.close()

    # The first persona becomes the active one, so a new install is usable
    # without a second click.
    if not settings.get("default_persona_id"):
        settings.set_one("default_persona_id", persona_id)
    return dict(row)


@app.put("/api/personas/{persona_id}")
async def update_persona(persona_id: int, request: Request):
    import uuid as uuidlib

    existing = fetch_one("personas", persona_id)
    fields, image = await _persona_form(request)
    fields["uuid"] = existing.get("uuid") or str(uuidlib.uuid4())
    fields["file_path"] = existing.get("file_path")
    file_path = persona_store.write(fields, image)

    conn = db.connect()
    try:
        conn.execute(
            "UPDATE personas SET uuid=?, file_path=?, name=?, age=?, gender=?, "
            "description=?, updated_at=? WHERE id=?",
            (fields["uuid"], file_path, fields["name"], fields["age"],
             fields["gender"], fields["description"], db.now(), persona_id),
        )
        if image:
            conn.execute(
                "UPDATE personas SET avatar_path = ? WHERE id = ?",
                (persona_store.cache_avatar(persona_id, Path(file_path).with_suffix(".png")),
                 persona_id),
            )
        conn.commit()
    finally:
        conn.close()
    return fetch_one("personas", persona_id)


@app.post("/api/personas/{persona_id}/activate")
async def activate_persona(persona_id: int):
    """Make this the persona every new chat uses. Remembered between runs."""
    fetch_one("personas", persona_id)
    settings.set_one("default_persona_id", persona_id)
    return {"active_id": persona_id}


@app.delete("/api/personas/{persona_id}")
async def delete_persona(persona_id: int):
    """Retire a persona.

    The row is hidden rather than removed, and the files move into
    Persona Card/_removed rather than being deleted. Drag them back out and
    rescan to bring the persona back.
    """
    existing = fetch_one("personas", persona_id)
    persona_store.retire(existing)
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE personas SET deleted_at = ? WHERE id = ?", (db.now(), persona_id)
        )
        conn.commit()
        remaining = conn.execute(
            "SELECT id FROM personas WHERE deleted_at IS NULL ORDER BY id LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    if settings.get("default_persona_id") == persona_id:
        settings.set_one("default_persona_id", remaining["id"] if remaining else None)
    return {"deleted": persona_id}


# ------------------------------------------------------------- chats


CHAT_STATS = """
SELECT c.*,
       COUNT(m.id)                            AS message_count,
       COALESCE(SUM(LENGTH(m.content)), 0)    AS size_bytes,
       MIN(m.created_at)                      AS started_at,
       p.name                                 AS persona_name
FROM chats c
LEFT JOIN messages m ON m.chat_id = c.id AND m.deleted_at IS NULL
LEFT JOIN personas p ON p.id = c.persona_id AND p.deleted_at IS NULL
WHERE c.deleted_at IS NULL {extra}
GROUP BY c.id
ORDER BY c.updated_at DESC
"""


@app.get("/api/chats")
async def list_chats(character_id: int | None = None):
    """Every open chat, with the date it started and how big it has grown."""
    conn = db.connect()
    try:
        if character_id:
            rows = conn.execute(
                CHAT_STATS.format(extra="AND c.character_id = ?"), (character_id,)
            ).fetchall()
        else:
            rows = conn.execute(CHAT_STATS.format(extra="")).fetchall()
    finally:
        conn.close()
    return {"chats": db.rows_to_dicts(rows)}


@app.delete("/api/characters/{character_id}")
async def delete_character(character_id: int):
    """Remove a character, its files, and its conversations.

    The database row is soft-deleted and the card's files are deleted from
    disk. Both halves are needed: without the row the card comes back on the
    next rescan, and without removing the file it comes back as a brand new
    duplicate.
    """
    existing = fetch_one("characters", character_id)
    removed = cards.delete_files(existing.get("file_path") or "")
    cards.delete_avatar(existing.get("avatar_path") or "")

    stamp = db.now()
    conn = db.connect()
    try:
        conn.execute("UPDATE characters SET deleted_at = ? WHERE id = ?",
                     (stamp, character_id))
        # Their conversations go with them, or the library would list chats
        # belonging to a character that is no longer there.
        chat_ids = [r["id"] for r in conn.execute(
            "SELECT id FROM chats WHERE character_id = ? AND deleted_at IS NULL",
            (character_id,))]
        for chat_id in chat_ids:
            conn.execute("UPDATE chats SET deleted_at = ? WHERE id = ?",
                         (stamp, chat_id))
            conn.execute(
                "UPDATE messages SET deleted_at = ? WHERE chat_id = ? "
                "AND deleted_at IS NULL", (stamp, chat_id))
        conn.commit()
    finally:
        conn.close()

    return {"deleted": character_id, "files_deleted": removed,
            "chats_hidden": len(chat_ids)}


@app.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: int):
    """Remove a chat from the list.

    Soft delete: the rows stay in the database and can be brought back by
    clearing deleted_at. Nothing is erased from disk.
    """
    fetch_one("chats", chat_id)
    stamp = db.now()
    conn = db.connect()
    try:
        conn.execute("UPDATE chats SET deleted_at = ? WHERE id = ?", (stamp, chat_id))
        conn.execute(
            "UPDATE messages SET deleted_at = ? WHERE chat_id = ? AND deleted_at IS NULL",
            (stamp, chat_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"deleted": chat_id}


@app.post("/api/chats")
async def create_chat(request: Request):
    body = await request.json()
    character = fetch_one("characters", int(body["character_id"]))
    cfg = settings.get_all()
    persona_id = body.get("persona_id") or cfg.get("default_persona_id")
    persona = fetch_one("personas", persona_id) if persona_id else None

    greetings = json.loads(character["alternate_greetings"] or "[]")
    index = body.get("greeting_index")
    if index is not None and 0 <= int(index) < len(greetings):
        greeting = greetings[int(index)]
    else:
        greeting = character["initial_message"] or ""

    char_name = character["name"]
    user_name = (persona or {}).get("name") or "User"
    greeting = cards.apply_macros(greeting, char_name, user_name, "")
    # Example anchoring: the opening turn is normalised so the very first
    # thing in context already demonstrates house style.
    greeting = house.normalise_if(greeting, cfg["normalize_output"])

    stamp = db.now()
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO chats (character_id, persona_id, title, last_model, "
            "last_num_ctx, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (
                character["id"],
                persona_id,
                character["name"],
                cfg["model"],
                cfg["num_ctx"],
                stamp,
                stamp,
            ),
        )
        chat_id = cursor.lastrowid

        leaf = None
        if greeting.strip():
            message = conn.execute(
                "INSERT INTO messages (chat_id, parent_id, role, content, "
                "content_raw, token_estimate, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    chat_id,
                    None,
                    "assistant",
                    greeting,
                    greeting,
                    prompt.estimate(greeting, cfg["token_factor"]),
                    stamp,
                ),
            )
            leaf = message.lastrowid
            conn.execute(
                "UPDATE chats SET active_leaf_id = ? WHERE id = ?", (leaf, chat_id)
            )
        conn.commit()
    finally:
        conn.close()
    return await read_chat(chat_id)


@app.get("/api/chats/{chat_id}")
async def read_chat(chat_id: int):
    chat = fetch_one("chats", chat_id)
    conn = db.connect()
    try:
        path = prompt.active_path(conn, chat_id, chat["active_leaf_id"])
        sibling_counts, sibling_ids = {}, {}
        for message in path:
            rows = conn.execute(
                "SELECT id FROM messages WHERE chat_id = ? AND deleted_at IS NULL "
                "AND parent_id IS ? ORDER BY sibling_index, id",
                (chat_id, message["parent_id"]),
            ).fetchall()
            sibling_counts[message["id"]] = len(rows)
            sibling_ids[message["id"]] = [r["id"] for r in rows]
    finally:
        conn.close()

    character = fetch_one("characters", chat["character_id"])
    persona = resolve_persona(chat)

    # Work out what is in the character's memory for the path being displayed,
    # rather than reading the flag left behind by the last generation.
    #
    # That flag is written for one particular prompt, and it clears every
    # message that prompt did not use - including the siblings on the versions
    # you were not looking at. Step back to an earlier version and it would
    # render faded, as though it had been forgotten, when in fact it is the
    # version that will be sent next. This is pure arithmetic on the estimator,
    # so it costs nothing and it is right for whichever branch is on screen.
    in_context = set()
    try:
        _, meta = prompt.build(
            chat, character, persona, path, settings.get_all()
        )
        in_context = set(meta["in_context_ids"])
    except Exception:
        # If the estimate cannot be built, show everything rather than
        # greying the whole transcript out.
        in_context = {m["id"] for m in path}

    for message in path:
        message["siblings"] = sibling_counts.get(message["id"], 1)
        message["sibling_ids"] = sibling_ids.get(message["id"], [message["id"]])
        message["in_context"] = 1 if message["id"] in in_context else 0
    return {
        "chat": chat,
        "character": character,
        "persona": persona,
        "messages": path,
    }


@app.patch("/api/chats/{chat_id}")
async def update_chat(chat_id: int, request: Request):
    body = await request.json()
    fields, values = [], []
    for key in ("title", "pinned_note", "active_leaf_id", "persona_id"):
        if key in body:
            fields.append(f"{key} = ?")
            values.append(body[key])
    if fields:
        values.extend([db.now(), chat_id])
        conn = db.connect()
        try:
            conn.execute(
                f"UPDATE chats SET {', '.join(fields)}, updated_at = ? WHERE id = ?",
                values,
            )
            conn.commit()
        finally:
            conn.close()
    return await read_chat(chat_id)


@app.get("/api/chats/{chat_id}/context")
async def chat_context(chat_id: int):
    cfg = settings.get_all()
    chat = fetch_one("chats", chat_id)
    character = fetch_one("characters", chat["character_id"])
    persona = resolve_persona(chat)
    conn = db.connect()
    try:
        history = prompt.active_path(conn, chat_id, chat["active_leaf_id"])
    finally:
        conn.close()
    _, meta = prompt.build(chat, character, persona, history, cfg)
    return meta


# ------------------------------------------------------------- messages


@app.post("/api/chats/{chat_id}/messages")
async def add_message(chat_id: int, request: Request):
    body = await request.json()
    cfg = settings.get_all()
    chat = fetch_one("chats", chat_id)

    raw = (body.get("content") or "").strip()
    if not raw:
        raise HTTPException(400, "Empty message")

    # Input normalisation is on by default because the model mirrors the
    # user's style; letting quotes back in through your own turns is the
    # fastest way to lose the format over a long chat.
    content = house.normalise_if(raw, cfg["normalize_input"])

    stamp = db.now()
    conn = db.connect()
    try:
        siblings = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE chat_id = ? AND parent_id IS ?",
            (chat_id, chat["active_leaf_id"]),
        ).fetchone()["n"]
        cursor = conn.execute(
            "INSERT INTO messages (chat_id, parent_id, role, content, content_raw, "
            "sibling_index, token_estimate, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                chat_id,
                chat["active_leaf_id"],
                "user",
                content,
                raw,
                siblings,
                prompt.estimate(content, cfg["token_factor"]),
                stamp,
            ),
        )
        conn.execute(
            "UPDATE chats SET active_leaf_id = ?, updated_at = ? WHERE id = ?",
            (cursor.lastrowid, stamp, chat_id),
        )
        conn.commit()
    finally:
        conn.close()
    return await read_chat(chat_id)


# Ollama's /api/chat does not reliably continue a trailing assistant message -
# whether it works at all depends on the model's chat template. So a
# continuation is asked for explicitly, as a final instruction, which behaves
# the same way on every model.
CONTINUE_INSTRUCTION = (
    "Continue your previous reply from exactly where it stopped. Carry on the "
    "same sentence if it was unfinished. Do not repeat any of it, do not "
    "summarise it, and do not acknowledge this instruction - write only the "
    "text that comes next."
)


STYLE_DIGEST_PROMPT = (
    "Read the example dialogue below and describe, in no more than 60 words, "
    "how this character speaks: sentence length, vocabulary, rhythm, verbal "
    "habits, how they address others. Describe only the manner of speaking. "
    "Do not summarise the events, do not mention the topics, and do not "
    "write in character.\n\n"
)


async def ensure_style_digest(character: dict, cfg: dict) -> dict:
    """Distil a card's example dialogue into a short note about its voice.

    Examples are the first thing dropped when context fills, which used to
    mean a long conversation lost the character's manner of speaking entirely.
    The digest is a fraction of the size and survives, so voice holds.

    Generated once and cached against the card's file hash, so it is only
    rebuilt if the card itself changes.
    """
    examples = (character.get("example_dialogs") or "").strip()
    if not examples:
        return character
    if character.get("style_digest") and \
            character.get("style_digest_hash") == character.get("file_hash"):
        return character
    if not cfg.get("model"):
        return character

    try:
        reply = await ollama.chat_once(
            cfg["model"],
            [{"role": "user", "content": STYLE_DIGEST_PROMPT + examples[:6000]}],
            {"temperature": 0.2, "num_predict": 160,
             "num_ctx": int(cfg["num_ctx"])},
        )
    except Exception:
        return character

    digest = (reply or "").strip()
    if not digest:
        return character

    conn = db.connect()
    try:
        conn.execute(
            "UPDATE characters SET style_digest = ?, style_digest_hash = ? "
            "WHERE id = ?",
            (digest, character.get("file_hash"), character["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    character = dict(character)
    character["style_digest"] = digest
    character["style_digest_hash"] = character.get("file_hash")
    return character


async def _generate(chat_id: int, parent_id: int | None,
                    continue_from: dict | None = None,
                    reroll: bool = False):
    """Stream a reply, marked as in flight for the whole of its run.

    A reply outlives the tab that asked for it. If the browser goes away
    mid-generation the process waits for the model to finish and commits the
    turn before shutting down, rather than discarding work already done.
    """
    with lifecycle.generating():
        async for chunk in _generate_stream(
            chat_id, parent_id, continue_from, reroll
        ):
            yield chunk


async def _generate_stream(chat_id: int, parent_id: int | None,
                           continue_from: dict | None = None,
                           reroll: bool = False):
    """Stream a reply.

    Three modes share this: a fresh reply, a swipe (a sibling of an existing
    reply), and a continuation, which extends a reply that stopped too early.

    `reroll` widens the sampler for this one request. Asking for another
    version means the last one was not wanted, so drawing the next attempt
    from the same narrow slice of the distribution tends to return the same
    reply with different adjectives.
    """
    cfg = settings.get_all()
    chat = fetch_one("chats", chat_id)
    character = fetch_one("characters", chat["character_id"])
    persona = resolve_persona(chat)

    if not cfg["model"]:
        yield sse("error", {"message": "No model selected. Pick one in settings."})
        return

    target = parent_id if parent_id is not None else chat["active_leaf_id"]
    conn = db.connect()
    try:
        history = prompt.active_path(conn, chat_id, target)
    finally:
        conn.close()

    _, probe = prompt.build(chat, character, persona, history, cfg)
    if probe["dropped_examples"]:
        # Examples no longer fit. Distil them once so the character keeps its
        # voice for the rest of the conversation.
        character = await ensure_style_digest(character, cfg)

    messages, meta = prompt.build(chat, character, persona, history, cfg)

    if continue_from:
        # The reply so far, then the instruction to carry on from it.
        messages.append(
            {"role": "assistant", "content": continue_from["content"]}
        )
        messages.append({"role": "user", "content": CONTINUE_INSTRUCTION})

    yield sse("context", meta)

    pieces: list[str] = []
    reasoning = ""
    stats: dict = {}
    try:
        async for kind, payload in ollama.chat_stream(
            cfg["model"], messages, settings.ollama_options(cfg, reroll=reroll)
        ):
            if kind == "token":
                pieces.append(payload)
                yield sse("token", {"text": payload})
            elif kind == "thinking":
                reasoning = payload
            else:
                stats = payload
    except Exception as exc:
        yield sse("error", {"message": f"Ollama: {exc}"})
        return

    raw = "".join(pieces)
    content = house.normalise_if(raw, cfg["normalize_output"])

    if continue_from and content.strip():
        previous = continue_from["content"].rstrip()
        addition = content.lstrip()
        # Join without a seam: mid-sentence continues on the same line, a
        # finished sentence starts a new paragraph.
        joiner = " " if previous and previous[-1] not in ".!?\"'*)" else "\n\n"
        content = f"{previous}{joiner}{addition}"
        raw = f"{(continue_from.get('content_raw') or previous).rstrip()}{joiner}{raw.lstrip()}"

    # A reasoning model that spends its whole budget thinking returns nothing
    # at all. Say so plainly instead of storing a blank turn.
    if not content.strip():
        if reasoning:
            detail = (
                f"The model returned {stats.get('eval_count', 0)} tokens of "
                "reasoning and no reply. Ollama did not honour think=false for "
                f"{cfg['model']}. Try a non-reasoning model, or raise max tokens."
            )
        else:
            detail = "The model returned an empty reply."
        yield sse("error", {"message": detail})
        yield sse("done", {"message_id": None, "content": "", "empty": True})
        return

    stamp = db.now()
    conn = db.connect()
    try:
        siblings = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE chat_id = ? AND parent_id IS ?",
            (chat_id, target),
        ).fetchone()["n"]
        cursor = conn.execute(
            "INSERT INTO messages (chat_id, parent_id, role, content, content_raw, "
            "sibling_index, token_estimate, speech_words, narration_words, "
            "prompt_eval_count, eval_count, eval_duration_ns, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                chat_id,
                target,
                "assistant",
                content,
                raw,
                siblings,
                prompt.estimate(content, cfg["token_factor"]),
                *house.count_prose(content),
                stats.get("prompt_eval_count", 0),
                stats.get("eval_count", 0),
                stats.get("eval_duration", 0),
                stamp,
            ),
        )
        new_id = cursor.lastrowid
        conn.execute(
            "UPDATE chats SET active_leaf_id = ?, updated_at = ?, last_model = ?, "
            "last_num_ctx = ? WHERE id = ?",
            (new_id, stamp, cfg["model"], cfg["num_ctx"], chat_id),
        )
        prompt.mark_context(conn, chat_id, meta["in_context_ids"] + [new_id])
        conn.commit()
    finally:
        conn.close()

    # Fold the real prompt token count back into the estimator.
    actual = stats.get("prompt_eval_count", 0)
    if actual:
        settings.set_one(
            "token_factor",
            prompt.calibrate(meta["used"], actual, cfg["token_factor"]),
        )

    speed = 0.0
    if stats.get("eval_duration"):
        speed = round(stats.get("eval_count", 0) / (stats["eval_duration"] / 1e9), 1)
    yield sse(
        "done",
        {
            "message_id": new_id,
            "content": content,
            "prompt_eval_count": actual,
            "eval_count": stats.get("eval_count", 0),
            "tokens_per_second": speed,
            "speech_words": house.count_prose(content)[0],
            "narration_words": house.count_prose(content)[1],
        },
    )


def _stream(generator):
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/chats/{chat_id}/generate")
async def generate(chat_id: int):
    return _stream(_generate(chat_id, None))


@app.post("/api/messages/{message_id}/swipe")
async def swipe(message_id: int):
    """Re-roll an assistant message as a new sibling.

    The prompt is byte-identical to the one that produced the original, so the
    KV cache is fully warm and this is the cheapest operation in the app. Only
    the sampler is opened up, which costs nothing at all.
    """
    message = fetch_one("messages", message_id)
    return _stream(
        _generate(message["chat_id"], message["parent_id"], reroll=True)
    )


@app.post("/api/messages/{message_id}/continue")
async def continue_message(message_id: int):
    """Extend a reply that stopped too early.

    The result is stored as a new version of that turn rather than replacing
    it, so the shorter original stays reachable through the version arrows.
    """
    message = fetch_one("messages", message_id)
    if message["role"] != "assistant":
        raise HTTPException(400, "Only a character's reply can be continued.")
    return _stream(
        _generate(message["chat_id"], message["parent_id"], continue_from=message)
    )


@app.get("/api/messages/{message_id}/siblings")
async def siblings(message_id: int):
    message = fetch_one("messages", message_id)
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT * FROM messages WHERE chat_id = ? AND parent_id IS ? AND "
            "deleted_at IS NULL ORDER BY sibling_index, id",
            (message["chat_id"], message["parent_id"]),
        ).fetchall()
    finally:
        conn.close()
    return {"siblings": db.rows_to_dicts(rows)}


@app.patch("/api/messages/{message_id}")
async def edit_message(message_id: int, request: Request):
    """Edit by creating a sibling, so the original branch survives."""
    body = await request.json()
    cfg = settings.get_all()
    message = fetch_one("messages", message_id)
    raw = (body.get("content") or "").strip()
    if not raw:
        raise HTTPException(400, "Empty message")
    content = house.normalise_if(raw, cfg["normalize_output"])

    stamp = db.now()
    conn = db.connect()
    try:
        siblings_count = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE chat_id = ? AND parent_id IS ?",
            (message["chat_id"], message["parent_id"]),
        ).fetchone()["n"]
        cursor = conn.execute(
            "INSERT INTO messages (chat_id, parent_id, role, content, content_raw, "
            "sibling_index, token_estimate, created_at, edited_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                message["chat_id"],
                message["parent_id"],
                message["role"],
                content,
                raw,
                siblings_count,
                prompt.estimate(content, cfg["token_factor"]),
                stamp,
                stamp,
            ),
        )
        conn.execute(
            "UPDATE chats SET active_leaf_id = ?, updated_at = ? WHERE id = ?",
            (cursor.lastrowid, stamp, message["chat_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    result = await read_chat(message["chat_id"])
    # Editing forks the conversation, so the new branch has no reply under it
    # yet. Editing your own last turn should continue the conversation, not
    # leave you staring at a chat that appears to have lost its answer.
    result["needs_generation"] = message["role"] == "user"
    return result


@app.post("/api/messages/{message_id}/renormalize")
async def renormalize(message_id: int):
    """Re-run the formatter from content_raw, which is never overwritten."""
    message = fetch_one("messages", message_id)
    content = house.normalise(message["content_raw"])
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE messages SET content = ? WHERE id = ?", (content, message_id)
        )
        conn.commit()
    finally:
        conn.close()
    return {"id": message_id, "content": content}


# ------------------------------------------------------------- static


class NoCacheStatic(StaticFiles):
    """Serve the frontend with caching off.

    This is a localhost app, so there is nothing to gain from browser caching
    and everything to lose: a stale style.css or chat.js silently undoes an
    update and looks exactly like a bug that was already fixed.
    """

    def is_not_modified(self, *args, **kwargs) -> bool:
        return False

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        return response


app.mount("/", NoCacheStatic(directory=WEB_DIR, html=True), name="web")
