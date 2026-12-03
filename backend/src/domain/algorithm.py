"""Compare reproduction panels to motif-specific ILR reference balances."""
from collections import defaultdict
from math import fsum, sqrt
from statistics import mean

from src.domain.balances import AXES, COLORS, composition, decode, encode


def evaluate(rows, params):
    if {row["role_name"] for row in rows} - {"reference", "reproduction"}:
        raise ValueError("Panel kind must be reference or reproduction.")
    observed = defaultdict(list)
    raw = {}
    for row in rows:
        counts = [row[f"{color}_count"] for color in COLORS]
        coord = encode(composition(counts))
        raw[row["id"]] = (coord, counts)
        if row["role_name"] == "reference":
            observed[row["motif"]].append(row)
    centers, errors = {}, []
    for motif in sorted({row["motif"] for row in rows}):
        references = sorted(observed[motif], key=lambda row: (row["frame"], row["id"]))
        frames = sorted({row["frame"] for row in references})
        if len(frames) < 3:
            raise ValueError(f"Motif {motif} needs at least three distinct reference frames.")
        training = [row for row in references if row["frame"] != frames[-1]]
        holdout = [row for row in references if row["frame"] == frames[-1]]
        centers[motif] = [mean(axis) for axis in zip(*(raw[row["id"]][0] for row in training))]
        errors.extend(fsum((a - b) ** 2 for a, b in zip(raw[row["id"]][0], centers[motif])) for row in holdout)
    records = []
    for row in rows:
        coords, counts = raw[row["id"]]
        reference = centers[row["motif"]]
        shifts = [actual - target for actual, target in zip(coords, reference)]
        main = max(range(len(shifts)), key=lambda index: abs(shifts[index]))
        expected = decode(reference)
        observed_share = composition(counts)
        shortfalls = [target - actual for target, actual in zip(expected, observed_share)]
        next_color = max(range(len(COLORS)), key=shortfalls.__getitem__)
        distance = sqrt(fsum(value * value for value in shifts))
        records.append({
            "id": row["id"], "motif": row["motif"], "frame": row["frame"], "role_name": row["role_name"],
            **{axis: round(value, 8) for axis, value in zip(AXES, coords)},
            "balance_distance": round(distance, 8), "most_shifted_axis": AXES[main],
            "thread_color": COLORS[next_color], "estimated_gap_pct_points": round(shortfalls[next_color] * 100, 6),
            "review": bool(row["role_name"] == "reproduction" and distance >= params.balance_limit),
        })
    return {
        "metrics": {"holdout_reference_rmse": round(sqrt(mean(errors)), 8)},
        "diagnostics": {"axes": list(AXES), "reference_motif_count": len(centers), "holdout_reference_count": len(errors),
                        "centers": {motif: [round(value, 8) for value in center] for motif, center in centers.items()},
                        "review_distance": params.balance_limit},
        "records": records,
    }
