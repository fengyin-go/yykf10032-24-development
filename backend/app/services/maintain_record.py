"""保养记录领域服务：隐患整修的保养单按整修受理号打开、领办和验收。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.intake import (
    INTAKE_ACTIONS,
    find_intake,
    find_maintain_by_intake,
    intake_no_from_context,
    run_intake_action,
)


class MaintainRecordService(BaseModuleService):
    MODULE = "maintain_record"
    ENTITY = "保养单"
    OPERATION_TERM = "确认保养"
    LIST_FIELDS = [
        "设备编号", "保养类型", "保养内容", "计划日期", "完成日期", "保养人员",
        "保养状态", "整修受理号", "整修状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["设备编号", "保养类型", "保养内容"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已过期"]
    ACTION_RULES = {"确认保养": "已确认", "申请延期": "待确认", "标记过期": "已过期"}
    NEGATIVE_ACTIONS = []

    def find_by_intake(self, intake_no: str) -> dict[str, Any] | None:
        return find_maintain_by_intake(intake_no)

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action in INTAKE_ACTIONS:
            return self._run_intake_action(entry_id, action, context)

        entry, message = super().run_action(entry_id, action, context)
        return entry, message

    def _run_intake_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        intake_no = (
            intake_no_from_context(context)
            or str(entry.get("整修受理号", "")).strip()
        )
        intake = find_intake(intake_no) if intake_no else None
        if intake is None:
            return None, f"{self.ENTITY} {entry_id} 未关联整修受理号，无法{action}"
        if int(intake.get("保养单号", 0) or 0) not in (0, entry_id):
            return None, f"整修受理号 {intake_no} 不属于{self.ENTITY} {entry_id}"

        ok, message = run_intake_action(intake, action, context)
        if not ok:
            return None, message
        return self.get_entry(entry_id), message

    def open_by_intake(self, intake_no: str) -> dict[str, Any] | None:
        """按整修受理号打开已领办事项，返回保养单 + 受理进度。"""
        intake = find_intake(intake_no)
        if intake is None:
            return None
        maintain = find_maintain_by_intake(intake_no)
        if maintain is None:
            return None
        view = dict(maintain)
        view.update({
            "整修受理号": intake.get("整修受理号"),
            "来源检查单": intake.get("来源检查单"),
            "确认流水号": intake.get("确认流水号"),
            "指派班组": intake.get("指派班组", ""),
            "领办班组": intake.get("领办班组", ""),
            "领办时间": intake.get("领办时间", ""),
            "整修状态": intake.get("整修状态", ""),
            "验收状态": intake.get("验收状态", ""),
            "验收时间": intake.get("验收时间", ""),
            "验收人": intake.get("验收人", ""),
            "受理台账id": intake.get("id"),
        })
        return view
