from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from src.domain.balances import COLORS


class DispatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    motif: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    frame: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    workers: int = Field(ge=1, le=12)


class PackActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack_seq: int = Field(ge=1, le=12)


class ReceiptInput(PackActionInput):
    actual_points: int = Field(ge=0, le=4000)


class RecountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    corrected_counts: dict[str, Annotated[int, Field(ge=0, le=2000)]] = Field(
        min_length=4, max_length=4,
    )

    def canonical(self):
        missing = set(COLORS) - set(self.corrected_counts)
        if missing:
            raise ValueError(f"Recount is missing colors: {sorted(missing)}.")
        return {color: self.corrected_counts[color] for color in COLORS}
