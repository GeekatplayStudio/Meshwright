"""
One model, several printers: which to print it on.

For each printer: whether the model fits its plate, how much of its detail is
finer than the printer can make, whether its colours fit the printer's slots, and
what it costs in material, money and time. Then one recommendation, in words, with
the reason.

The detail figure here is the share of the surface whose wall is thinner than the
printer's smallest feature, from one measurement of wall thickness shared by every
printer (Print check's second measurement). Print check itself also slices the
model at each printer's resolution; that is the figure to trust for one printer,
this one is for choosing between several quickly.
"""
from __future__ import annotations

import numpy as np

MAX_PRINTERS = 8
# Less than this share of the surface too fine is noise at the edges, not lost detail.
LOST_NOISE = 0.001


def detail(thickness_mm, profile: dict) -> dict | None:
    """Share of the surface finer than the printer can make, and thin enough to break."""
    if thickness_mm is None or not len(thickness_mm):
        return None
    t = np.asarray(thickness_mm, dtype=np.float64)
    smallest = float(profile["min_feature_mm"])
    fragile = float(profile.get("fragile_below_mm") or smallest)
    lost = float((t < smallest).mean())
    weak = float(((t >= smallest) & (t < fragile)).mean())
    return {"lost_share": round(lost, 4), "fragile_share": round(weak, 4),
            "min_feature_mm": round(smallest, 4), "keeps_all": lost < LOST_NOISE}


def fit(sizes_mm, build_mm) -> dict | None:
    """Whether every part fits the plate (turned on the plate if need be), and the scale that would."""
    build = [float(v or 0) for v in (build_mm or [0, 0, 0])]
    if not all(build):
        return None
    sizes = np.asarray(sizes_mm, dtype=np.float64).reshape(-1, 3)
    foot = np.sort(sizes[:, :2], axis=1)
    bed = sorted(build[:2])
    scales = np.minimum.reduce([bed[0] / np.maximum(foot[:, 0], 1e-9), bed[1] / np.maximum(foot[:, 1], 1e-9),
                                build[2] / np.maximum(sizes[:, 2], 1e-9)])
    worst = int(np.argmin(scales))
    return {"fits": bool(scales[worst] >= 1.0), "largest_scale": round(float(scales[worst]), 2),
            "size_mm": [round(float(v), 1) for v in sizes[worst]], "build_mm": [round(v, 1) for v in build],
            "parts": int(len(sizes))}


INF = float("inf")


def _key(row: dict) -> tuple:
    """Smaller is better: fits, keeps detail (then loses least), fewest swaps by hand,
    then money (if every row has a price) or time. Unknown money or time sorts last."""
    est = row.get("estimate") or {}
    det = row.get("detail") or {}
    col = row.get("colours") or {}
    lost = det.get("lost_share")
    cost = est.get("cost")
    seconds = est.get("seconds")
    return (0 if (row.get("fit") or {}).get("fits", True) else 1,
            0 if lost is None or lost < LOST_NOISE else 1,
            round(float(lost or 0.0), 2),
            int(col.get("by_hand") or 0),
            (float(cost) if cost is not None else INF) if row.get("_by_cost") else 0.0,
            float(seconds) if seconds is not None else INF)


def _share(share: float) -> str:
    """'30 %', '3 %', '0.4 %', as the card writes it."""
    p = float(share) * 100.0
    return f"{p:.0f} %" if p >= 1 else f"{max(0.1, round(p, 1)):g} %"


def recommend(rows: list[dict]) -> dict:
    """{"best": printer id or None, "why": sentence}. Rows with an error are never chosen."""
    usable = [r for r in rows if not r.get("error")]
    if not usable:
        return {"best": None, "why": "None of these printers could be measured for this model. "
                                     "Each row says why."}
    if all(not r.get("estimate") and not r.get("detail") for r in usable):
        return {"best": None, "why": "The model could not be weighed or measured: it is not a closed solid. "
                                     "Press Repair, then compare again."}
    by_cost = all((r.get("estimate") or {}).get("cost") is not None for r in usable) and len(usable) > 1
    for r in usable:
        r["_by_cost"] = by_cost
    ranked = sorted(usable, key=_key)
    for r in usable:
        r.pop("_by_cost", None)
    best = ranked[0]
    reasons = []
    fits = (best.get("fit") or {}).get("fits", True)
    if not fits:
        return {"best": None, "why": "The model is larger than every one of these printers. "
                                     "Scale it down, or cut it into parts (Cut card), and compare again."}
    reasons.append("fits")
    det = best.get("detail") or {}
    losses = [(r.get("detail") or {}).get("lost_share") for r in usable]
    if det.get("lost_share") is None:
        pass
    elif det["keeps_all"]:
        reasons.append("keeps all its detail")
    elif det["lost_share"] <= min(v for v in losses if v is not None):
        reasons.append(f"loses the least detail ({_share(det['lost_share'])} of the surface)")
    else:
        reasons.append(f"loses {_share(det['lost_share'])} of its detail")
    col = best.get("colours") or {}
    if col.get("used", 0) > 1:
        swaps = [int((r.get("colours") or {}).get("by_hand") or 0) for r in usable if r.get("colours")]
        if not col.get("by_hand"):
            reasons.append(f"holds all {col['used']} filaments")
        elif col["by_hand"] <= min(swaps):
            reasons.append(f"needs the fewest spool swaps by hand ({col['by_hand']})")
        else:
            reasons.append(f"needs {col['by_hand']} spool swaps by hand")
    est = best.get("estimate") or {}
    if len(usable) > 1 and est:
        # Only said when it is true of every printer compared, not just of those left.
        costs = [(r.get("estimate") or {}).get("cost") for r in usable]
        times = [(r.get("estimate") or {}).get("seconds") for r in usable]
        if by_cost and est.get("cost") is not None and est["cost"] <= min(costs):
            reasons.append("costs least")
        elif est.get("seconds") is not None and None not in times and est["seconds"] <= min(times):
            reasons.append(f"is quickest ({est['duration']})")
    words = ", ".join(reasons[:-1]) + (" and " if len(reasons) > 1 else "") + reasons[-1]
    return {"best": best["id"], "why": f"{best['name']}: {words}."}
