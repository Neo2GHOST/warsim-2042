"""WARSIM 2042: an AI-generated fictional wargame."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORLD_DIR = PROJECT_ROOT / "world"
SCENARIO_DIR = PROJECT_ROOT / "scenarios"
CAMPAIGN_DIR = PROJECT_ROOT / "campaigns"
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

FICTION_NOTICE = (
    "WARSIM 2042 is an AI-generated work of fiction. All states, leaders, armed forces and events "
    "are invented; only the geography is real."
)
