"""模拟数据库 JSON 往返后的配包组状态机，以及 HTTP 请求 schema 校验。"""
import copy
import json

import pytest

from src.domain import rework
from src.domain.balances import COLORS
from src.domain.fixture import sample_rows
from src.schemas.rework import RecountInput

COUNTS = {c: f"{c}_count" for c in COLORS}


@pytest.fixture()
def stored_group():
    rows = sample_rows()
    centers = rework.reference_centers(rows)
    motif, frame = "pattern-4", "copy-4"
    repro = next(r for r in rows
                 if r["motif"] == motif and r["frame"] == frame
                 and r["role_name"] == "reproduction")
    packs = rework.build_packs((motif, frame), repro, centers[motif], workers=3)
    counts = [repro[COUNTS[c]] for c in COLORS]
    verdict = rework.validate_dispatch(packs, counts, centers[motif])
    group = {
        "id": "00000000-0000-0000-0000-000000000001",
        "motif": motif,
        "frame": frame,
        "status": "dispatched",
        # 经 JSONB 往返：元组变列表，整型/浮点保持，所有嵌套都是普通 dict/list。
        "baseline_counts_at_dispatch": list(counts),
        "center": list(centers[motif]),
        "distance_before": verdict["distance_before"],
        "packs": [{**pack, "status": "prepared"} for pack in packs],
        "revalidation": None,
    }
    return json.loads(json.dumps(group)), list(centers[motif])


def test_full_lifecycle_after_json_roundtrip(stored_group):
    group, center = stored_group
    seq = 0
    for pack in group["packs"]:
        seq += 1
        rework.open_pack(group, pack["seq"], seq, "worker")
        seq += 1
        rework.stitch_receipt(group, pack["seq"], seq, "worker", pack["points"])
    result = rework.revalidate_group(group, center)
    assert result["ok"] is True
    assert group["status"] == "verified"
    # 事件确认序号严格单调。
    assert seq == 2 * len(group["packs"])


def test_concurrent_open_conflict_resolved_by_confirmation_order(stored_group):
    group, _ = stored_group
    # 两个复绣师并发领同一包：先确认者成功，后确认者拿到规则冲突。
    rework.open_pack(group, 1, 11, "worker-A")
    with pytest.raises(rework.ReworkError, match="already opened"):
        rework.open_pack(group, 1, 12, "worker-B")


def test_recount_schema_canonicalizes_color_order():
    payload = RecountInput(corrected_counts={c: 100 for c in COLORS})
    assert list(payload.canonical().keys()) == list(COLORS)


def test_recount_schema_rejects_unknown_color():
    with pytest.raises(Exception):
        RecountInput(corrected_counts={**{c: 100 for c in COLORS}, "magenta": 5})


def test_return_then_group_stopped_blocks_verification(stored_group):
    group, center = copy.deepcopy(stored_group[0]), stored_group[1]
    rework.open_pack(group, 1, 1, "a")
    rework.stitch_receipt(group, 1, 2, "a", group["packs"][0]["points"])
    for pack in group["packs"][1:]:
        rework.return_tray(group, pack["seq"], pack["seq"] + 2, "b")
    result = rework.revalidate_group(group, center)
    assert result["ok"] is False and group["status"] == "stopped"
