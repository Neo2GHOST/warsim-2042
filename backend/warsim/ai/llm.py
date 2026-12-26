"""Calls to language models with JSON output: Anthropic (official SDK) and OpenAI-compatible servers
(Strata, llama.cpp, vLLM, Ollama, LM Studio). Every call is logged with tokens, cost and latency."""
from __future__ import annotations

import json
import re
import threading
import time
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from typing import Callable

import httpx
import jsonschema

from . import gpu
from .config import api_key_for, route

CYRILLIC = re.compile(r"[\u0400-\u04FF]")
_semaphores: dict[str, threading.Semaphore] = {}
_models: dict[str, str] = {}
_lock = threading.Lock()


@dataclass
class LLMResult:
    ok: bool
    role: str
    provider: str
    model: str
    data: dict | None = None
    text: str = ""
    error: str = ""
    stop_reason: str = ""
    usage: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    latency_s: float = 0.0
    attempts: int = 1
    system: str = ""
    prompt: str = ""
    history: list = field(default_factory=list)   # every attempt: prompt, raw answer, problems

    def log_record(self) -> dict:
        return asdict(self)


class LLMError(RuntimeError):
    pass


def _sem(name: str, n: int) -> threading.Semaphore:
    with _lock:
        if name not in _semaphores:
            _semaphores[name] = threading.Semaphore(max(1, n))
        return _semaphores[name]


def _cost(cfg: dict, model: str, usage: dict, ttl_1h: bool) -> float:
    price = (cfg.get("prices") or {}).get(model)
    if not price:
        return 0.0
    pin, pout, pread = price
    write_mult = 2.0 if ttl_1h else 1.25
    return round((usage.get("input", 0) * pin + usage.get("output", 0) * pout + usage.get("cache_read", 0) * pread
                  + usage.get("cache_write", 0) * pin * write_mult) / 1e6, 6)


_DEFAULTS = {"string": "", "boolean": False, "array": [], "number": 0, "integer": 0}


def _fill_defaults(data, schema: dict):
    """Fill missing required fields that have a neutral default (empty text, false, empty list, 0).
    Local models sometimes drop a trailing field; the content that matters is still validated."""
    if isinstance(data, dict) and schema.get("type") == "object":
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in data and props.get(k, {}).get("type") in _DEFAULTS:
                data[k] = type(_DEFAULTS[props[k]["type"]])()
        for k, v in data.items():
            if k in props:
                _fill_defaults(v, props[k])
    elif isinstance(data, list) and schema.get("type") == "array":
        for v in data:
            _fill_defaults(v, schema.get("items", {}))
    return data


def _parse_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):]
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b < 0:
        raise ValueError("no JSON object in the answer")
    return json.loads(t[a:b + 1])


# ------------------------------------------------------------------ providers

def _call_anthropic(pname: str, p: dict, r: dict, system_blocks: list[str], user: str, schema: dict,
                    max_tokens: int) -> tuple[str, dict, str, str]:
    import anthropic
    client = anthropic.Anthropic(max_retries=2, timeout=600)
    model = r.get("model") or p.get("model") or "claude-opus-5-5"
    system = [{"type": "text", "text": s, "cache_control": {"type": "ephemeral", "ttl": "1h"}} for s in system_blocks if s]
    kwargs = dict(model=model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}],
                  output_config={"effort": r.get("effort", "medium"), "format": {"type": "json_schema", "schema": schema}})
    try:
        resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except anthropic.AuthenticationError as e:
        raise LLMError("Anthropic: no valid credentials (sign in with `ant auth login` or set ANTHROPIC_API_KEY)") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Anthropic API {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError(f"Anthropic: connection failed: {e}") from e
    except TypeError as e:  # no credentials at all: the SDK cannot build auth headers
        if "authentication" in str(e).lower():
            raise LLMError("Anthropic: no credentials on this machine (sign in with `ant auth login` "
                           "or set ANTHROPIC_API_KEY); the rule-based God is used instead") from e
        raise LLMError(f"Anthropic: {e}") from e
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    u = resp.usage
    usage = {"input": u.input_tokens or 0, "output": u.output_tokens or 0,
             "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
             "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0}
    return text, usage, resp.stop_reason or "", resp.model or model


def _model_id(pname: str, p: dict, key: str | None) -> str:
    if p.get("model") and p["model"] != "auto":
        return p["model"]
    seen = f"{pname} {p['base_url']}"
    if seen in _models:
        return _models[seen]
    h = {"Authorization": f"Bearer {key}"} if key else {}
    res = httpx.get(p["base_url"].rstrip("/") + "/models", headers=h, timeout=20)
    res.raise_for_status()
    ids = [m["id"] for m in res.json().get("data", [])]
    if not ids:
        raise LLMError(f"{pname}: the server has no model loaded")
    _models[seen] = ids[0]
    return ids[0]


_load_lock = threading.Lock()
_loaded_at: dict[str, float] = {}


def ensure_loaded(pname: str, p: dict, key: str | None = None, max_age_s: float = 60) -> None:
    """LM Studio: load the configured model with the configured context if it is not in memory. Loading on demand
    by the server would use its default context, which may not fit on the GPU. Raises LLMError."""
    if p.get("engine") != "lmstudio" or p.get("model", "auto") == "auto":
        return
    seen = f"{pname} {p['base_url']} {p['model']}"
    with _load_lock:
        if time.time() - _loaded_at.get(seen, 0) < max_age_s:
            return
        root = p["base_url"].rstrip("/").removesuffix("/v1") + "/api/v1/models"
        h = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            res = httpx.get(root, headers=h, timeout=10)
            res.raise_for_status()
            m = next((x for x in res.json().get("models", []) if x.get("key") == p["model"]), None)
            if m is None:
                raise LLMError(f"{pname}: LM Studio has no model {p['model']!r}")
            if not m.get("loaded_instances"):
                body = {"model": p["model"], "context_length": p.get("context_length", 60160), "parallel": p.get("max_concurrency", 4),
                        **(p.get("load") or {})}
                res = httpx.post(root + "/load", json=body, headers=h, timeout=300)
                if res.status_code >= 400:
                    raise LLMError(f"{pname}: LM Studio could not load {p['model']} (not enough free GPU memory?): {res.text[:300]}")
        except httpx.HTTPError as e:
            raise LLMError(f"{pname}: cannot reach LM Studio at {p['base_url']}: {type(e).__name__}") from e
        _loaded_at[seen] = time.time()


LOAD_KEYS = ("context_length", "eval_batch_size", "parallel", "flash_attention", "num_experts", "offload_kv_cache_to_gpu")


def lmstudio_unload(cfg: dict, done: list[dict]) -> None:
    """Take the game's models in LM Studio out of the GPU memory. What is needed to load them again the same way
    (also when the user loaded them with other settings) is added to `done`, one by one. Raises LLMError."""
    seen = set()
    for name, p in cfg["providers"].items():
        if p.get("engine") != "lmstudio" or (p["base_url"], p.get("model")) in seen:
            continue
        seen.add((p["base_url"], p.get("model")))
        root = p["base_url"].rstrip("/").removesuffix("/v1") + "/api/v1/models"
        key = api_key_for(name, p)
        h = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            res = httpx.get(root, headers=h, timeout=10)
            res.raise_for_status()
            for m in res.json().get("models", []):
                if m.get("key") != p.get("model"):
                    continue
                for i in m.get("loaded_instances") or []:
                    body = {"model": m["key"], **{k: v for k, v in (i.get("config") or {}).items() if k in LOAD_KEYS and v is not None}}
                    done.append({"root": root, "headers": h, "body": body})
                    httpx.post(root + "/unload", json={"instance_id": i["id"]}, headers=h, timeout=60).raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"{name}: LM Studio did not unload the model: {type(e).__name__}") from e
        finally:
            with _load_lock:
                _loaded_at.clear()


def lmstudio_load(x: dict) -> None:
    """Load a model unloaded by lmstudio_unload again. Raises LLMError."""
    try:
        res = httpx.get(x["root"], headers=x["headers"], timeout=10)
        res.raise_for_status()
        if any(m.get("loaded_instances") for m in res.json().get("models", []) if m.get("key") == x["body"]["model"]):
            return   # it was not unloaded after all
        res = httpx.post(x["root"] + "/load", json=x["body"], headers=x["headers"], timeout=300)
    except httpx.HTTPError as e:
        raise LLMError(f"cannot reach LM Studio to load {x['body']['model']} again: {type(e).__name__}") from e
    if res.status_code >= 400:
        raise LLMError(f"LM Studio could not load {x['body']['model']} again: {res.text[:300]}")


def check_providers(cfg: dict, roles: list[str]) -> list[str]:
    """Problems with the local servers used by these roles; also loads the model on LM Studio."""
    problems = []
    names = {route(cfg, r)[0] for r in roles}
    names |= {r["provider"] for k, r in (cfg.get("routing") or {}).items() if k.count(".") == 2}   # per-side routes
    for name in sorted(names):
        p = cfg["providers"][name]
        if p["type"] == "anthropic":
            continue
        key = api_key_for(name, p)
        try:
            with gpu.text():
                ensure_loaded(name, p, key, max_age_s=0)
            httpx.get(p["base_url"].rstrip("/") + "/models", timeout=10,
                      headers={"Authorization": f"Bearer {key}"} if key else {}).raise_for_status()
        except LLMError as e:
            problems.append(str(e))
        except httpx.HTTPError as e:
            problems.append(f"{name}: no answer from {p['base_url']} ({type(e).__name__})")
    return problems


_EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")
_reasoning: dict[tuple[str, str], list[str]] = {}


def _least_effort(p: dict, model: str, key: str | None) -> str:
    """"none", or the lowest effort of a model in LM Studio that cannot stop thinking. Asked for "none", such a model
    would think at its default (highest) effort and use up the tokens before it answers."""
    if p.get("engine") != "lmstudio":
        return "none"
    seen = (p["base_url"], model)
    if seen not in _reasoning:
        try:
            res = httpx.get(p["base_url"].rstrip("/").removesuffix("/v1") + "/api/v1/models", timeout=10,
                            headers={"Authorization": f"Bearer {key}"} if key else {})
            res.raise_for_status()
            m = next((x for x in res.json().get("models", []) if model == x.get("key") or model in (x.get("variants") or [])), {})
            _reasoning[seen] = ((m.get("capabilities") or {}).get("reasoning") or {}).get("allowed_options") or []
        except (httpx.HTTPError, ValueError):
            return "none"   # not remembered: the next call asks again
    allowed = _reasoning[seen]
    if "off" in allowed or "none" in allowed:
        return "none"
    return next((e for e in _EFFORTS if e in allowed), "none")


def _call_openai_compatible(pname: str, p: dict, r: dict, system_blocks: list[str], user: str, schema: dict,
                            max_tokens: int) -> tuple[str, dict, str, str]:
    key = api_key_for(pname, p)
    ensure_loaded(pname, p, key)
    try:
        model = r.get("model") or _model_id(pname, p, key)
    except httpx.HTTPError as e:
        raise LLMError(f"{pname}: cannot reach {p.get('base_url')}: {e}") from e
    body: dict = {"model": model, "max_tokens": max_tokens,
                  "messages": [{"role": "system", "content": "\n\n".join(s for s in system_blocks if s)},
                               {"role": "user", "content": user}]}
    mode = p.get("json_mode", "json_schema")
    if mode == "json_schema":
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}}
    elif mode == "json_object":
        body["response_format"] = {"type": "json_object"}
    eff = r.get("reasoning_effort", p.get("reasoning_effort"))
    if eff:
        body["reasoning_effort"] = _least_effort(p, model, key) if eff == "none" else eff
    if "temperature" in r:
        body["temperature"] = r["temperature"]
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        res = httpx.post(p["base_url"].rstrip("/") + "/chat/completions", json=body, headers=headers,
                         timeout=p.get("timeout_s", 600))
    except httpx.HTTPError as e:
        raise LLMError(f"{pname}: request failed: {e}") from e
    if res.status_code == 502 and "structured_output_failed" in res.text:
        raise ValueError("server-side JSON validation failed (structured_output_failed)")
    if res.status_code >= 400:
        raise LLMError(f"{pname}: HTTP {res.status_code}: {res.text[:300]}")
    j = res.json()
    ch = j["choices"][0]
    text = ch["message"].get("content") or ""
    u = j.get("usage") or {}
    usage = {"input": u.get("prompt_tokens", 0), "output": u.get("completion_tokens", 0), "cache_read": 0, "cache_write": 0}
    return text, usage, ch.get("finish_reason", ""), model


# ------------------------------------------------------------------ public entry point

def call_json(cfg: dict, role: str, system_blocks: list[str], user: str, schema: dict, *, faction: str | None = None,
              validate: Callable[[dict], list[str]] | None = None, log: Callable[[LLMResult], None] | None = None,
              max_tokens: int | None = None) -> LLMResult:
    """One JSON answer from the model routed for `role`. Schema errors, custom validation errors and
    non-English text trigger one repair attempt with the error list. Never raises; check result.ok."""
    pname, p, r = route(cfg, role, faction)
    mt = max_tokens or r.get("max_tokens", 8000)
    res = LLMResult(ok=False, role=role if not faction else f"{role}:{faction}", provider=pname,
                    model=r.get("model") or p.get("model", ""), system="\n\n".join(system_blocks), prompt=user)
    call = _call_anthropic if p["type"] == "anthropic" else _call_openai_compatible
    prompt = user
    t0 = time.time()
    total = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    with _sem(pname, p.get("max_concurrency", 4)):
        for attempt in range(1, 3):
            res.attempts = attempt
            try:
                with gpu.text() if p["type"] != "anthropic" else nullcontext():   # not while pictures are drawn
                    text, usage, stop, model = call(pname, p, r, system_blocks, prompt, schema, mt)
            except ValueError as e:  # server-side structured output failure: retry once
                res.error = str(e)
                continue
            except LLMError as e:
                res.error = str(e)
                break
            except Exception as e:  # noqa: BLE001 - surface anything unexpected in the log
                res.error = f"{type(e).__name__}: {e}"
                break
            for k in total:
                total[k] += usage.get(k, 0)
            res.text, res.stop_reason, res.model, res.prompt = text, stop, model, prompt
            res.history.append({"attempt": attempt, "prompt": prompt, "text": text})
            if stop == "refusal":
                res.error = "the model declined the request (refusal)"
                break
            try:
                data = _fill_defaults(_parse_json(text), schema)
                jsonschema.validate(data, schema)
                problems = validate(data) if validate else []
                if CYRILLIC.search(json.dumps(data, ensure_ascii=False)):
                    problems.append("some text is not in English (Cyrillic found); write everything in English, "
                                    "place names in Latin transliteration")
            except (ValueError, jsonschema.ValidationError) as e:
                problems = [f"invalid JSON for the schema: {str(e)[:400]}"]
                data = None
            if not problems:
                res.ok, res.data, res.error = True, data, ""
                break
            res.error = "; ".join(problems)[:1000]
            res.data = data
            res.history[-1]["problems"] = problems
            prompt = (user + "\n\nYOUR PREVIOUS ANSWER HAD THESE PROBLEMS, FIX THEM AND ANSWER AGAIN WITH THE FULL JSON:\n- "
                      + "\n- ".join(problems[:15]))
    res.latency_s = round(time.time() - t0, 2)
    res.usage = total
    res.cost_usd = _cost(cfg, res.model, total, ttl_1h=True) if p["type"] == "anthropic" else 0.0
    if log:
        log(res)
    return res


def test_provider(cfg: dict, pname: str) -> dict:
    """Small JSON round trip for the Settings page."""
    test_cfg = {**cfg, "routing": {"test": {"provider": pname, "max_tokens": 600, "effort": "low", "reasoning_effort": "low"}}}
    if cfg["providers"][pname]["type"] == "anthropic":
        test_cfg["routing"]["test"]["model"] = "claude-opus-5-5"
    schema = {"type": "object", "additionalProperties": False, "required": ["status", "capital"],
              "properties": {"status": {"type": "string"}, "capital": {"type": "string"}}}
    r = call_json(test_cfg, "test", ["Answer with JSON only. This is a connectivity test for a fictional wargame."],
                  'Return {"status": "ok", "capital": "<the capital of the real country Ukraine>"}.', schema)
    return {"ok": r.ok, "model": r.model, "latency_s": r.latency_s, "error": r.error, "answer": r.data, "usage": r.usage}
