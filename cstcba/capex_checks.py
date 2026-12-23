"""How far the sign of the NPV rests on the capital-cost assumptions.

The main model ties direct-buried (DB) capex to CST capex (`db_capex_ratio`), so sweeping the CST size
also shrinks the DB cost, and it credits a residual value to the CST only. The checks here re-price the
base and high-load cases with those choices replaced; they do not change the headline model.
"""
from __future__ import annotations

import numpy as np

from . import costmodel, discount, sensitivity


def hold_db_cost(p: dict, base_scale: float) -> dict:
    """Same inputs, but DB capex stays at its value for `base_scale` whatever the CST size factor is."""
    return dict(p, db_capex_ratio=p["db_capex_ratio"] * base_scale / p["scale_factor"])


def like_for_like_npv(p: dict, horizon: int):
    """NPV with the DB trenches credited for unexpired life and the CST rebuilt when its life ends.

    DB credit: unexpired share of the renewal civil cost at the horizon, net of the CST's in-tunnel share.
    CST: full capex again at the end of life if that falls before the horizon, less the rebuild's residual.
    """
    df = discount.factors(horizon, p.get("discount_rate"))
    r = costmodel.evaluate(p, horizon)
    cycle = np.maximum(1, np.rint(np.asarray(p["replacement_cycle_yr"], dtype=float))).astype(int)
    unexpired = 1.0 - (horizon % cycle) / cycle
    db_credit = (p["db_repl_civil_frac"] - p["cst_repl_civil_frac"]) * r["db_capex"] * unexpired * df[horizon]
    life = np.rint(np.asarray(p["cst_life_yr"], dtype=float)).astype(int)
    if np.any(2 * life < horizon):
        raise ValueError("more than one CST rebuild inside the horizon is not modelled")
    rebuild = np.where(life < horizon, r["cst_capex"] * (
        df[np.minimum(life, horizon)] - (1.0 - (horizon - life) / life) * df[horizon]), 0.0)
    return r["npv_cst"] - db_credit - rebuild


def results(cfg: dict, trench_cost_per_m: float) -> dict:
    """`trench_cost_per_m`: S$/m of the corridor module's arterial layout (results/corridor.json)."""
    base = costmodel.base_values(cfg)
    scale = base["scale_factor"]
    capex = base["mb_cost_per_km"] * base["escalation"] * scale
    spec = cfg["params"]["scale_factor"]
    chk = cfg["capex_checks"]
    high = {k: v for k, v in cfg["scenarios"]["high_load"].items() if k != "label"}

    def ratio(r):
        return lambda p: dict(p, db_capex_ratio=r)

    def size(s):
        return lambda p: hold_db_cost(dict(p, scale_factor=s), scale)

    cases = {
        "trench": ("Direct-buried capex = this repo's own arterial trench cost",
                   ratio(trench_cost_per_m / 1000.0 / capex)),
        "as_modelled": ("Direct-buried capex as modelled", lambda p: p),
        "s3_barcelona": (f"Direct-buried capex if the tunnel is {chk['s3_premium_barcelona']:.0%} dearer (S3, Barcelona)",
                         ratio(1.0 / (1.0 + chk["s3_premium_barcelona"]))),
        "s3_pamplona": (f"Direct-buried capex if the tunnel is {chk['s3_premium_pamplona']:.0%} dearer (S3, Pamplona)",
                        ratio(1.0 / (1.0 + chk["s3_premium_pamplona"]))),
        "size_low": (f"CST size factor {spec['low']:g}, direct-buried cost held", size(spec["low"])),
        "size_high": (f"CST size factor {spec['high']:g}, direct-buried cost held", size(spec["high"])),
    }
    rows = {}
    for key, (label, edit) in cases.items():
        row = {"label": label}
        for case, p in (("base", base), ("high_load", dict(base, **high))):
            q = edit(p)
            r = {h: costmodel.evaluate(q, h) for h in cfg["horizons"]}
            row["cst_capex"] = float(r[cfg["horizons"][0]]["cst_capex"])
            row["db_capex"] = float(r[cfg["horizons"][0]]["db_capex"])
            row[case] = {f"h{h}": float(v["npv_cst"]) for h, v in r.items()}
        rows[key] = row
    rows["like_for_like"] = {
        "label": "Residual value for buried trenches too; CST rebuilt at end of life",
        "cst_capex": rows["as_modelled"]["cst_capex"], "db_capex": rows["as_modelled"]["db_capex"],
        "base": {f"h{h}": float(like_for_like_npv(base, h)) for h in cfg["horizons"]},
        "high_load": {f"h{h}": float(like_for_like_npv(dict(base, **high), h)) for h in cfg["horizons"]},
    }

    mc = cfg["monte_carlo"]
    draws = sensitivity.draw_inputs(cfg, mc["draws"], mc["seed"])
    p_pays, size_be = {}, {}
    for h in cfg["horizons"]:
        p_pays[f"h{h}"] = {
            "db_cost_held": float((costmodel.evaluate(hold_db_cost(draws, scale), h)["npv_cst"] > 0).mean()),
            "like_for_like": float((like_for_like_npv(draws, h) > 0).mean()),
        }
        # NPV is linear in the CST size once the DB cost is held, so two points give the breakeven
        f0, f1 = (costmodel.npv(size(s)(base), h) for s in (spec["low"], spec["high"]))
        size_be[f"h{h}"] = spec["low"] + (spec["high"] - spec["low"]) * f0 / (f0 - f1)
    return {"trench_cost_per_km": trench_cost_per_m / 1000.0, "high_load_inputs": high,
            "size_factor_low": spec["low"], "size_factor_high": spec["high"],
            "rows": rows, "size_factor_breakeven_db_held": size_be, "p_cst_pays": p_pays}
