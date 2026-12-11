"""Async client for OpenAI-compatible local servers.

llama.cpp's llama-server, LM Studio, KoboldCpp, text-generation-webui, vLLM,
Jan, GPT4All, LocalAI and most other local servers answer
/v1/chat/completions in the shape OpenAI defined. That shape has no room for
several things this application relies on, so this module maps them as well
as each server allows:

* Sampler settings. temperature, top_p and max_tokens are standard. top_k and
  the repetition penalty are not, but every local server above accepts them
  as extra fields (under one of two names for the penalty, so both are sent).
  A strict server that rejects extras gets a plain request instead, once, and
  is remembered for the rest of the run.
* Context size. num_ctx cannot be set per request here: the server fixed it
  when it loaded the model. llm.py reads the server's real window where the
  server reports it and the prompt builder works within that.
* Thinking. Reasoning is switched off through chat_template_kwargs, which
  llama.cpp and vLLM pass to Qwen-style templates. Reasoning that arrives
  anyway, in reasoning_content, is kept apart from the reply.
* Statistics. Token counts come from the usage block (and from llama.cpp's
  timings when present), so token-estimate calibration keeps working.

No API key is sent. These servers run on this machine and do not need one.
"""

import json
import time

import httpx

# Servers that rejected the extra sampler fields.
_PLAIN: set[str] = set()


def _chat_capable(name: str) -> bool:
    lowered = name.lower()
    return "embed" not in lowered and "rerank" not in lowered


async def models_raw(base_url: str, client: httpx.AsyncClient) -> list | None:
    """The /v1/models list, or None if this is not an OpenAI-style API."""
    response = await client.get(f"{base_url}/v1/models")
    if response.status_code != 200:
        return None
    try:
        data = response.json().get("data")
    except Exception:
        return None
    return data if isinstance(data, list) else None


async def list_models(base_url: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        data = await models_raw(base_url, client) or []
    names = [str(m.get("id", "")) for m in data if isinstance(m, dict)]
    return [
        {"name": name, "size": 0, "parameter_size": "", "quantization": ""}
        for name in names
        if name and _chat_capable(name)
    ]


def _payload(base_url: str, model: str, messages: list[dict], options: dict,
             stream: bool, extras: bool) -> dict:
    payload: dict = {"model": model, "messages": messages, "stream": stream}
    if "num_predict" in options:
        payload["max_tokens"] = int(options["num_predict"])
    for key in ("temperature", "top_p"):
        if key in options:
            payload[key] = options[key]
    if extras:
        if "top_k" in options:
            payload["top_k"] = int(options["top_k"])
        if "repeat_penalty" in options:
            # llama.cpp and LM Studio read the first name; vLLM, KoboldCpp
            # and text-generation-webui the second. Both mean the same
            # multiplicative penalty.
            payload["repeat_penalty"] = options["repeat_penalty"]
            payload["repetition_penalty"] = options["repeat_penalty"]
        if "repeat_last_n" in options:
            payload["repeat_last_n"] = int(options["repeat_last_n"])
        # Reuse the cached prompt prefix between turns (llama.cpp).
        payload["cache_prompt"] = True
        # Switch reasoning off for templates that support the switch.
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        if stream:
            payload["stream_options"] = {"include_usage": True}
    return payload


def _error_text(status: int, body: str, path: str) -> str:
    try:
        parsed = json.loads(body)
        error = parsed.get("error", parsed.get("detail", body))
        if isinstance(error, dict):
            error = error.get("message", error)
        body = error
    except Exception:
        pass
    return f"{status} from {path} - {str(body).strip()[:500]}"


def _rejected_extras(status: int) -> bool:
    return status in (400, 422)


async def chat_stream(base_url: str, model: str, messages: list[dict],
                      options: dict):
    """Yield ('token', text), then ('thinking', text) if any, then ('done', stats)."""
    timeout = httpx.Timeout(connect=10.0, read=600.0, write=30.0, pool=10.0)
    path = "/v1/chat/completions"

    for attempt in (True, False):
        # The second pass only happens after a rejection marked the server
        # plain, and goes without the extras.
        extras = attempt and base_url not in _PLAIN
        thinking: list[str] = []
        usage: dict = {}
        timings: dict = {}
        produced = 0
        first_at = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", f"{base_url}{path}",
                json=_payload(base_url, model, messages, options, True, extras),
            ) as response:
                if _rejected_extras(response.status_code) and extras:
                    await response.aread()
                    _PLAIN.add(base_url)
                    continue
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise RuntimeError(
                        _error_text(response.status_code, body, path)
                    )
                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        error = chunk["error"]
                        if isinstance(error, dict):
                            error = error.get("message", error)
                        raise RuntimeError(str(error)[:500])
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        piece = delta.get("content") or ""
                        if piece:
                            if first_at is None:
                                first_at = time.monotonic()
                            produced += 1
                            yield "token", piece
                        reasoning = (delta.get("reasoning_content")
                                     or delta.get("reasoning") or "")
                        if reasoning:
                            thinking.append(reasoning)
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    if chunk.get("timings"):
                        timings = chunk["timings"]
        if thinking:
            yield "thinking", "".join(thinking)
        if timings.get("predicted_ms"):
            duration = int(float(timings["predicted_ms"]) * 1_000_000)
        elif first_at is not None:
            duration = int((time.monotonic() - first_at) * 1_000_000_000)
        else:
            duration = 0
        yield "done", {
            # The full prompt, cached or not, which is what calibration needs.
            "prompt_eval_count": int(usage.get("prompt_tokens") or 0)
            or int(timings.get("prompt_n") or 0) + int(timings.get("cache_n") or 0),
            "eval_count": int(usage.get("completion_tokens") or 0)
            or int(timings.get("predicted_n") or 0) or produced,
            "eval_duration": duration,
            "load_duration": 0,
        }
        return


async def _post(base_url: str, payload_for, read: float) -> dict:
    """POST a non-streaming request, retrying once without extras."""
    timeout = httpx.Timeout(connect=10.0, read=read, write=30.0, pool=10.0)
    path = "/v1/chat/completions"
    async with httpx.AsyncClient(timeout=timeout) as client:
        extras = base_url not in _PLAIN
        response = await client.post(f"{base_url}{path}", json=payload_for(extras))
        if _rejected_extras(response.status_code) and extras:
            _PLAIN.add(base_url)
            response = await client.post(f"{base_url}{path}",
                                         json=payload_for(False))
        if response.status_code >= 400:
            raise RuntimeError(_error_text(response.status_code, response.text, path))
        return response.json()


def _content(reply: dict) -> str:
    choices = reply.get("choices") or [{}]
    return ((choices[0].get("message") or {}).get("content")) or ""


async def chat_once(base_url: str, model: str, messages: list[dict],
                    options: dict) -> str:
    """A single non-streaming completion. Used for the style digest."""
    reply = await _post(
        base_url,
        lambda extras: _payload(base_url, model, messages, options, False, extras),
        180.0,
    )
    return _content(reply)


def _parse_json(text: str) -> dict:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


async def chat_json(base_url: str, model: str, messages: list[dict],
                    schema: dict, options: dict) -> dict:
    """Schema-constrained generation where the server supports it.

    llama.cpp, LM Studio and vLLM all honour a json_schema response format.
    A server that does not gets json_object, and failing that a plain request
    whose reply is parsed for its first JSON object.
    """
    formats = [
        {"type": "json_schema",
         "json_schema": {"name": "state", "schema": schema, "strict": True}},
        {"type": "json_object"},
        None,
    ]
    last_error: Exception | None = None
    for fmt in formats:
        def payload_for(extras: bool, fmt=fmt) -> dict:
            payload = _payload(base_url, model, messages, options, False, extras)
            if fmt is not None:
                payload["response_format"] = fmt
            return payload
        try:
            reply = await _post(base_url, payload_for, 300.0)
            return _parse_json(_content(reply))
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"Could not get JSON from the server: {last_error}")
