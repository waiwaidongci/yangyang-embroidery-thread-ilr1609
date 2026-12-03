"""Prepare thread color trays with distinct reproduction frames and targeted contrasts."""
from collections import Counter


def plan(records, capacity):
    ranked = sorted((row for row in records if row["review"]),
                    key=lambda row: (-row["balance_distance"], -row["estimated_gap_pct_points"], row["id"]))
    unique = {}
    for row in ranked:
        unique.setdefault((row["motif"], row["frame"]), row)
    pending = list(unique.values())
    items = []
    prepared = Counter()
    while pending and len(items) < capacity:
        row = min(pending, key=lambda row: (prepared[row["thread_color"]], -row["balance_distance"], row["id"]))
        pending.remove(row)
        prepared[row["thread_color"]] += 1
        items.append({"id": row["id"], "motif": row["motif"], "frame": row["frame"],
                      "tray_color": row["thread_color"], "inspect_axis": row["most_shifted_axis"],
                      "estimated_gap_pct_points": row["estimated_gap_pct_points"]})
    return {"items": items, "capacity_unit": "one_reproduction_thread_tray",
            "trays_by_thread_color": dict(prepared),
            "remaining_frames": [f"{row['motif']}:{row['frame']}" for row in pending]}
