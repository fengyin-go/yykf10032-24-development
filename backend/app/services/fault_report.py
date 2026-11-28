"""故障上报领域服务：确认故障后自动生成维修派单。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module


class FaultReportService(BaseModuleService):
    MODULE = "fault_report"
    ENTITY = "故障单"
    OPERATION_TERM = "确认故障"
    LIST_FIELDS = ["故障设备", "故障现象", "发现时间", "上报人员", "故障等级", "影响范围", "紧急程度", "备注说明"]
    REQUIRED_FIELDS = ["故障设备", "故障现象", "发现时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已修复"]
    ACTION_RULES = {"确认故障": "已确认", "升级等级": "待确认", "标记修复": "已修复"}
    NEGATIVE_ACTIONS = ["升级等级"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action, context)
        if entry is not None and action == "确认故障":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
