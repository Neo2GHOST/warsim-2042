"""AI configuration (config/ai.yaml) and local secrets (config/secrets.local.yaml, git-ignored)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from .. import PROJECT_ROOT

CONFIG_PATH = PROJECT_ROOT / "config" / "ai.yaml"
SECRETS_PATH = PROJECT_ROOT / "config" / "secrets.local.yaml"


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8"))


def save_config(cfg: dict, path: Path | None = None) -> None:
    validate_config(cfg)
    (path or CONFIG_PATH).write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")


def validate_config(cfg: dict) -> None:
    provs = cfg.get("providers") or {}
    if not provs:
        raise ValueError("at least one provider is required")
    for name, p in provs.items():
        if p.get("type") not in ("anthropic", "openai", "openai_compatible"):
            raise ValueError(f"provider {name}: unknown type {p.get('type')!r}")
        if p["type"] == "openai_compatible" and not str(p.get("base_url", "")).startswith(("http://", "https://")):
            raise ValueError(f"provider {name}: base_url must start with http:// or https://")
        for k in p:
            if k in ("api_key", "key", "token"):
                raise ValueError(f"provider {name}: keys do not belong in ai.yaml; use api_key_env or the Settings key field")
    for role, r in (cfg.get("routing") or {}).items():
        if r.get("provider") not in provs:
            raise ValueError(f"routing {role}: unknown provider {r.get('provider')!r}")
    pics = cfg.get("pictures") or {}
    if pics.get("mode", "step") not in ("off", "step", "run"):
        raise ValueError("pictures: mode must be off, step or run")
    if not 1 <= int(pics.get("max_per_step", 12)) <= 30:
        raise ValueError("pictures: 1 to 30 pictures per turn")


def route(cfg: dict, role: str, faction: str | None = None) -> tuple[str, dict, dict]:
    """Return (provider name, provider config, merged role settings) for e.g. role='faction.staff'."""
    routing = cfg.get("routing") or {}
    keys = []
    if faction and role.startswith("faction."):
        keys.append(f"faction.{faction}.{role.split('.', 1)[1]}")
    keys += [role, "default"]
    for k in keys:
        if k in routing:
            r = dict(routing[k])
            name = r["provider"]
            return name, dict(cfg["providers"][name]), r
    raise KeyError(f"no routing for {role}")


def _secrets() -> dict:
    if SECRETS_PATH.exists():
        return yaml.safe_load(SECRETS_PATH.read_text(encoding="utf-8")) or {}
    return {}


def api_key_for(provider_name: str, p: dict) -> str | None:
    env = p.get("api_key_env")
    if env and os.environ.get(env):
        return os.environ[env]
    return _secrets().get(provider_name)


def set_secret(provider_name: str, key: str | None) -> None:
    s = _secrets()
    if key:
        s[provider_name] = key
    else:
        s.pop(provider_name, None)
    SECRETS_PATH.write_text(yaml.safe_dump(s), encoding="utf-8")


def has_secret(provider_name: str, p: dict) -> bool:
    return bool(api_key_for(provider_name, p))
