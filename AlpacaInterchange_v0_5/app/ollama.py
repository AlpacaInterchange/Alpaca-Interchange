"""Async client for Ollama's native API.

Spoken by Ollama itself and by Ollama-compatible servers such as xOllama.
Every function takes the server's base URL, because more than one of these
can be running at once on different ports. Which one to use is decided in
llm.py; this module only knows the protocol.
"""

import json

import httpx

# Long keep_alive stops the model unloading between messages, which would
# otherwise show up as a multi-second pause before every reply.
KEEP_ALIVE = "30m"


def _chat_capable(model: dict) -> bool:
    """Leave embedding-only models out of the model picker.

    Recent builds list capabilities; an embedding model has no "completion"
    and cannot hold a conversation. Older builds list nothing, so fall back to
    the name.
    """
    caps = model.get("capabilities")
    if isinstance(caps, list) and caps:
        return "completion" in caps
    return "embed" not in (model.get("name") or "").lower()


async def version(base_url: str, client: httpx.AsyncClient) -> str | None:
    """The server's version string, or None if this is not an Ollama API."""
    response = await client.get(f"{base_url}/api/version")
    if response.status_code != 200:
        return None
    try:
        value = response.json().get("version")
    except Exception:
        return None
    return value if isinstance(value, str) else None


async def list_models(base_url: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{base_url}/api/tags")
        response.raise_for_status()
        models = response.json().get("models", [])
    return [
        {
            "name": m.get("name", ""),
            "size": m.get("size", 0),
            "parameter_size": (m.get("details") or {}).get("parameter_size", ""),
            "quantization": (m.get("details") or {}).get("quantization_level", ""),
        }
        for m in models
        if _chat_capable(m)
    ]


async def running(base_url: str) -> list[dict]:
    """What is loaded right now, and whether it sits entirely on the GPU.

    size_vram below size means part of the model spilled to system RAM, which
    is the single most common cause of a fast card generating slowly.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{base_url}/api/ps")
        response.raise_for_status()
        loaded = response.json().get("models", [])
    result = []
    for m in loaded:
        size = m.get("size", 0) or 0
        vram = m.get("size_vram", 0) or 0
        result.append(
            {
                "name": m.get("name", ""),
                "size": size,
                "size_vram": vram,
                "gpu_percent": round(vram / size * 100) if size else 0,
            }
        )
    return result


# Servers that have rejected the "think" field, so older builds are only
# probed once per process.
_NO_THINK: set[str] = set()


def _error_text(status: int, body: str, path: str) -> str:
    """Ollama puts the real reason in the body - a chat template that could
    not render, a model that will not load. The status line on its own says
    only that something failed."""
    try:
        body = json.loads(body).get("error", body)
    except Exception:
        pass
    return f"{status} from {path} - {str(body).strip()[:500]}"


async def chat_stream(base_url: str, model: str, messages: list[dict],
                      options: dict):
    """Yield ('token', text), then ('thinking', text) if any, then ('done', stats).

    Reasoning models route their chain of thought into a separate `thinking`
    field, not into `content`. Left switched on, a model like Qwen3.5 will
    spend the entire num_predict budget reasoning and return an empty reply.
    Roleplay never wants that, so thinking is disabled at the request.
    """

    def build(with_think: bool) -> dict:
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": options,
            "keep_alive": KEEP_ALIVE,
        }
        if with_think:
            payload["think"] = False
        return payload

    timeout = httpx.Timeout(connect=10.0, read=600.0, write=30.0, pool=10.0)

    for attempt in (True, False):
        use_think = base_url not in _NO_THINK and attempt
        thinking: list[str] = []
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{base_url}/api/chat", json=build(use_think)
            ) as response:
                if response.status_code == 400 and use_think:
                    # This build predates the think parameter. Fall back once.
                    await response.aread()
                    _NO_THINK.add(base_url)
                    continue
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise RuntimeError(
                        _error_text(response.status_code, body, "/api/chat")
                    )
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        raise RuntimeError(str(chunk["error"])[:500])
                    message = chunk.get("message") or {}
                    piece = message.get("content", "")
                    if piece:
                        yield "token", piece
                    reasoning = message.get("thinking") or ""
                    if reasoning:
                        thinking.append(reasoning)
                    if chunk.get("done"):
                        if thinking:
                            yield "thinking", "".join(thinking)
                        yield "done", {
                            "prompt_eval_count": chunk.get("prompt_eval_count", 0),
                            "eval_count": chunk.get("eval_count", 0),
                            "eval_duration": chunk.get("eval_duration", 0),
                            "load_duration": chunk.get("load_duration", 0),
                        }
        return


async def chat_once(base_url: str, model: str, messages: list[dict],
                    options: dict) -> str:
    """A single non-streaming completion. Used for the style digest."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": options,
        "keep_alive": KEEP_ALIVE,
        "think": False,
    }
    timeout = httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{base_url}/api/chat", json=payload)
        if response.status_code == 400:
            payload.pop("think", None)
            response = await client.post(f"{base_url}/api/chat", json=payload)
        if response.status_code >= 400:
            raise RuntimeError(
                _error_text(response.status_code, response.text, "/api/chat")
            )
        return (response.json().get("message") or {}).get("content", "")


async def chat_json(base_url: str, model: str, messages: list[dict],
                    schema: dict, options: dict) -> dict:
    """Schema-constrained generation, used by the P2 state tracker.

    Ollama constrains decoding to the supplied JSON schema, so a fold cannot
    come back malformed. Temperature belongs at 0 for this.
    """
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": schema,
        "options": options,
        "keep_alive": KEEP_ALIVE,
        # A reasoning model would otherwise spend the budget thinking and
        # return an empty string where the JSON should be.
        "think": False,
    }
    timeout = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{base_url}/api/chat", json=payload)
        if response.status_code == 400:
            payload.pop("think", None)
            response = await client.post(f"{base_url}/api/chat", json=payload)
        if response.status_code >= 400:
            raise RuntimeError(
                _error_text(response.status_code, response.text, "/api/chat")
            )
        content = (response.json().get("message") or {}).get("content", "{}")
    return json.loads(content)
