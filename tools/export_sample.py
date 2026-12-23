"""Pack a campaign as a sample shipped with the game: python tools/export_sample.py "Campaign 14"

Every prompt and answer of the AI calls goes in as well: look through the campaign before publishing it.
"""
import sys
from pathlib import Path

from warsim import CAMPAIGN_DIR
from warsim.storage.sample import SAMPLE_DIR, SUFFIX, export_sample

if __name__ == "__main__":
    name = sys.argv[1]
    out = SAMPLE_DIR / (name + SUFFIX)
    export_sample(Path(CAMPAIGN_DIR) / name / "campaign.db", out)
    print(f"{out} ({out.stat().st_size / 1e6:.1f} MB)")
