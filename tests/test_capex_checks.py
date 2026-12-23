"""Capital-cost checks: hand-worked cases and the README claims that rest on them."""
import json

import pytest

from cstcba import capex_checks as cc
from cstcba import costmodel
from scripts import build_readme

CFG = costmodel.load_inputs()
BASE = costmodel.base_values(CFG)
HAND = {
    "mb_cost_per_km": 10.0, "escalation": 1.0, "scale_factor": 1.0, "db_capex_ratio": 0.4,
    "events_per_km_yr": 2.0, "event_direct_cost": 0.1, "event_social_cost": 0.2,
    "cst_event_reduction": 0.75, "cst_om_frac": 0.01, "replacement_cycle_yr": 15,
    "db_repl_civil_frac": 0.5, "repl_disruption_events": 5, "cst_repl_civil_frac": 0.1,
    "cst_life_yr": 40, "discount_rate": 0.05,
}


def test_db_cost_is_held_when_the_tunnel_changes_size():
    r = costmodel.evaluate(cc.hold_db_cost(dict(BASE, scale_factor=0.5), BASE["scale_factor"]), 50)
    ref = costmodel.evaluate(BASE, 50)
    assert float(r["db_capex"]) == pytest.approx(float(ref["db_capex"]))
    assert float(r["cst_capex"]) == pytest.approx(float(ref["cst_capex"]) * 0.5 / BASE["scale_factor"])


def test_like_for_like_by_hand():
    # 20 years, renewal at 15: 10 of 15 years unexpired on (0.5 - 0.1) x 4 of trench; the CST outlives the horizon
    v = 1.05
    credit = 1.6 * 10 / 15 * v ** -20
    assert float(cc.like_for_like_npv(HAND, 20)) == pytest.approx(costmodel.npv(HAND, 20) - credit)
    # CST life 16: rebuilt for 10 in year 16, 12 of 16 years unexpired at year 20
    p = dict(HAND, cst_life_yr=16)
    rebuild = 10 * (v ** -16 - 12 / 16 * v ** -20)
    assert float(cc.like_for_like_npv(p, 20)) == pytest.approx(costmodel.npv(p, 20) - credit - rebuild)
    with pytest.raises(ValueError):
        cc.like_for_like_npv(dict(HAND, cst_life_yr=9), 20)


def test_readme_claims_on_capital_cost_hold_in_results():
    c = json.loads((build_readme.RESULTS / "capex_checks.json").read_text(encoding="utf-8"))
    cost = json.loads((build_readme.RESULTS / "cost.json").read_text(encoding="utf-8"))
    rows = c["rows"]
    for h in ("h50", "h100"):
        assert rows["as_modelled"]["base"][h] == cost["base"][h]["npv_cst"]
        assert rows["as_modelled"]["high_load"][h] == cost["scenarios"]["high_load"][h]
        assert 1.8 < rows["trench"]["base"][h] / rows["as_modelled"]["base"][h] < 2.2        # "roughly doubles"
        assert rows["size_low"]["base"][h] > 0 > rows["size_high"]["high_load"][h]            # "flips both ways"
        assert c["size_factor_low"] < c["size_factor_breakeven_db_held"][h] < c["size_factor_high"]
        assert rows["like_for_like"]["base"][h] < 0 < rows["like_for_like"]["high_load"][h]   # "no sign changes"
        assert c["p_cst_pays"][h]["like_for_like"] < cost["monte_carlo"][h]["p_cst_pays"]
        be = c["size_factor_breakeven_db_held"][h]
        p = cc.hold_db_cost(dict(BASE, scale_factor=be), BASE["scale_factor"])
        assert costmodel.npv(p, int(h[1:])) == pytest.approx(0.0, abs=0.01)
    assert abs(rows["trench"]["high_load"]["h50"]) < 1.0                                      # "near zero"
    assert rows["s3_pamplona"]["base"]["h50"] > 0 > rows["s3_pamplona"]["base"]["h100"]
    # "both published premiums put direct burial above the value assumed here"
    assert rows["as_modelled"]["db_capex"] < rows["s3_barcelona"]["db_capex"] < rows["s3_pamplona"]["db_capex"]
    assert rows["s3_pamplona"]["db_capex"] / rows["s3_pamplona"]["cst_capex"] > CFG["params"]["db_capex_ratio"]["high"]
