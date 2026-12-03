"""复绣配包执行服务：把领域裁决落到带事件序号的事务里。"""
from src.database import pool
from src.domain import rework
from src.domain.balances import COLORS
from src.domain.contract import RESOURCE
from src.enums import Verdict
from src.errors import Problem
from src.models import audit, datasets, rework as model, runs

_EVENT_ACTIONS = {
    "open": "rework.opened",
    "receipt": "rework.receipt",
    "return": "rework.returned",
    "revalidate": "rework.revalidated",
    "recount": "rework.recounted",
    "dispatch": "rework.dispatched",
}


def _approved_run(conn, run_id):
    run = runs.require_run(conn, run_id)
    review = runs.fetch_review(conn, run_id)
    if review is None or review["verdict"] != Verdict.APPROVE:
        raise Problem(409, "release_not_approved",
                      "Rework packs require an approved, released run.")
    return run


def dispatch(run_id, motif, frame, workers, actor_id):
    with pool.connection() as conn:
        run = _approved_run(conn, run_id)
        dataset = datasets.retrieve(conn, run["dataset_id"])
        target = [r for r in dataset["rows"]
                  if r["motif"] == motif and r["frame"] == frame
                  and r["role_name"] == "reproduction"]
        if not target:
            raise Problem(404, "frame_missing",
                          "No reproduction frame with that motif/frame in this run.")
        centers = rework.reference_centers(dataset["rows"])
        if motif not in centers:
            raise Problem(404, "motif_missing", "Motif has no reference anchor.")
        try:
            packs = rework.build_packs((motif, frame), target[0], centers[motif], workers)
            counts = [target[0][f"{c}_count"] for c in COLORS]
            verdict = rework.validate_dispatch(packs, counts, centers[motif])
        except rework.ReworkError as error:
            raise Problem(422, "rework_not_dispatchable", str(error)) from None
        prepared = [{**pack, "status": "prepared"} for pack in packs]
        group = model.create_group(
            conn, run_id, (motif, frame), len(packs), counts, centers[motif],
            verdict["distance_before"], prepared, actor_id,
        )
        seq = model.next_seq(conn, group["id"])
        model.record_event(conn, group["id"], seq, "dispatch", actor_id, {
            "workers": len(packs), "validation": verdict,
        })
        audit.record(conn, actor_id, _EVENT_ACTIONS["dispatch"], group["id"],
                     {"run_id": str(run_id), "motif": motif, "frame": frame})
        return model.get_group(conn, group["id"])


def _apply(group_id, action, actor_id, payload, domain_call):
    with pool.connection() as conn:
        locked = model.get_group(conn, group_id, lock=True)
        seq = model.next_seq(conn, locked["id"])
        try:
            domain_call(locked, seq)
        except rework.ReworkError as error:
            raise Problem(409, "rework_rule_violation", str(error)) from None
        model.save_group(conn, locked)
        event = model.record_event(conn, locked["id"], seq, action, actor_id, payload)
        audit.record(conn, actor_id, _EVENT_ACTIONS[action], locked["id"],
                     {"seq": seq, **payload})
        return model.get_group(conn, locked["id"]), event


def open_pack(group_id, pack_seq, actor_id):
    def call(locked, seq):
        rework.open_pack(locked, pack_seq, seq, actor_id)
    group, event = _apply(group_id, "open", actor_id, {"pack_seq": pack_seq}, call)
    return group, event


def receipt(group_id, pack_seq, actual_points, actor_id):
    def call(locked, seq):
        rework.stitch_receipt(locked, pack_seq, seq, actor_id, actual_points)
    group, event = _apply(
        group_id, "receipt", actor_id,
        {"pack_seq": pack_seq, "actual_points": actual_points}, call,
    )
    return group, event


def return_tray(group_id, pack_seq, actor_id):
    def call(locked, seq):
        rework.return_tray(locked, pack_seq, seq, actor_id)
    group, event = _apply(group_id, "return", actor_id, {"pack_seq": pack_seq}, call)
    return group, event


def revalidate(group_id, actor_id):
    with pool.connection() as conn:
        locked = model.get_group(conn, group_id, lock=True)
        seq = model.next_seq(conn, locked["id"])
        try:
            result = rework.revalidate_group(locked, locked["center"])
        except rework.ReworkError as error:
            raise Problem(409, "rework_rule_violation", str(error)) from None
        model.save_group(conn, locked)
        model.record_event(conn, locked["id"], seq, "revalidate", actor_id, result)
        audit.record(conn, actor_id, _EVENT_ACTIONS["revalidate"], locked["id"],
                     {"seq": seq, "ok": result["ok"]})
        return model.get_group(conn, locked["id"])


def recount(group_id, corrected_counts, actor_id):
    """晚到的复点更正原照片：重算该纹样参考中心，记录更正但不改已冻结方案。"""
    with pool.connection() as conn:
        locked = model.get_group(conn, group_id, lock=True)
        run = runs.require_run(conn, locked["run_id"])
        dataset = datasets.retrieve(conn, run["dataset_id"])
        motif, frame = locked["motif"], locked["frame"]
        try:
            updated_rows = rework.corrected(
                dataset["rows"], (motif, frame), corrected_counts,
            )
            centers = rework.reference_centers(updated_rows)
            new_center = centers[motif]
        except rework.ReworkError as error:
            raise Problem(422, "invalid_recount", str(error)) from None
        seq = model.next_seq(conn, locked["id"])
        model.record_event(conn, locked["id"], seq, "recount", actor_id, {
            "motif": motif, "frame": frame,
            "corrected_counts": corrected_counts,
            "recomputed_center": [round(v, 8) for v in new_center],
            "frozen_center_unchanged": True,
        })
        audit.record(conn, actor_id, _EVENT_ACTIONS["recount"], locked["id"],
                     {"seq": seq, "motif": motif, "frame": frame})
        return {
            "group_id": locked["id"], "seq": seq,
            "recomputed_center": [round(v, 8) for v in new_center],
            "note": "Original photo corrected; opened/frozen packs keep their original basis.",
        }


def detail(group_id):
    with pool.connection() as conn:
        group = model.get_group(conn, group_id)
        events = model.list_events(conn, group_id)
    return {"group": group, "resource": RESOURCE, "events": events}


def list_for_run(run_id, limit, offset):
    with pool.connection() as conn:
        _approved_run(conn, run_id)
        return model.list_groups(conn, run_id, limit, offset)
