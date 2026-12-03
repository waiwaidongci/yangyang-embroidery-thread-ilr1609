"""复绣配包领域规则测试：只依赖纯函数，无需数据库或 Redis。"""
import pytest

from src.domain import rework
from src.domain.balances import COLORS, decode, encode
from src.domain.fixture import sample_rows

COUNTS = {c: f"{c}_count" for c in COLORS}


@pytest.fixture(scope="module")
def rows():
    return sample_rows()


@pytest.fixture(scope="module")
def centers(rows):
    return rework.reference_centers(rows)


def _frame_rows(rows, motif, frame):
    return [r for r in rows if r["motif"] == motif and r["frame"] == frame]


def test_reference_centers_cover_six_motifs(centers):
    assert len(centers) == 6
    for center in centers.values():
        assert len(center) == 3


def test_center_decodes_to_closed_composition(centers):
    for center in centers.values():
        shares = decode(center)
        assert sum(shares) == pytest.approx(1.0)
        assert all(s > 0 for s in shares)


def test_build_packs_splits_frame_across_workers(rows, centers):
    motif = "pattern-1"
    repro = next(r for r in _frame_rows(rows, motif, "copy-1")
                 if r["role_name"] == "reproduction")
    packs = rework.build_packs((motif, "copy-1"), repro, centers[motif], workers=4)
    # 近参考框安全点数少时自动缩减工位数，但每包至少一点且不超过申请工位数。
    assert 1 <= len(packs) <= 4
    assert [p["seq"] for p in packs] == list(range(1, len(packs) + 1))
    counts = [repro[COUNTS[c]] for c in COLORS]
    verdict = rework.validate_dispatch(packs, counts, centers[motif])
    assert verdict["ok"] is True
    # 拆分后每包至少一点，盖色底线足够覆盖总点数。
    cover_index = COLORS.index(packs[0]["cover_color"])
    assert sum(p["points"] for p in packs) <= repro[COUNTS[COLORS[cover_index]]]
    # 每包写明盖色、补色、点数，且盖补异色。
    for pack in packs:
        assert pack["cover_color"] in COLORS
        assert pack["add_color"] in COLORS
        assert pack["cover_color"] != pack["add_color"]
        assert pack["points"] >= 1
        # 回读配色依据齐备。
        basis = pack["basis"]
        assert basis["source_row_id"] == repro["id"]
        assert set(basis["target_shares"]) == set(COLORS)
        assert "distance_before" in basis


def test_dispatch_validates_every_permutation_and_baseline(rows, centers):
    motif = "pattern-2"
    repro = next(r for r in _frame_rows(rows, motif, "copy-2")
                 if r["role_name"] == "reproduction")
    packs = rework.build_packs((motif, "copy-2"), repro, centers[motif], workers=3)
    counts = [repro[COUNTS[c]] for c in COLORS]
    verdict = rework.validate_dispatch(packs, counts, centers[motif])
    assert verdict["ok"] is True
    assert verdict["orders_checked"] == 6
    assert verdict["distance_expected_after"] < verdict["distance_before"]


def test_dispatch_rejected_when_baseline_overdraws(centers):
    motif = "pattern-1"
    center = centers[motif]
    # 盖色只有 5 个底线点，却要移走 30 个 -> 必透支。
    row = {"id": "x1", "motif": motif, "frame": "copy-9", "role_name": "reproduction",
           COUNTS["scarlet"]: 5, COUNTS["ochre"]: 60,
           COUNTS["indigo"]: 55, COUNTS["jade"]: 50}
    packs = [
        {"seq": 1, "cover_color": "scarlet", "add_color": "jade", "points": 15, "basis": {}},
        {"seq": 2, "cover_color": "scarlet", "add_color": "jade", "points": 15, "basis": {}},
    ]
    with pytest.raises(rework.ReworkError, match="overdrawn"):
        rework.validate_dispatch(packs, [5, 60, 55, 50], center)


def test_dispatch_rejected_when_distance_does_not_shrink(rows, centers):
    motif = "pattern-2"
    center = centers[motif]
    repro = next(r for r in _frame_rows(rows, motif, "copy-2")
                 if r["role_name"] == "reproduction")
    counts = [repro[COUNTS[c]] for c in COLORS]
    good = rework.build_packs((motif, "copy-2"), repro, center, workers=1)[0]
    # 反向：把短缺色盖掉、补到富余色。取一点（保证底线不透支），色差只会变大。
    assert counts[COLORS.index(good["add_color"])] >= 1
    backwards = {"seq": 1, "cover_color": good["add_color"],
                 "add_color": good["cover_color"], "points": 1, "basis": {}}
    with pytest.raises(rework.ReworkError, match="does not shrink"):
        rework.validate_dispatch([backwards], counts, center)


def test_recount_corrects_original_photo_and_recomputes(rows, centers):
    motif, frame = "pattern-3", "copy-1"
    original = next(r for r in _frame_rows(rows, motif, frame)
                    if r["role_name"] == "reproduction")
    new_counts = {c: original[COUNTS[c]] for c in COLORS}
    new_counts["indigo"] += 40
    updated = rework.corrected(rows, (motif, frame), new_counts)
    fixed = next(r for r in updated
                 if r["motif"] == motif and r["frame"] == frame
                 and r["role_name"] == "reproduction")
    assert fixed[COUNTS["indigo"]] == original[COUNTS["indigo"]] + 40
    # 原始行不被就地修改。
    assert original[COUNTS["indigo"]] != fixed[COUNTS["indigo"]]
    new_centers = rework.reference_centers(updated)
    assert len(new_centers) == 6


def test_recount_rejects_out_of_range_and_unknown_frame(rows):
    motif, frame = "pattern-1", "copy-1"
    bad = {c: 100 for c in COLORS}
    bad["jade"] = 5000
    with pytest.raises(rework.ReworkError, match="0..2000"):
        rework.corrected(rows, (motif, frame), bad)
    with pytest.raises(rework.ReworkError, match="not found"):
        rework.corrected(rows, ("pattern-1", "no-such-frame"), {c: 100 for c in COLORS})


def _make_group(rows, centers, motif="pattern-1", frame="copy-3", workers=3):
    repro = next(r for r in _frame_rows(rows, motif, frame)
                 if r["role_name"] == "reproduction")
    packs = rework.build_packs((motif, frame), repro, centers[motif], workers=workers)
    counts = [repro[COUNTS[c]] for c in COLORS]
    rework.validate_dispatch(packs, counts, centers[motif])
    return {
        "frame_key": [motif, frame],
        "status": "dispatched",
        "baseline_counts_at_dispatch": counts,
        "distance_before": rework.frame_state(counts, centers[motif])["distance"],
        "packs": [{**p, "status": "prepared"} for p in packs],
    }, centers[motif]


def test_open_then_frozen_receipt_then_group_revalidate(rows, centers):
    group, center = _make_group(rows, centers)
    seq = 10
    for pack in group["packs"]:
        seq += 1
        rework.open_pack(group, pack["seq"], seq, "embroiderer-a")
        # 已开缝不能重复开缝。
        with pytest.raises(rework.ReworkError, match="already opened"):
            rework.open_pack(group, pack["seq"], seq + 1, "embroiderer-b")
        seq += 1
        # 实缝点数必须与冻结的原包一致。
        with pytest.raises(rework.ReworkError, match="differ from the frozen"):
            rework.stitch_receipt(group, pack["seq"], seq, "embroiderer-a",
                                  pack["points"] + 1)
        rework.stitch_receipt(group, pack["seq"], seq, "embroiderer-a", pack["points"])
    result = rework.revalidate_group(group, center)
    assert result["ok"] is True
    assert group["status"] == "verified"
    assert result["distance_after_actual"] < result["distance_before"]


def test_revalidation_waits_for_all_receipts(rows, centers):
    group, center = _make_group(rows, centers)
    rework.open_pack(group, 1, 1, "a")
    rework.stitch_receipt(group, 1, 2, "a", group["packs"][0]["points"])
    with pytest.raises(rework.ReworkError, match="every pack receipt"):
        rework.revalidate_group(group, center)


def test_failed_revalidation_stops_and_return_frees_slot(rows, centers):
    group, center = _make_group(rows, centers)
    # 第一个包正常收口，第二个包退盘 -> 整组停缝。
    rework.open_pack(group, 1, 1, "a")
    rework.stitch_receipt(group, 1, 2, "a", group["packs"][0]["points"])
    rework.open_pack(group, 2, 3, "b")
    rework.return_tray(group, 2, 4, "b")
    # 第三个未处理包也需收口判定；直接退盘。
    rework.return_tray(group, 3, 5, "c")
    result = rework.revalidate_group(group, center)
    assert result["ok"] is False
    assert group["status"] == "stopped"
    # 已退盘不能重复退，已收口不能退。
    with pytest.raises(rework.ReworkError, match="cannot be returned again"):
        rework.return_tray(group, 2, 6, "b")
    with pytest.raises(rework.ReworkError, match="cannot be returned again"):
        rework.return_tray(group, 1, 7, "a")


def test_no_shortfall_frame_has_no_pack(centers):
    motif = "pattern-1"
    # 直接用参考中心反解出的合法比例造点 -> 几乎无缺口，不应配包。
    target = decode(centers[motif])
    total = 200
    counts = [round(total * s) for s in target]
    counts[-1] += total - sum(counts)
    row = {"id": "z1", "motif": motif, "frame": "copy-0", "role_name": "reproduction",
           **{COUNTS[c]: counts[i] for i, c in enumerate(COLORS)}}
    with pytest.raises(rework.ReworkError, match="no rework pack is justified"):
        rework.build_packs((motif, "copy-0"), row, centers[motif], workers=2)


def test_pack_group_too_large_refuses_permutation(rows, centers):
    group, center = _make_group(rows, centers, workers=3)
    big = group["packs"] * 3  # 9 个包，超过全排列护栏
    with pytest.raises(rework.ReworkError, match="exceeds"):
        rework.validate_dispatch(big, group["baseline_counts_at_dispatch"], center)


def test_encode_decode_roundtrip_stable():
    shares = [0.31, 0.27, 0.22, 0.20]
    assert sum(decode(encode(shares))) == pytest.approx(1.0)
    assert decode(encode(shares)) == pytest.approx(shares, abs=1e-9)
