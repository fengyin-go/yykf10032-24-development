"""整修受理台账：把「安全检查确认隐患」和「保养记录领办/验收」串成可恢复的受理链路。

设计要点：
- 一处隐患的每一次确认生成一个整修受理号，并落一条 `repair_intake` 台账；
- 同一检查单 + 同一确认流水号（或仍有有效整修）重复提交确认时，复用原受理号，
  不新增整修，也不改动领办班组；
- 领办、申请验收、验收都要求班组身份，只有领办班组能继续办理，其他班组只能查看；
- 所有受理结果随 store 一起持久化，服务重启后可按受理号恢复。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

INTAKE_MODULE = "repair_intake"

TERMINAL_INTAKE_STATES = {"已验收", "已作废"}

# 动作别名：页面、接口和自动化脚本的叫法可能略有差异，统一归一到三类业务动作。
TAKE_UP_ACTIONS = {"领办整修", "领办", "受理整修", "接单整修", "领取整修"}
APPLY_ACCEPT_ACTIONS = {"申请验收", "提交验收", "报验", "申请整修验收"}
ACCEPT_ACTIONS = {"验收整改", "验收整修", "确认验收", "验收", "办理验收", "整修验收"}
INTAKE_ACTIONS = TAKE_UP_ACTIONS | APPLY_ACCEPT_ACTIONS | ACCEPT_ACTIONS

_TEAM_CONTEXT_KEYS = (
    "team", "班组", "领办班组", "操作班组", "值班班组", "operator", "actor",
    "worker", "user", "人员", "班组名称",
)
_TEAM_HEADER_KEYS = (
    "x-team", "x-operator", "x-worker", "x-user", "x-banzu", "x-班组",
)
_CONFIRM_CONTEXT_KEYS = (
    "confirmation_id", "confirm_id", "confirmationId", "receipt_id",
    "确认流水号", "回执号", "回执编号",
)
_CONFIRM_HEADER_KEYS = (
    "x-confirmation-id", "x-confirm-id", "x-receipt-id", "x-idempotency-key",
    "x-确认流水号",
)
_INTAKE_CONTEXT_KEYS = (
    "intake_no", "intakeNo", "intake", "intake_id", "受理号", "整修受理号",
)
_INTAKE_HEADER_KEYS = ("x-intake-no", "x-intake", "x-受理号", "x-整修受理号")


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _context_map(context: dict[str, Any] | None) -> dict[str, Any]:
    return context or {}


def context_value(context: dict[str, Any] | None, keys: tuple[str, ...]) -> str:
    values = _context_map(context)
    for key in keys:
        value = values.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def team_from_context(context: dict[str, Any] | None) -> str:
    """从请求体或请求头中识别当前班组；页面和脚本都可以传。"""
    values = _context_map(context)
    team = context_value(context, _TEAM_CONTEXT_KEYS)
    if team:
        return team
    headers = values.get("_headers")
    if isinstance(headers, dict):
        for key in _TEAM_HEADER_KEYS:
            value = headers.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _header_value(context: dict[str, Any] | None, keys: tuple[str, ...]) -> str:
    headers = _context_map(context).get("_headers")
    if not isinstance(headers, dict):
        return ""
    for key in keys:
        value = headers.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def confirmation_from_context(context: dict[str, Any] | None) -> str:
    return (
        context_value(context, _CONFIRM_CONTEXT_KEYS)
        or _header_value(context, _CONFIRM_HEADER_KEYS)
    )


def intake_no_from_context(context: dict[str, Any] | None) -> str:
    return (
        context_value(context, _INTAKE_CONTEXT_KEYS)
        or _header_value(context, _INTAKE_HEADER_KEYS)
    )


def intake_rows() -> list[dict[str, Any]]:
    return store.rows(INTAKE_MODULE)


def find_intake(intake_no: str) -> dict[str, Any] | None:
    intake_no = str(intake_no or "").strip()
    if not intake_no:
        return None
    for row in intake_rows():
        if str(row.get("整修受理号", "")) == intake_no:
            return row
    return None


def find_maintain_by_intake(intake_no: str) -> dict[str, Any] | None:
    intake_no = str(intake_no or "").strip()
    if not intake_no:
        return None
    for row in store.rows("maintain_record"):
        if str(row.get("整修受理号", "")) == intake_no:
            return row
    return None


def find_intake_for_safety(
    safety_id: int,
    confirmation_id: str = "",
) -> dict[str, Any] | None:
    """查找某检查单已经受理的整修。

    优先返回同一确认流水号对应的受理（即使已经验收完）；没有匹配流水号时，
    返回仍未结束的有效整修，避免同一处隐患被重复生成整修任务。
    """
    candidates = [
        row for row in intake_rows()
        if int(row.get("来源检查单", 0) or 0) == int(safety_id)
    ]
    if not candidates:
        return None
    if confirmation_id:
        for row in reversed(candidates):
            if str(row.get("确认流水号", "")) == confirmation_id:
                return row
    for row in reversed(candidates):
        if str(row.get("整修状态", row.get("status", ""))) not in TERMINAL_INTAKE_STATES:
            return row
    return None


def next_intake_no() -> tuple[int, str]:
    rows = intake_rows()
    next_id = max((int(row.get("id", 0) or 0) for row in rows), default=0) + 1
    return next_id, f"ZX-{datetime.now().strftime('%Y%m%d')}-{next_id:04d}"


def _sync_safety_mirror(safety_entry: dict[str, Any], intake: dict[str, Any]) -> None:
    """把受理结果同步回安全检查单，方便检查人员按原单看到同一受理号。"""
    safety_entry["整修受理号"] = intake.get("整修受理号", "")
    safety_entry["整修状态"] = intake.get("整修状态", "")
    safety_entry["验收状态"] = intake.get("验收状态", "")
    if intake.get("指派班组"):
        safety_entry["指派班组"] = intake["指派班组"]
    if intake.get("领办班组"):
        safety_entry["领办班组"] = intake["领办班组"]
    safety_entry["确认流水号"] = intake.get("确认流水号", safety_entry.get("确认流水号", ""))
    safety_entry["确认时间"] = intake.get("确认时间", safety_entry.get("确认时间", ""))
    if intake.get("整修状态") == "已验收":
        # 回执重投不能把已经验收消除的隐患退回已确认。
        safety_entry["status"] = "已消除"
        safety_entry["pending"] = False
        safety_entry["abnormal"] = False


def ensure_repair_intake(
    safety_entry: dict[str, Any],
    *,
    team: str = "",
    confirmation_id: str = "",
    reference_time: str | None = None,
) -> tuple[dict[str, Any], bool, str]:
    """确保隐患确认对应一条整修受理。

    返回 (受理台账, 是否新建, 说明)。重复确认返回原受理，不改变领办人。
    """
    with store.lock:
        return _ensure_repair_intake_locked(
            safety_entry, team=team, confirmation_id=confirmation_id,
            reference_time=reference_time,
        )


def _ensure_repair_intake_locked(
    safety_entry: dict[str, Any],
    *,
    team: str,
    confirmation_id: str,
    reference_time: str | None,
) -> tuple[dict[str, Any], bool, str]:
    safety_id = int(safety_entry.get("id", 0) or 0)
    confirmation_id = str(confirmation_id or safety_entry.get("确认流水号", "")).strip()

    existing = find_intake_for_safety(safety_id, confirmation_id)
    if existing is not None:
        # 首次确认可以补充指派班组；已经领办后任何重复确认都不能改动领办人。
        if team and not existing.get("指派班组") and not existing.get("领办班组"):
            existing["指派班组"] = team
            maintain = find_maintain_by_intake(str(existing.get("整修受理号", "")))
            if maintain is not None:
                maintain["指派班组"] = team
        _sync_safety_mirror(safety_entry, existing)
        owner = str(existing.get("领办班组", "")).strip()
        if owner:
            message = (
                f"该隐患已受理，沿用整修受理号 {existing.get('整修受理号')}"
                f"（{owner}已领办），本次确认未变更受理结果"
            )
        else:
            message = f"该隐患已受理，沿用整修受理号 {existing.get('整修受理号')}，未重复生成整修"
        return existing, False, message

    now = reference_time or _now_text()
    maintain_rows = store.rows("maintain_record")
    maintain_id = max((int(row.get("id", 0) or 0) for row in maintain_rows), default=0) + 1
    intake_id, intake_no = next_intake_no()
    deadline = str(safety_entry.get("整改期限", "") or "")

    maintain_entry: dict[str, Any] = {
        "id": maintain_id,
        "设备编号": str(safety_entry.get("检查区域", "未知区域")),
        "保养类型": "隐患整修",
        "保养内容": f"安全检查隐患整改：{safety_entry.get('隐患描述', '')}",
        "计划日期": today_text(),
        "完成日期": "",
        "保养人员": str(safety_entry.get("检查人员", "待分配")),
        "保养状态": "待执行",
        "备注说明": f"由安全检查 {safety_id} 隐患确认后自动生成整修任务，受理号 {intake_no}",
        "status": "待确认",
        "pending": True,
        "abnormal": True,
        "整修受理号": intake_no,
        "来源检查单": safety_id,
        "指派班组": team,
        "领办班组": "",
        "领办时间": "",
        "整修状态": "待领办",
        "验收状态": "未验收",
        "验收时间": "",
        "验收人": "",
        "整改期限": deadline,
    }
    maintain_rows.append(maintain_entry)

    intake_entry: dict[str, Any] = {
        "id": intake_id,
        "整修受理号": intake_no,
        "来源检查单": safety_id,
        "确认流水号": confirmation_id or f"QR-{safety_id}-{intake_id:04d}",
        "检查区域": str(safety_entry.get("检查区域", "")),
        "检查项目": str(safety_entry.get("检查项目", "")),
        "隐患描述": str(safety_entry.get("隐患描述", "")),
        "指派班组": team,
        "领办班组": "",
        "领办时间": "",
        "整修状态": "待领办",
        "验收状态": "未验收",
        "验收时间": "",
        "验收人": "",
        "保养单号": maintain_id,
        "确认时间": now,
        "status": "待领办",
        "pending": True,
        "abnormal": True,
        "备注说明": f"安全检查 {safety_id} 隐患确认受理",
    }
    intake_rows().append(intake_entry)

    safety_entry["整修受理号"] = intake_no
    safety_entry["确认流水号"] = intake_entry["确认流水号"]
    safety_entry["确认时间"] = now
    safety_entry["整修状态"] = "待领办"
    safety_entry["验收状态"] = "未验收"
    if team:
        safety_entry["指派班组"] = team

    store.persist()
    return intake_entry, True, f"已受理隐患整修，整修受理号 {intake_no}"


def _update_rows(
    intake: dict[str, Any],
    maintain: dict[str, Any] | None,
    **values: Any,
) -> None:
    for key, value in values.items():
        intake[key] = value
        if maintain is not None:
            maintain[key] = value


def take_up(intake: dict[str, Any], team: str) -> tuple[bool, str]:
    intake_no = str(intake.get("整修受理号", ""))
    state = str(intake.get("整修状态", intake.get("status", "")))
    if state == "已验收":
        return False, f"整修 {intake_no} 已完成验收，无需再次领办"
    assigned = str(intake.get("指派班组", "")).strip()
    # 未显式声明身份时按指派班组办理；显式传入的其他班组仍会被拒绝。
    team = team or assigned
    if not team:
        return False, f"领办整修 {intake_no} 需要提供班组身份"
    if assigned and assigned != team:
        return False, f"整修 {intake_no} 已指派给{assigned}，{team}不能领办"
    owner = str(intake.get("领办班组", "")).strip()
    if owner and owner != team:
        return False, (
            f"整修 {intake_no} 已由{owner}领办，{team}不能抢占或变更领办人"
        )
    if owner == team:
        return True, f"{team}已领办整修 {intake_no}，可继续申请验收"
    maintain = find_maintain_by_intake(intake_no)
    now = _now_text()
    _update_rows(
        intake, maintain,
        **{
            "指派班组": assigned or team,
            "领办班组": team,
            "领办时间": now,
            "整修状态": "已领办",
            "保养状态": "整改中",
            "status": "待确认",
            "pending": True,
        },
    )
    if maintain is not None:
        maintain["保养人员"] = team
        maintain["status"] = "待确认"
    store.persist()
    return True, f"{team}已领办整修 {intake_no}"


def _team_qualification(
    intake: dict[str, Any], team: str, verb: str,
) -> tuple[bool, str]:
    intake_no = str(intake.get("整修受理号", ""))
    owner = str(intake.get("领办班组", "")).strip()
    # 未显式声明身份时按领办班组办理，显式传入的其他班组仍然不具资格。
    team = team or owner
    if not team:
        return False, f"{verb}整修 {intake_no} 需要提供班组身份"
    if not owner:
        return False, f"整修 {intake_no} 尚未领办，不能{verb}"
    if owner != team:
        return False, f"{team}不是整修 {intake_no} 的领办班组，不具资格{verb}"
    return True, ""


def apply_acceptance(intake: dict[str, Any], team: str) -> tuple[bool, str]:
    intake_no = str(intake.get("整修受理号", ""))
    if str(intake.get("验收状态", "")) == "已验收":
        return True, f"整修 {intake_no} 已完成验收"
    if str(intake.get("验收状态", "")) == "待验收":
        owner = str(intake.get("领办班组", "")).strip()
        if team and owner and team != owner:
            return False, f"{team}不是整修 {intake_no} 的领办班组，不具资格办理验收"
        return True, f"整修 {intake_no} 已在验收队列，等待办理验收"
    allowed, message = _team_qualification(intake, team, "申请验收")
    if not allowed:
        return False, message
    maintain = find_maintain_by_intake(intake_no)
    _update_rows(
        intake, maintain,
        **{
            "整修状态": "待验收",
            "验收状态": "待验收",
            "status": "待验收",
            "pending": True,
        },
    )
    if maintain is not None:
        maintain["保养状态"] = "待验收"
        maintain["status"] = "待确认"
    store.persist()
    return True, f"{team}已为整修 {intake_no} 申请验收，等待办理验收"


def accept_repair(intake: dict[str, Any], team: str) -> tuple[bool, str]:
    intake_no = str(intake.get("整修受理号", ""))
    if str(intake.get("整修状态", "")) == "已验收":
        return True, f"整修 {intake_no} 已由{intake.get('验收人') or team}完成验收"
    allowed, message = _team_qualification(intake, team, "办理验收")
    if not allowed:
        return False, message
    maintain = find_maintain_by_intake(intake_no)
    now = _now_text()
    _update_rows(
        intake, maintain,
        **{
            "整修状态": "已验收",
            "验收状态": "已验收",
            "验收时间": now,
            "验收人": team,
            "status": "已验收",
            "pending": False,
        },
    )
    if maintain is not None:
        maintain["保养状态"] = "已完成"
        maintain["完成日期"] = today_text()
        maintain["status"] = "已确认"
        maintain["pending"] = False
    _sync_owner_back_to_safety(intake)
    store.persist()
    return True, f"{team}已完成整修 {intake_no} 的验收"


def _sync_owner_back_to_safety(intake: dict[str, Any]) -> None:
    safety_id = int(intake.get("来源检查单", 0) or 0)
    safety = store.find("safety_check", safety_id)
    if safety is None:
        return
    safety["整修受理号"] = intake.get("整修受理号", "")
    safety["整修状态"] = intake.get("整修状态", "")
    safety["验收状态"] = intake.get("验收状态", "")
    if intake.get("领办班组"):
        safety["领办班组"] = intake["领办班组"]
    if intake.get("整修状态") == "已验收":
        safety["status"] = "已消除"
        safety["pending"] = False
        safety["abnormal"] = False


def run_intake_action(
    intake: dict[str, Any], action: str, context: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    team = team_from_context(context)
    with store.lock:
        if action in TAKE_UP_ACTIONS:
            return take_up(intake, team)
        if action in APPLY_ACCEPT_ACTIONS:
            return apply_acceptance(intake, team)
        if action in ACCEPT_ACTIONS:
            return accept_repair(intake, team)
    return False, f"动作「{action}」不属于整修受理可执行范围"


def intake_snapshot(intake_no: str) -> dict[str, Any] | None:
    """按受理号返回受理台账与保养单合并后的视图。"""
    intake = find_intake(intake_no)
    if intake is None:
        return None
    maintain = find_maintain_by_intake(intake_no) or {}
    view: dict[str, Any] = dict(intake)
    for key, value in maintain.items():
        view.setdefault(key, value)
    view["整修受理号"] = intake.get("整修受理号")
    view["保养单id"] = maintain.get("id")
    view["受理台账id"] = intake.get("id")
    return view
