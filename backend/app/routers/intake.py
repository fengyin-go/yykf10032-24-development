"""整修受理接口：按受理号打开整修事项、领办和验收。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.routers.resource import _request_context
from app.schemas import ActionPayload, ActionResult

router = APIRouter(prefix="/api", tags=["整修受理"])

# ======== 整修受理接口：按受理号恢复领办与验收进度 ========

@router.get("/repair-intakes", response_model=list[dict])
def list_repair_intakes(
    status: str | None = Query(default=None),
    team: str | None = Query(default=None),
    source: int | None = Query(default=None),
) -> list[dict[str, Any]]:
    """列出整修受理台账。"""
    from app.services.intake import intake_rows

    rows = [dict(row) for row in intake_rows()]
    if status:
        rows = [row for row in rows if str(row.get("整修状态", "")) == status]
    if team:
        rows = [
            row for row in rows
            if team in (str(row.get("指派班组", "")), str(row.get("领办班组", "")))
        ]
    if source is not None:
        rows = [row for row in rows if int(row.get("来源检查单", 0) or 0) == source]
    return rows


@router.get("/repair-intakes/{intake_no}", response_model=dict)
def get_repair_intake(intake_no: str, request: Request) -> dict[str, Any]:
    """按整修受理号打开受理事项，含能否由当前班组继续办理的判断。"""
    from app.services.intake import find_intake, intake_snapshot, team_from_context

    intake = find_intake(intake_no)
    if intake is None:
        raise HTTPException(status_code=404, detail=f"整修受理号 {intake_no} 不存在")
    view = intake_snapshot(intake_no) or dict(intake)
    team = team_from_context(_request_context(request))
    owner = str(intake.get("领办班组", "")).strip()
    state = str(intake.get("整修状态", ""))
    view["当前班组"] = team
    view["可办理"] = (owner == team or (not owner and view.get("指派班组") == team)) and state != "已验收"
    view["可查看"] = True
    if not owner:
        view["说明"] = "尚未领办，可由指派班组领办"
    elif state == "已验收":
        view["说明"] = f"已由{intake.get('验收人') or owner}完成验收"
    elif team and team != owner:
        view["说明"] = f"已由{owner}领办，{team}只能查看，不能办理"
    else:
        view["说明"] = f"已由{owner}领办，可继续{'申请验收' if state == '已领办' else '办理验收'}"
    return view


@router.post("/repair-intakes/{intake_no}/actions", response_model=ActionResult)
def run_repair_intake_action(
    intake_no: str,
    payload: ActionPayload,
    request: Request,
) -> ActionResult:
    """按受理号领办/申请验收/办理验收，班组从请求体或 X-Team 头读取。"""
    from app.services.intake import find_intake, intake_snapshot, run_intake_action
    from app.store import store

    intake = find_intake(intake_no)
    if intake is None:
        return ActionResult(ok=False, message=f"整修受理号 {intake_no} 不存在")
    context = _request_context(request, payload)
    ok, message = run_intake_action(intake, payload.action.strip(), context)
    if ok:
        store.persist()
    view = intake_snapshot(intake_no)
    return ActionResult(ok=ok, message=message, entry=view, intake_no=intake_no)
