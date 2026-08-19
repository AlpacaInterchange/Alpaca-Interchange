"""Thin async client for the local Ollama server."""

import json

import httpx

BASE_URL = "http://127.0.0.1:11434"
# Long keep_alive stops the model unloading between messages, which would
# otherwise show up as a multi-second pause before every reply.
KEEP_ALIVE = "30m"


async def list_models() -> list[dict]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{BASE_URL}/api/tags")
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
    ]


async def running() -> list[dict]:
    """What is loaded right now, and whether it sits entirely on the GPU.

    size_vram below size means part of the model spilled to system RAM, which
    is the single most common cause of a fast card generating slowly.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(f"{BASE_URL}/api/ps")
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


async def health() -> dict:
    try:
        loaded = await running()
        return {"ok": True, "loaded": loaded}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "loaded": []}


# Set to False once a server has rejected the "think" field, so older Ollama
# builds are only probed once per process.
_SUPPORTS_THINK = True


async def chat_stream(model: str, messages: list[dict], options: dict):
    """Yield ('token', text), then ('thinking', text) if any, then ('done', stats).

    Reasoning models route their chain of thought into a separate `thinking`
    field, not into `content`. Left switched on, a model like Qwen3.5 will
    spend the entire num_predict budget reasoning and return an empty reply.
    Roleplay never wants that, so thinking is disabled at the request.
    """
    global _SUPPORTS_THINK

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
        use_think = _SUPPORTS_THINK and attempt
        thinking: list[str] = []
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{BASE_URL}/api/chat", json=build(use_think)
            ) as response:
                if response.status_code == 400 and use_think:
                    # This build predates the think parameter. Fall back once.
                    await response.aread()
                    _SUPPORTS_THINK = False
                    continue
                if response.status_code >= 400:
                    # Ollama puts the real reason in the body - a chat template
                    # that could not render, a model that will not load. The
                    # status line on its own says only that something failed,
                    # which is not worth the trouble of reading.
                    body = (await response.aread()).decode("utf-8", "replace")
                    try:
                        body = json.loads(body).get("error", body)
                    except Exception:
                        pass
                    raise RuntimeError(
                        f"{response.status_code} from /api/chat - {body.strip()[:500]}"
                    )
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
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


async def chat_once(model: str, messages: list[dict], options: dict) -> str:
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
        response = await client.post(f"{BASE_URL}/api/chat", json=payload)
        if response.status_code == 400:
            payload.pop("think", None)
            response = await client.post(f"{BASE_URL}/api/chat", json=payload)
        response.raise_for_status()
        return (response.json().get("message") or {}).get("content", "")


async def chat_json(model: str, messages: list[dict], schema: dict,
                    options: dict) -> dict:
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
    }
    timeout = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(f"{BASE_URL}/api/chat", json=payload)
        response.raise_for_status()
        content = (response.json().get("message") or {}).get("content", "{}")
    return json.loads(content)
