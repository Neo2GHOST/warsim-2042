"""What made a turn stand out, for the marks in the timeline. Worked out from the stored outcomes, so old campaigns have it too."""
from __future__ import annotations

HEAVY_LOSSES = 1500      # military casualties of one turn
MASS_DEATH = 1000      # civilian casualties of one turn; those of a lasting disaster count only when they are many at once
BIG_WEAPONS = {"missile_medium", "missile_long", "strike_aircraft"}


def step_flags(outcomes: list[dict], key_moments: list[str], days: float = 1) -> list[dict]:
    """[{kind, text}] in the order of their weight; kinds: superweapon, capitulation, war, leader, massdeath, losses, destruction, disaster, missiles."""
    found: dict[str, list[str]] = {}
    add = lambda kind, text: found.setdefault(kind, []).append(str(text)[:220])
    military = civilian = strikes = 0
    for o in outcomes or []:
        kind, res, losses = o.get("kind") or "", o.get("result"), o.get("losses") or {}
        if kind in ("nuclear", "biological") and o.get("type") == "special":
            add("superweapon", o["text"])
            military += losses.get("military", 0)
        elif o.get("type") == "neighbour" and res == "war_over":
            add("capitulation", o["text"])
        elif o.get("type") == "neighbour" and res == "declare_war":
            add("war", o["text"])
        elif o.get("type") == "disaster" and res == "start" and o.get("severity", 0) >= 1:
            add("disaster", o["text"])
        elif res == "hit" and (kind in BIG_WEAPONS or o.get("weapon") in BIG_WEAPONS or (kind == "strike" and "issile" in o["text"])):
            strikes += 1
        dead = losses.get("civilian", 0)
        civilian += dead if o.get("result") != "ongoing" or dead >= 300 else 0
        military += sum((o.get("unit_losses") or {}).values())
    for k in key_moments or []:
        if ", was killed" in k or " was killed" in k and " of " in k:
            add("leader", k)
        elif k.endswith(" was destroyed") or "was put out of action" in k or "no longer combat-effective" in k:
            add("destruction", k)
    if civilian >= MASS_DEATH:
        add("massdeath", f"About {civilian} civilian casualties")
    if military >= HEAVY_LOSSES * max(1.0, min(days, 7) / 3):
        add("losses", f"About {military} military casualties")
    if strikes >= 2:
        add("missiles", f"{strikes} missile or air strikes hit their targets")
    order = ["superweapon", "capitulation", "war", "leader", "massdeath", "losses", "destruction", "disaster", "missiles"]
    return [{"kind": k, "text": "\n".join(found[k][:4])} for k in order if k in found]
