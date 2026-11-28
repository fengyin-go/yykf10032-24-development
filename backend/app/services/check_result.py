"""巡检记录领域服务：审核通过后触发跨模块数据流，异常时自动创建故障上报。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module


class CheckResultService(BaseModuleService):
    MODULE = "check_result"
    ENTITY = "巡检记录"
    OPERATION_TERM = "审核结果"
    LIST_FIELDS = ["关联任务", "巡检项目", "检查结果", "异常描述", "检查时间", "检查人员", "现场照片", "备注说明"]
    REQUIRED_FIELDS = ["关联任务", "巡检项目", "检查结果"]
    STATUS_ORDER = ["草稿", "待审核", "审核通过", "已整改"]
    ACTION_RULES = {"审核结果": "审核通过", "退回重检": "草稿", "发起整修": "已整改"}
    NEGATIVE_ACTIONS = ["发起整修"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action, context)
        if entry is not None and action == "审核结果":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
