"""Input contract for 手绣挂幅色线覆面复绣配包."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-embroidery-thread-ilr'
TITLE = '手绣挂幅色线覆面复绣配包'
METHOD = '顺序二分等距对数比编码（ILR）'
TEAM = '南湾手绣坊的四位挂幅复绣师与一名配线员'
WORKFLOW = '师傅用点阵照片记同一纹样四种线色覆盖点。不同尺寸不能直接比点数，对着总占比改一个颜色会连带影响其余分量，往年逐条纠补时也容易用错色线包。'
DOWNSTREAM = '交接纹样冷暖与组内色平衡坐标、对应色组短缺和按工作台色线格位生成的复绣配包单。'
RESOURCE = 'embroidery-color-cover-counts'
SAMPLE_FILE = 'nanwan-embroidery-motif-board-22.json'
MIN_ROWS = 35


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    motif: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    frame: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    role_name: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    scarlet_count: int = Field(ge=0, le=2000)
    ochre_count: int = Field(ge=0, le=2000)
    indigo_count: int = Field(ge=0, le=2000)
    jade_count: int = Field(ge=0, le=2000)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    balance_limit: float = Field(0.35, ge=0.12, le=0.8)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows


RULE = {"metric": 'holdout_reference_rmse', "operator": '<=', "threshold": 0.15,
        "success_action": 'release_thread_rework_packs', "fallback_action": 'remeasure_motif_color_coverage'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value <= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
