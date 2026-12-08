"""
The model pack logo is placed twice: by the engine (engine/pack_brand.py placement,
used for the pack's pages and over MCP) and by the window (ui/js/pack.js, which draws
it into every picture and video frame). Both read the same table of cases,
tests/fixtures/pack_brand_placement.json: this checks the engine against it, and
tests/test_pack_brand_logic.cjs checks the window. If the engine's sums change, this
fails first, and the table (and the window) must follow.
"""
import json
from pathlib import Path

import pytest

from engine import pack_brand as PB

CASES = json.loads((Path(__file__).parent / "fixtures" / "pack_brand_placement.json").read_text("utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: "-".join(str(a) for a in c["args"]))
def test_the_engine_places_the_logo_where_the_window_expects(case):
    assert list(PB.placement(*case["args"])) == case["expect"]


def test_the_table_has_cases_that_land_on_a_half():
    # Python rounds 4.5 to 4 and JavaScript's Math.round to 5: the table must catch that.
    halves = 0
    for case in CASES:
        width, height, logo_w, logo_h, _corner, size = case["args"]
        short = min(width, height)
        scale = size * short / max(logo_w, logo_h, 1)
        for value in (logo_w * scale, logo_h * scale, PB.MARGIN * short):
            if value - int(value) == 0.5:
                halves += 1
    assert halves >= 3
