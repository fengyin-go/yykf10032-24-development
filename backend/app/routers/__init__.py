"""业务路由汇总：固定路径（受理、数据流）先注册，通用资源路由最后兜底。"""
from __future__ import annotations

from app.routers import data_flow, intake, resource

ROUTERS = [intake, data_flow, resource]
