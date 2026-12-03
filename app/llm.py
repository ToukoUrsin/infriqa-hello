"""Thin OpenAI-compatible client (the hk relay today; any OpenAI-compatible gateway by changing LLM_BASE_URL)."""
import json, time, httpx
from . import config

class LLMError(Exception):
    pass

def chat(messages, tools=None, max_tokens=1200, json_mode=False):
    if config.LLM_DISABLED or not config.LLM_API_KEY:
        raise LLMError("llm disabled")
    body = {"model": config.LLM_MODEL, "messages": messages, "max_tokens": max_tokens}
    if tools: body["tools"] = tools
    if json_mode: body["response_format"] = {"type": "json_object"}
    t = time.time()
    for attempt in range(2):
        try:
            r = httpx.post(config.LLM_BASE_URL + "/chat/completions", json=body, timeout=config.LLM_TIMEOUT,
                           headers={"Authorization": "Bearer " + config.LLM_API_KEY})
        except httpx.HTTPError as e:
            raise LLMError(f"transport: {type(e).__name__}") from e
        if r.status_code == 429 and attempt == 0:
            # gateway rate limit: one short wait, then the deterministic fallback takes over
            time.sleep(min(4.0, float(r.headers.get("retry-after") or 2)))
            continue
        break
    if r.status_code != 200:
        raise LLMError(f"http {r.status_code}")
    d = r.json(); u = d.get("usage") or {}
    det = u.get("prompt_tokens_details") or {}
    cached = det.get("cached_tokens") or 0; write = det.get("cache_write_tokens") or 0
    fresh = max(0, (u.get("prompt_tokens") or 0) - cached - write)
    cost = fresh * config.PRICE_IN + cached * config.PRICE_CACHED + write * config.PRICE_WRITE + (u.get("completion_tokens") or 0) * config.PRICE_OUT
    return d["choices"][0]["message"], {"ms": int((time.time() - t) * 1000), "tok_in": u.get("prompt_tokens") or 0,
                                        "tok_out": u.get("completion_tokens") or 0, "cost": cost, "model": d.get("model")}
