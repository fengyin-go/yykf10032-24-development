"""安全检查领域服务：隐患确认后受理整修任务，并保持同一隐患只对应一项有效整修。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module
from app.services.intake import (
    ACCEPT_ACTIONS,
    INTAKE_ACTIONS,
    confirmation_from_context,
    find_intake,
    find_intake_for_safety,
    find_maintain_by_intake,
    intake_no_from_context,
    run_intake_action,
    team_from_context,
)


class SafetyCheckService(BaseModuleService):
    MODULE = "safety_check"
    ENTITY = "检查单"
    OPERATION_TERM = "确认隐患"
    LIST_FIELDS = [
        "检查区域", "检查项目", "检查结果", "隐患描述", "检查日期", "检查人员",
        "整改期限", "整修受理号", "整修状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["检查区域", "检查项目", "检查结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已消除"]
    ACTION_RULES = {"确认隐患": "已确认", "下达整改": "待确认", "验收整改": "已消除"}
    NEGATIVE_ACTIONS = ["下达整改"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action in INTAKE_ACTIONS:
            return self._run_intake_action(entry_id, action, context)

        entry, message = super().run_action(entry_id, action, context)
        if entry is not None and action == "确认隐患":
            # 回执重投：同一确认流水号必须命中同一受理，先按流水号取原受理。
            confirmation = confirmation_from_context(context)
            if confirmation:
                entry["确认流水号"] = confirmation
            downstream = run_all_flows_for_module(self.MODULE, entry, context)
            if downstream:
                intake = find_maintain_by_intake(
                    str((downstream[0] or {}).get("整修受理号", ""))
                )
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
                if intake is not None:
                    message += f"，整修受理号 {intake.get('整修受理号')}"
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

        team = team_from_context(context)
        intake_no = (
            intake_no_from_context(context)
            or str(entry.get("整修受理号", "")).strip()
        )
        intake = None
        if intake_no:
            intake = find_intake(intake_no)
            if intake is not None and int(intake.get("来源检查单", 0) or 0) != entry_id:
                return None, f"整修受理号 {intake_no} 不属于检查单 {entry_id}"
        if intake is None:
            intake = find_intake_for_safety(entry_id, confirmation_from_context(context))
        if intake is None:
            if action in ACCEPT_ACTIONS:
                # 历史检查单没有整修受理台账，保留原先的直接验收流转。
                return super().run_action(entry_id, "验收整改", context)
            return None, f"{self.ENTITY} {entry_id} 尚未受理整修，无法{action}"

        ok, message = run_intake_action(intake, action, context)
        if ok:
            entry = self.get_entry(entry_id)
            if action in ACCEPT_ACTIONS:
                entry, _ = super().run_action(entry_id, "验收整改", context)
        return entry, message
