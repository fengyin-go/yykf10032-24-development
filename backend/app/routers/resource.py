"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务，含跨模块数据流管理。"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


def _normalize_header_value(value: str) -> str:
    """HTTP 头按 latin-1 解析；中文班组名用 UTF-8/GBK 发送时在此还原。"""
    try:
        source = value.encode("latin-1")
    except UnicodeEncodeError:
        return value
    for encoding in ("utf-8", "gbk"):
        try:
            decoded = source.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
        if decoded.isprintable():
            return decoded
    return value


def _request_context(request: Request, payload: ActionPayload | None = None) -> dict[str, Any]:
    """把请求体与请求头整理成业务服务可读的上下文（班组、回执号、受理号等）。"""
    headers = {
        key.lower(): _normalize_header_value(value)
        for key, value in request.headers.items()
    }
    context: dict[str, Any] = {
        key: value for key, value in headers.items() if key.startswith("x-")
    }
    context["_headers"] = headers
    if payload is not None:
        if payload.context:
            context.update(payload.context)
        extras = payload.model_extra or {}
        context.update({key: value for key, value in extras.items() if key != "context"})
    for key, value in request.query_params.items():
        context.setdefault(key, value)
    return context


def _intake_no_of(service, entry: dict[str, Any] | None, payload: ActionPayload | None) -> str | None:
    if entry is not None and entry.get("整修受理号"):
        return str(entry.get("整修受理号"))
    values = (payload.context if payload is not None and payload.context else {}) or {}
    extras = (payload.model_extra or {}) if payload is not None else {}
    for source in (values, extras):
        for key in ("intake_no", "intake", "受理号", "整修受理号"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    from app.store import store
    store.persist()
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(
    module: str,
    entry_id: int,
    payload: ActionPayload,
    request: Request,
) -> ActionResult:
    service = require_service(module)
    context = _request_context(request, payload)
    entry, message = service.run_action(entry_id, payload.action.strip(), context)
    if entry is not None:
        from app.store import store
        store.persist()
    return ActionResult(
        ok=entry is not None,
        message=message,
        entry=entry,
        intake_no=_intake_no_of(service, entry, payload),
    )


