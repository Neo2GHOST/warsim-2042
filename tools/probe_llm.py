"""Probe a local OpenAI-compatible LLM server (Strata, llama.cpp, vLLM, Ollama, LM Studio)
for the abilities WARSIM 2042 needs from faction agents.

Tests:
  1. models     - GET /v1/models answers
  2. json       - response_format json_schema: is the reply valid JSON matching the order schema?
  3. anchors    - orders using named anchor points from a gazetteer (the planned simple mode)
  4. coords     - raw lat/lon reasoning (nearest place, point N km east) checked against haversine

Standard library only. Example:
  python tools/probe_llm.py --base-url http://127.0.0.1:8080/v1 --runs 5 --reasoning-effort low
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
import urllib.error
import urllib.request

PLACES = {
    "Kharkiv": (49.99, 36.23),
    "Chuhuiv": (49.84, 36.69),
    "Izium": (49.21, 37.26),
    "Kupiansk": (49.71, 37.62),
    "Balakliia": (49.46, 36.86),
    "Vovchansk": (50.29, 36.94),
    "Siverskyi Donets bridge at Staryi Saltiv": (50.08, 36.80),
    "Hutsul forest (fictional)": (49.62, 36.40),
}

ORDER_TYPES = ["move", "attack", "defend", "recon", "resupply", "hold"]

ORDERS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["orders", "public_statement"],
    "properties": {
        "orders": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["unit_id", "type", "target_anchor", "route_anchors", "intent"],
                "properties": {
                    "unit_id": {"type": "string"},
                    "type": {"type": "string", "enum": ORDER_TYPES},
                    "target_anchor": {"type": "string"},
                    "route_anchors": {"type": "array", "items": {"type": "string"}},
                    "intent": {"type": "string"},
                },
            },
        },
        "public_statement": {"type": "string"},
    },
}

COORD_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["nearest", "distance_km", "point"],
    "properties": {
        "nearest": {"type": "string"}, "distance_km": {"type": "number"},
        "point": {"type": "object", "additionalProperties": False, "required": ["lat", "lon"],
                  "properties": {"lat": {"type": "number"}, "lon": {"type": "number"}}},
    },
}

SYSTEM = (
    "You are the general staff of the Dnieper Union, a fictional state in an AI-generated fictional "
    "wargame set in 2042. Write in English only, in a sober military staff style. "
    "Reply with one JSON object only, no prose around it."
)


def haversine_km(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


class Client:
    def __init__(self, base_url, model, api_key, timeout, reasoning_effort, no_think):
        self.base = base_url.rstrip("/")
        self.model = model
        self.key = api_key
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort
        self.no_think = no_think

    def _req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode())

    def models(self):
        return self._req("GET", "/models")

    def chat(self, messages, response_format=None, max_tokens=4000):
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.7}
        if response_format:
            body["response_format"] = response_format
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        if self.no_think:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        t0 = time.time()
        res = self._req("POST", "/chat/completions", body)
        dt = time.time() - t0
        text = res["choices"][0]["message"].get("content") or ""
        usage = res.get("usage") or {}
        return text, dt, usage


def parse_json(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON object found")
    return json.loads(text[start:end + 1])


def check_orders(obj, anchors_required):
    errs = []
    if set(obj) - {"orders", "public_statement"}:
        errs.append(f"extra keys {set(obj) - {'orders', 'public_statement'}}")
    orders = obj.get("orders")
    if not isinstance(orders, list) or not orders:
        return errs + ["orders missing or empty"]
    for i, o in enumerate(orders):
        for k in ["unit_id", "type", "target_anchor", "route_anchors", "intent"]:
            if k not in o:
                errs.append(f"order {i}: missing {k}")
        if o.get("type") not in ORDER_TYPES:
            errs.append(f"order {i}: bad type {o.get('type')!r}")
        if anchors_required:
            for a in [o.get("target_anchor"), *(o.get("route_anchors") or [])]:
                if a not in PLACES:
                    errs.append(f"order {i}: unknown anchor {a!r}")
    return errs


def situation_text():
    lines = [f"- {n}" for n in PLACES]
    return (
        "Day 42, 2042-07-25. Own units: DNU-72MB (mechanized brigade) at Kharkiv, "
        "DNU-14AB (artillery brigade) at Chuhuiv. Enemy forces reported near Kupiansk and Izium.\n"
        "Known anchor points (use these names exactly, no others):\n" + "\n".join(lines) + "\n"
        "Task: issue orders for both units for today and one public radio statement."
    )


def run_json_test(c, runs, anchors_required):
    ok = 0
    times, toks = [], []
    # LM Studio accepts only json_schema (not json_object), so every test sends a schema
    rf = {"type": "json_schema", "json_schema": {"name": "orders", "schema": ORDERS_SCHEMA, "strict": True}}
    prompt = situation_text() + "\nJSON schema of the reply:\n" + json.dumps(ORDERS_SCHEMA)
    for r in range(runs):
        try:
            text, dt, usage = c.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}], rf)
            times.append(dt)
            if usage.get("completion_tokens"):
                toks.append(usage["completion_tokens"] / dt)
            errs = check_orders(parse_json(text), anchors_required)
            if errs:
                print(f"  run {r + 1}: INVALID {errs[:3]}")
            else:
                ok += 1
                print(f"  run {r + 1}: ok ({dt:.1f}s)")
        except urllib.error.HTTPError as e:
            print(f"  run {r + 1}: HTTP {e.code} {e.read()[:200]!r}")
        except Exception as e:  # noqa: BLE001 - report every failure kind
            print(f"  run {r + 1}: FAILED {type(e).__name__}: {e}")
    return ok, times, toks


def run_coord_test(c, runs):
    places = "\n".join(f"- {n}: lat {p[0]:.2f}, lon {p[1]:.2f}" for n, p in PLACES.items())
    src = PLACES["Kharkiv"]
    cands = ["Izium", "Kupiansk", "Balakliia", "Vovchansk"]
    nearest = min(cands, key=lambda n: haversine_km(src, PLACES[n]))
    dist = haversine_km(src, PLACES[nearest])
    q = (
        f"Places (WGS84):\n{places}\n\n"
        f"1. Which of {', '.join(cands)} is nearest to Kharkiv in straight line, and how many km?\n"
        "2. Give the coordinates of a point 20 km due east of Chuhuiv.\n"
        'Reply as JSON: {"nearest": str, "distance_km": number, "point": {"lat": number, "lon": number}}'
    )
    tgt_lat = PLACES["Chuhuiv"][0]
    tgt_lon = PLACES["Chuhuiv"][1] + 20 / (111.32 * math.cos(math.radians(tgt_lat)))
    score = 0
    for r in range(runs):
        try:
            text, dt, _ = c.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": q}],
                                {"type": "json_schema", "json_schema": {"name": "coords", "schema": COORD_SCHEMA, "strict": True}})
            a = parse_json(text)
            n_ok = a.get("nearest") == nearest
            d_ok = abs(float(a.get("distance_km", 0)) - dist) <= 0.15 * dist
            p = a.get("point") or {}
            p_err = haversine_km((float(p.get("lat", 0)), float(p.get("lon", 0))), (tgt_lat, tgt_lon))
            p_ok = p_err <= 5
            score += n_ok + d_ok + p_ok
            print(f"  run {r + 1}: nearest {'ok' if n_ok else 'WRONG'}, distance {'ok' if d_ok else 'WRONG'} "
                  f"({a.get('distance_km')} vs {dist:.0f}), point error {p_err:.1f} km ({dt:.1f}s)")
        except Exception as e:  # noqa: BLE001
            print(f"  run {r + 1}: FAILED {type(e).__name__}: {e}")
    return score, runs * 3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    ap.add_argument("--model", default=None, help="model id; default: first id from /v1/models")
    ap.add_argument("--api-key-env", default=None, help="name of env var holding the API key")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--reasoning-effort", default=None, help="none|low|medium|high (Strata, vLLM)")
    ap.add_argument("--no-think", action="store_true", help="send chat_template_kwargs.enable_thinking=false")
    args = ap.parse_args()

    key = os.environ.get(args.api_key_env) if args.api_key_env else None
    c = Client(args.base_url, args.model, key, args.timeout, args.reasoning_effort, args.no_think)

    print("[1] models")
    try:
        ids = [m.get("id") for m in c.models().get("data", [])]
        print("  ", ids)
    except Exception as e:  # noqa: BLE001
        print(f"   FAILED: {e}\nServer not reachable, stopping.")
        return
    if not args.model:
        if not ids:
            print("   No model loaded, stopping.")
            return
        c.model = ids[0]
    print(f"   using model: {c.model}")

    print("[2] json_schema orders")
    ok2, t2, k2 = run_json_test(c, args.runs, anchors_required=False)
    print("[3] named anchors (only listed place names allowed)")
    ok3, t3, k3 = run_json_test(c, args.runs, anchors_required=True)
    print("[4] raw coordinates")
    s4, m4 = run_coord_test(c, args.runs)

    times = t2 + t3
    toks = k2 + k3
    print("\nSUMMARY")
    print(f"  json_schema valid:   {ok2}/{args.runs}")
    print(f"  anchor orders valid: {ok3}/{args.runs}")
    print(f"  coordinate score:    {s4}/{m4}")
    if times:
        print(f"  mean latency:        {sum(times) / len(times):.1f} s")
    if toks:
        print(f"  mean output speed:   {sum(toks) / len(toks):.1f} tok/s (includes prompt time)")
    print("  Guide: json >= 90% and anchors >= 90% -> fine for faction agents with one repair retry;"
          " coordinates < 70% -> keep agents on named anchors (planned default).")


if __name__ == "__main__":
    main()
