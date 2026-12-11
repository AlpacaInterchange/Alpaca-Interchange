"""Which local LLM server to talk to, found automatically.

Every popular local server speaks one of two protocols:

* Ollama's native API - Ollama itself, and Ollama-compatible servers such as
  xOllama. See ollama.py.
* The OpenAI-compatible API - llama.cpp's llama-server, LM Studio, KoboldCpp,
  text-generation-webui, vLLM, Jan, GPT4All, LocalAI and others. See
  openai_compat.py.

Detection asks every well-known local port at once, plus any address in
config.json or Settings, with short timeouts, so a full scan costs well under
a second whether or not anything is running. Each server that answers is
identified (by its version endpoint, or by endpoints only one server has) and
its models are listed. The result is cached briefly; the status dot and the
model picker read from the same cache.

Which server is used:

* Settings > Server pinned to one address: that server, or nothing if it is
  down - a pinned choice is never silently swapped for another.
* Auto (the default): the server that has the selected model. If none has it,
  the first server found, in the order of KNOWN below, so Ollama-protocol
  servers come first: they are the only ones where context size, keep-alive
  and GPU residency can be controlled and seen from here.

Only this machine is probed. Nothing here reaches beyond 127.0.0.1 unless an
address was typed into config.json or Settings.
"""

import asyncio
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx

from . import config, ollama, openai_compat, settings

# (port, label). The label is used only for servers that cannot be told apart
# from any other OpenAI-compatible server by what they answer; the rest are
# identified positively in _identify().
KNOWN = [
    (11434, None),                       # Ollama
    (22434, None),                       # xOllama
    (8080, None),                        # llama.cpp llama-server, LocalAI
    (1234, None),                        # LM Studio
    (5001, None),                        # KoboldCpp
    (5000, "text-generation-webui"),
    (8000, None),                        # vLLM
    (1337, "Jan"),
    (4891, "GPT4All"),
]

AUTO = "auto"
CACHE_SECONDS = 10.0
PROBE_TIMEOUT = httpx.Timeout(2.5, connect=0.75)


@dataclass
class Server:
    url: str
    kind: str                       # "ollama" or "openai"
    name: str
    version: str = ""
    models: list[str] = field(default_factory=list)
    # Context window the server was started with, when it says. Ollama sets
    # it per request instead, so this stays 0 there.
    context: int = 0

    @property
    def address(self) -> str:
        return urlsplit(self.url).netloc

    def public(self) -> dict:
        return {
            "url": self.url,
            "kind": self.kind,
            "name": self.name,
            "version": self.version,
            "address": self.address,
            "models": len(self.models),
            "context": self.context,
            "label": f"{self.name} ({self.address})",
        }


def normalise(url: str) -> str:
    """One spelling per server, so the same one is never listed twice."""
    url = (url or "").strip().rstrip("/")
    if not url or url.lower() == AUTO:
        return url.lower()
    if "://" not in url:
        url = "http://" + url
    for suffix in ("/v1", "/api"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    parts = urlsplit(url)
    host = parts.hostname or ""
    if host in ("localhost", "::1", "[::1]"):
        host = "127.0.0.1"
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}"


def candidates() -> list[tuple[str, str | None]]:
    """Every address worth asking, the user's own first."""
    cfg = config.load()
    extra = [settings.get("custom_server_url") or "", cfg.get("ollama_url") or ""]
    extra += list(cfg.get("llm_servers") or [])
    out, seen = [], set()
    for url in extra:
        url = normalise(url)
        if url and url not in seen:
            seen.add(url)
            out.append((url, None))
    for port, label in KNOWN:
        url = f"http://127.0.0.1:{port}"
        if url not in seen:
            seen.add(url)
            out.append((url, label))
    return out


async def _get_json(client: httpx.AsyncClient, url: str):
    try:
        response = await client.get(url)
        if response.status_code == 200:
            return response.json()
    except Exception:
        pass
    return None


async def _identify(client: httpx.AsyncClient, server: Server,
                    data: list) -> None:
    """Name an OpenAI-compatible server from what only it answers."""
    url = server.url

    kobold = await _get_json(client, f"{url}/api/extra/version")
    if isinstance(kobold, dict) and kobold.get("result") == "KoboldCpp":
        server.name, server.version = "KoboldCpp", str(kobold.get("version", ""))
        ctx = await _get_json(client, f"{url}/api/extra/true_max_context_length")
        if isinstance(ctx, dict):
            server.context = int(ctx.get("value") or 0)
        return

    props = await _get_json(client, f"{url}/props")
    if isinstance(props, dict) and ("default_generation_settings" in props
                                    or "build_info" in props
                                    or "total_slots" in props):
        server.name = "llama.cpp"
        server.version = str(props.get("build_info", ""))
        settings_ = props.get("default_generation_settings") or {}
        server.context = int(settings_.get("n_ctx") or props.get("n_ctx") or 0)
        return

    lms = await _get_json(client, f"{url}/api/v0/models")
    if isinstance(lms, dict) and isinstance(lms.get("data"), list):
        server.name = "LM Studio"
        loaded = [m for m in lms["data"] if m.get("state") == "loaded"]
        for m in loaded:
            server.context = int(m.get("loaded_context_length")
                                 or m.get("max_context_length") or 0)
            break
        return

    owners = {str(m.get("owned_by", "")).lower() for m in data
              if isinstance(m, dict)}
    if "vllm" in owners:
        server.name = "vLLM"
        for m in data:
            if isinstance(m, dict) and m.get("max_model_len"):
                server.context = int(m["max_model_len"])
                break
    elif "llamacpp" in owners:
        server.name = "llama.cpp"


async def _probe(client: httpx.AsyncClient, url: str,
                 label: str | None) -> Server | None:
    try:
        found = await ollama.version(url, client)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        # Nothing listening. Windows makes a refused connection to localhost
        # wait out the connect timeout, so the port is not asked twice.
        return None
    except Exception:
        found = None
    if found is not None:
        name = "xOllama" if "xollama" in found.lower() else "Ollama"
        server = Server(url, "ollama", name, found)
        try:
            server.models = [m["name"] for m in await ollama.list_models(url)]
        except Exception:
            pass
        return server

    try:
        data = await openai_compat.models_raw(url, client)
    except Exception:
        data = None
    if data is None:
        return None
    server = Server(url, "openai", label or "OpenAI-compatible server")
    await _identify(client, server, data)
    server.models = [
        str(m.get("id")) for m in data
        if isinstance(m, dict) and m.get("id")
        and openai_compat._chat_capable(str(m.get("id")))
    ]
    return server


_cache: list[Server] = []
_cache_at = 0.0
_lock = asyncio.Lock()


def forget() -> None:
    """Drop the cache, so the next question triggers a fresh scan."""
    global _cache_at
    _cache_at = 0.0


async def detect(force: bool = False) -> list[Server]:
    """Every server answering right now, in priority order."""
    global _cache, _cache_at
    async with _lock:
        now = time.monotonic()
        if not force and _cache_at and now - _cache_at < CACHE_SECONDS:
            return _cache
        async with httpx.AsyncClient(timeout=PROBE_TIMEOUT) as client:
            found = await asyncio.gather(
                *(_probe(client, url, label) for url, label in candidates())
            )
        _cache = [server for server in found if server is not None]
        _cache_at = time.monotonic()
        return _cache


def choice() -> str:
    return normalise(settings.get("backend") or "") or AUTO


async def active(force: bool = False) -> Server | None:
    servers = await detect(force)
    pinned = choice()
    if pinned != AUTO:
        return next((s for s in servers if s.url == pinned), None)
    model = settings.get("model") or ""
    if model:
        for server in servers:
            if model in server.models:
                return server
    return servers[0] if servers else None


async def server_for(url: str | None) -> Server | None:
    """A named server, or the active one when no name (or auto) is given."""
    url = normalise(url or "")
    if not url or url == AUTO:
        return await active()
    servers = await detect()
    return next((s for s in servers if s.url == url), None)


def _protocol(server: Server):
    return ollama if server.kind == "ollama" else openai_compat


async def _require() -> Server:
    server = await active()
    if server is None:
        pinned = choice()
        if pinned == AUTO:
            raise RuntimeError(
                "No local LLM server found. Start Ollama, xOllama, llama.cpp, "
                "LM Studio or another local server, then try again."
            )
        raise RuntimeError(f"The server at {pinned} is not answering.")
    return server


# ---------------------------------------------------------------- facade
#
# The same calls the rest of the application has always made, now routed to
# whichever server is active.


async def list_models(url: str | None = None) -> list[dict]:
    server = await server_for(url)
    if server is None:
        return []
    return await _protocol(server).list_models(server.url)


async def _still_up(server: Server) -> bool:
    """One quick request to the server in use: is it still answering?"""
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT) as client:
        return await _get_json(client, f"{server.url}/v1/models") is not None


async def health() -> dict:
    # The last scan (at most CACHE_SECONDS old) and one request to the server
    # it chose. A full scan probes every known port, and on Windows each
    # closed one costs a timeout, so rescanning on every health check made
    # each one take seconds - long enough for the launcher to give up waiting
    # and never open the browser. A rescan happens only when the cache has
    # expired or the server in use has stopped answering.
    server = await active()
    loaded: list[dict] = []
    for attempt in (1, 2):
        if server is None:
            return {"ok": False, "loaded": [], "server": None,
                    "error": "No local LLM server found."
                    if choice() == AUTO else f"{choice()} is not answering."}
        try:
            if server.kind == "ollama":
                # Asking what is loaded doubles as the is-it-up check.
                loaded = await ollama.running(server.url)
            elif not await _still_up(server):
                raise ConnectionError(f"{server.public()['label']} stopped answering.")
            break
        except Exception as exc:
            if attempt == 2:
                return {"ok": False, "loaded": [], "server": server.public(),
                        "error": str(exc)}
            # Gone since the last scan: look again, once.
            server = await active(force=True)
    if server.name == "llama.cpp" and server.models:
        # llama-server serves the model it was started with. How much of it
        # is on the GPU is not something it reports.
        loaded = [{"name": server.models[0], "gpu_percent": None}]
    return {"ok": True, "loaded": loaded, "server": server.public()}


async def context_limit() -> int:
    """The active server's own context window, or 0 if it takes num_ctx."""
    server = await active()
    if server is None or server.kind == "ollama":
        return 0
    return server.context


async def chat_stream(model: str, messages: list[dict], options: dict):
    server = await _require()
    async for item in _protocol(server).chat_stream(
        server.url, model, messages, options
    ):
        yield item


async def chat_once(model: str, messages: list[dict], options: dict) -> str:
    server = await _require()
    return await _protocol(server).chat_once(server.url, model, messages, options)


async def chat_json(model: str, messages: list[dict], schema: dict,
                    options: dict) -> dict:
    server = await _require()
    return await _protocol(server).chat_json(
        server.url, model, messages, schema, options
    )


async def server_name() -> str:
    server = await active()
    return server.name if server else "the model server"
