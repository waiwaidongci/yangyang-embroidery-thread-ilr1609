"""同框复绣配包的纯领域规则（不依赖数据库或 Web 框架）。

隐喻到规则的对应：
- 同框复绣分给几人做：一个 (motif, frame) 的纠偏量拆成多个配包，每包可独立领取。
- 每包写明盖掉哪色底线、补哪色、点数：cover_color / add_color / points。
- 只发任意顺序都能逐包缩小与获批参考色差、底线也够的一组：发出前对该组做
  全排列校验，逐包色差单调下降且任何盖色都不透支当前底线。
- 晚到的复点记录更正原照片：corrected_counts 替换观测点数，重算参考与偏差。
- 已开缝照原包收实缝回执：open 之后配包方案冻结，按原包点数登记实缝。
- 未开缝等回执齐了按实缝点数整组重验：整组重算色差，过不了停缝并退盘腾格。
- 复点与开缝并发按确认先后：所有事件带单调序号，按确认顺序串行裁决。
- 回读每包的配色依据：每包保留 basis（参考比例、实占比、缺口、受影响轴）。
"""
from itertools import permutations
from math import fsum, sqrt

from src.domain.balances import AXES, COLORS, composition, decode, encode

# 单包点数上限，避免一个配包独占整框纠偏；同时给全排列校验设规模护栏。
MAX_PACK_POINTS = 200
MAX_PERMUTATION_PACKS = 8


class ReworkError(ValueError):
    """领域规则被违反时抛出，HTTP 层映射为 4xx。"""


# --------------------------------------------------------------------------- #
# 观测与参考
# --------------------------------------------------------------------------- #
def _row_counts(row):
    return [row[f"{color}_count"] for color in COLORS]


def reference_centers(rows):
    """按纹样计算获批 ILR 参考中心（与 algorithm.evaluate 的锚定方式一致）。"""
    grouped = {}
    raw = {}
    for row in rows:
        counts = _row_counts(row)
        raw[row["id"]] = encode(composition(counts))
        if row["role_name"] == "reference":
            grouped.setdefault(row["motif"], []).append(row)
    centers = {}
    for motif, refs in grouped.items():
        refs = sorted(refs, key=lambda r: (r["frame"], r["id"]))
        frames = sorted({r["frame"] for r in refs})
        if len(frames) < 3:
            raise ReworkError(f"Motif {motif} needs at least three distinct reference frames.")
        training = [r for r in refs if r["frame"] != frames[-1]]
        centers[motif] = [
            sum(raw[r["id"]][k] for r in training) / len(training) for k in range(len(AXES))
        ]
    return centers


def corrected(rows, frame_key, corrected_counts):
    """返回复点更正后的观测行（不改原对象）。点数须为 0..2000 的非负整数。"""
    if list(corrected_counts.keys()) != list(COLORS):
        raise ReworkError("Recount must provide every color count in the canonical order.")
    for color, value in corrected_counts.items():
        if not isinstance(value, int) or value < 0 or value > 2000:
            raise ReworkError(f"Recount count for {color} must be an integer within 0..2000.")
    motif, frame = frame_key
    out, hit = [], False
    for row in rows:
        if row["motif"] == motif and row["frame"] == frame:
            row = {**row, **{f"{c}_count": corrected_counts[c] for c in COLORS}}
            hit = True
        out.append(row)
    if not hit:
        raise ReworkError("Recount frame was not found in the released observations.")
    return out


# --------------------------------------------------------------------------- #
# 色差与盖/补方向
# --------------------------------------------------------------------------- #
def _distance(coords, center):
    return sqrt(fsum((a - b) ** 2 for a, b in zip(coords, center)))


def frame_state(counts, center):
    """给定当前点数与参考中心，返回坐标、色差、目标比例与每色缺口。"""
    shares = composition(counts)
    coords = encode(shares)
    target = decode(center)
    shortfalls = [t - a for t, a in zip(target, shares)]
    return {
        "counts": list(counts),
        "shares": shares,
        "coords": coords,
        "distance": _distance(coords, center),
        "target_shares": target,
        "shortfalls": shortfalls,
    }


def _transfer(counts, cover_color, add_color, points):
    """把 points 个点从盖色移到补色；盖色不足即透支。返回新点数与是否透支。"""
    ci, ai = COLORS.index(cover_color), COLORS.index(add_color)
    if ci == ai:
        raise ReworkError("Cover color and add color must differ.")
    overdrawn = counts[ci] < points
    nxt = list(counts)
    nxt[ci] -= points
    nxt[ai] += points
    return nxt, overdrawn


# --------------------------------------------------------------------------- #
# 配包构建（同框拆给几人）
# --------------------------------------------------------------------------- #
def _monotonic_safe_points(counts, cover_color, add_color, center, cap):
    """沿单一盖→补方向扫描，返回使色差严格单调下降的最大转移点数。

    色差沿该方向近似凸函数：在到达最优点前每多移一点都更近，越过之后反弹。
    只要整组累计点数不超过这里的安全值，任何分包次序的任意前缀都落在单调区。
    """
    ci = COLORS.index(cover_color)
    available = min(counts[ci], cap)
    baseline = frame_state(counts, center)["distance"]
    prev, safe = baseline, 0
    for points in range(1, available + 1):
        trial, overdrawn = _transfer(counts, cover_color, add_color, points)
        if overdrawn:
            break
        distance = frame_state(trial, center)["distance"]
        if distance >= prev:
            break
        safe, prev = points, distance
    return safe


def build_packs(frame_key, row, center, workers):
    """为单个复绣框生成一组配包。

    方向固定：盖掉相对参考最富余的颜色，补最短缺的颜色。先求出沿该方向色差
    严格单调下降且底线不透支的最大安全点数，再按工位数等分，余数并入末包。
    每包都携带可回读的配色依据。
    """
    if not isinstance(workers, int) or not 1 <= workers <= 12:
        raise ReworkError("workers must be an integer within 1..12.")
    motif, frame = frame_key
    counts = _row_counts(row)
    state = frame_state(counts, center)
    add_index = max(range(len(COLORS)), key=state["shortfalls"].__getitem__)
    # 盖色：缺口最负（即最富余）者，且不能与补色相同。
    cover_index = min(
        (i for i in range(len(COLORS)) if i != add_index),
        key=lambda i: state["shortfalls"][i],
    )
    if state["shortfalls"][add_index] <= 0:
        raise ReworkError("Frame is not short any color; no rework pack is justified.")
    cover_color, add_color = COLORS[cover_index], COLORS[add_index]
    total_points = sum(counts)
    needed = max(1, round(state["shortfalls"][add_index] * total_points))
    safe = _monotonic_safe_points(
        counts, cover_color, add_color, center, MAX_PACK_POINTS * workers
    )
    target = min(needed, safe, counts[cover_index])
    if target < 1:
        raise ReworkError(
            "No transfer can move this frame closer without overshooting; no rework pack is justified."
        )
    # 点数不足以每工位至少一点时，缩减工位数。
    workers = min(workers, target)
    base, rem = divmod(target, workers)
    basis = {
        "motif": motif,
        "frame": frame,
        "source_row_id": row["id"],
        "reference_center": [round(v, 8) for v in center],
        "target_shares": {c: round(state["target_shares"][i], 8) for i, c in enumerate(COLORS)},
        "observed_shares": {c: round(state["shares"][i], 8) for i, c in enumerate(COLORS)},
        "shortfall_pct_points": {
            c: round(state["shortfalls"][i] * 100, 6) for i, c in enumerate(COLORS)
        },
        "distance_before": round(state["distance"], 8),
        "requested_points": needed,
        "monotonic_safe_points": safe,
        "dispatched_points": target,
    }
    packs = []
    for index in range(workers):
        points = base + (rem if index == workers - 1 else 0)
        packs.append({
            "seq": index + 1,
            "cover_color": COLORS[cover_index],
            "add_color": COLORS[add_index],
            "points": points,
            "basis": {**basis, "pack_share": f"{index + 1}/{workers}"},
        })
    return packs


# --------------------------------------------------------------------------- #
# 发出前校验：任意顺序逐包缩小色差 + 底线不透支
# --------------------------------------------------------------------------- #
def validate_dispatch(packs, counts, center):
    """全排列校验。任一次序下都须逐包降色差且盖色不透支，否则拒绝发出。"""
    if not packs:
        raise ReworkError("No pack to dispatch.")
    if len(packs) > MAX_PERMUTATION_PACKS:
        raise ReworkError(
            f"Dispatch group exceeds {MAX_PERMUTATION_PACKS} packs; split into smaller frames."
        )
    start = frame_state(counts, center)["distance"]
    for order in permutations(packs):
        current_counts = list(counts)
        prev = start
        for pack in order:
            nxt, overdrawn = _transfer(
                current_counts, pack["cover_color"], pack["add_color"], pack["points"]
            )
            if overdrawn:
                raise ReworkError(
                    "Dispatch rejected: baseline thread would be overdrawn in some ordering."
                )
            dist = frame_state(nxt, center)["distance"]
            if dist >= prev:
                raise ReworkError(
                    "Dispatch rejected: color distance does not shrink pack-by-pack in every order."
                )
            prev = dist
            current_counts = nxt
    # 终态与排列无关，给出整组完成后的预期色差。
    final_counts = list(counts)
    for pack in packs:
        final_counts, _ = _transfer(
            final_counts, pack["cover_color"], pack["add_color"], pack["points"]
        )
    return {
        "ok": True,
        "orders_checked": _factorial(len(packs)),
        "distance_before": round(start, 8),
        "distance_expected_after": round(frame_state(final_counts, center)["distance"], 8),
    }


def _factorial(n):
    result = 1
    for k in range(2, n + 1):
        result *= k
    return result


# --------------------------------------------------------------------------- #
# 执行期事件：开缝 / 实缝回执 / 整组重验 / 停缝退盘
# --------------------------------------------------------------------------- #
def open_pack(group, pack_seq, sequence, actor):
    """开缝：仅未开缝的包可领；开缝后方案冻结，仍按原包点数收回执。"""
    pack = _require_pack(group, pack_seq)
    if pack["status"] != "prepared":
        raise ReworkError("Pack already opened or returned.")
    pack["status"] = "open"
    pack["opened_by"] = actor
    pack["opened_seq"] = sequence
    return pack


def stitch_receipt(group, pack_seq, sequence, actor, actual_points):
    """实缝回执：已开缝的包按原包点数核对实缝点数后收口。"""
    pack = _require_pack(group, pack_seq)
    if pack["status"] != "open":
        raise ReworkError("Only an opened pack can file a stitch receipt.")
    if not isinstance(actual_points, int) or actual_points < 0:
        raise ReworkError("actual_points must be a non-negative integer.")
    if actual_points != pack["points"]:
        raise ReworkError(
            f"Receipt points {actual_points} differ from the frozen pack points {pack['points']}."
        )
    pack["status"] = "stitched"
    pack["receipt_seq"] = sequence
    pack["receipt_by"] = actor
    pack["actual_points"] = actual_points
    return pack


def revalidate_group(group, center):
    """未开缝整组等回执齐后，按实缝点数重算整组色差并裁决。

    要求所有包都已收口；任一包停缝（returned）则整组不可通过。
    通过 -> verified；过不了 -> stopped（停缝，等待退盘腾格）。
    """
    if any(p["status"] in {"prepared", "open"} for p in group["packs"]):
        raise ReworkError("Wait until every pack receipt is in before group revalidation.")
    if any(p["status"] == "returned" for p in group["packs"]):
        group["status"] = "stopped"
        group["revalidation"] = {"ok": False, "reason": "returned_pack_present"}
        return group["revalidation"]
    counts = list(group["baseline_counts_at_dispatch"])
    for pack in sorted(group["packs"], key=lambda p: p["seq"]):
        counts, _ = _transfer(
            counts, pack["cover_color"], pack["add_color"], pack["actual_points"]
        )
    after = frame_state(counts, center)["distance"]
    before = group["distance_before"]
    ok = after < before
    group["status"] = "verified" if ok else "stopped"
    group["revalidation"] = {
        "ok": ok,
        "distance_before": round(before, 8),
        "distance_after_actual": round(after, 8),
    }
    return group["revalidation"]


def return_tray(group, pack_seq, sequence, actor):
    """退盘：把未收口的包退回，腾出格位；该组随之停缝。"""
    pack = _require_pack(group, pack_seq)
    if pack["status"] in {"stitched", "returned"}:
        raise ReworkError("A stitched or already returned tray cannot be returned again.")
    pack["status"] = "returned"
    pack["returned_seq"] = sequence
    pack["returned_by"] = actor
    group["status"] = "stopped"
    return pack


def _require_pack(group, pack_seq):
    for pack in group["packs"]:
        if pack["seq"] == pack_seq:
            return pack
    raise ReworkError(f"Pack {pack_seq} was not found in this frame group.")
