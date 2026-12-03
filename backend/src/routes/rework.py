from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.enums import Role
from src.errors import Problem
from src.schemas.rework import (
    DispatchInput,
    PackActionInput,
    ReceiptInput,
    RecountInput,
)
from src.security import current_user, require
from src.services import rework

router = APIRouter(tags=["Rework pack execution"])


@router.post("/runs/{run_id}/rework-groups", status_code=201)
def dispatch(run_id: UUID, data: DispatchInput, user=Depends(require(Role.ANALYST))):
    return rework.dispatch(run_id, data.motif, data.frame, data.workers, user["id"])


@router.get("/runs/{run_id}/rework-groups")
def list_groups(
    run_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return rework.list_for_run(run_id, limit, offset)


@router.get("/rework-groups/{group_id}")
def group_detail(group_id: UUID, _user=Depends(current_user)):
    return rework.detail(group_id)


@router.post("/rework-groups/{group_id}/open")
def open_pack(group_id: UUID, data: PackActionInput, user=Depends(current_user)):
    group, event = rework.open_pack(group_id, data.pack_seq, user["id"])
    return {"group": group, "event": event}


@router.post("/rework-groups/{group_id}/receipt")
def receipt(group_id: UUID, data: ReceiptInput, user=Depends(current_user)):
    group, event = rework.receipt(group_id, data.pack_seq, data.actual_points, user["id"])
    return {"group": group, "event": event}


@router.post("/rework-groups/{group_id}/return")
def return_tray(group_id: UUID, data: PackActionInput, user=Depends(current_user)):
    group, event = rework.return_tray(group_id, data.pack_seq, user["id"])
    return {"group": group, "event": event}


@router.post("/rework-groups/{group_id}/revalidate")
def revalidate(group_id: UUID, user=Depends(require(Role.REVIEWER))):
    return rework.revalidate(group_id, user["id"])


@router.post("/rework-groups/{group_id}/recount")
def recount(group_id: UUID, data: RecountInput, user=Depends(require(Role.ANALYST))):
    try:
        canonical = data.canonical()
    except ValueError as error:
        raise Problem(422, "invalid_recount", str(error)) from None
    return rework.recount(group_id, canonical, user["id"])
