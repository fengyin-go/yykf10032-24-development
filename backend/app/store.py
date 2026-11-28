"""内存数据仓库：带磁盘持久化的可恢复存储。

- 进程启动时若存在持久化文件，优先加载，保证服务重启后整修受理号、领办班组、
  验收进度等业务结果不丢失；
- 每次写操作后由路由层调用 `persist()` 落盘（临时文件 + 原子替换，避免半截文件）；
- 测试进程默认只使用种子数据，避免上一轮运行留下的文件污染用例；显式设置
  `APP_STORE_PATH` 时仍然读写该文件，便于验证「重启后恢复」。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from app.seed import SEED_ROWS

DEFAULT_STORE_PATH = Path(__file__).resolve().parent.parent / "var" / "store.json"

# 整修受理台账是安全检查/保养记录之间的内部台账，不作为独立业务模块展示。
INTERNAL_MODULES = {"repair_intake"}


def _running_under_pytest() -> bool:
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def _seed_tables() -> dict[str, list[dict[str, Any]]]:
    return {name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()}


class Store:
    def __init__(self, path: str | Path | None = None, *, load_from_disk: bool | None = None) -> None:
        configured_path = os.environ.get("APP_STORE_PATH")
        self._path = Path(path) if path is not None else (
            Path(configured_path) if configured_path else DEFAULT_STORE_PATH
        )
        disabled = os.environ.get("APP_STORE_DISABLE", "").lower() in {"1", "true", "yes"}
        explicit_path = path is not None or bool(configured_path)
        # 显式指定路径的调用方总是按文件恢复；默认仓库只在非测试进程里读写磁盘。
        if load_from_disk is None:
            load_from_disk = not disabled and (explicit_path or not _running_under_pytest())
        self._disk_enabled = not disabled and (explicit_path or not _running_under_pytest())
        self._lock = threading.RLock()

        loaded = self._read() if load_from_disk else None
        self._tables: dict[str, list[dict[str, Any]]] = loaded if loaded is not None else _seed_tables()

    # ---- 路径与并发锁 ----
    @property
    def path(self) -> Path:
        return self._path

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def _read(self) -> dict[str, list[dict[str, Any]]] | None:
        if not self._path.is_file():
            return None
        try:
            with self._path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        tables: dict[str, list[dict[str, Any]]] = {}
        for name, rows in payload.items():
            if isinstance(rows, list):
                tables[str(name)] = [dict(row) for row in rows if isinstance(row, dict)]
        return tables or None

    def persist(self) -> None:
        """把当前数据原子写入磁盘；未启用持久化时是空操作。"""
        if not self._disk_enabled:
            return
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            serialized = json.dumps(self._tables, ensure_ascii=False)
            descriptor, temp_name = tempfile.mkstemp(
                prefix=f".{self._path.name}.", suffix=".tmp", dir=str(self._path.parent))
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(serialized)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, self._path)
            except BaseException:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise

    def reload_from_disk(self) -> bool:
        """从磁盘重新读取；文件不存在时返回 False。"""
        loaded = self._read()
        if loaded is None:
            return False
        with self._lock:
            self._tables = loaded
        return True

    def reset(self) -> None:
        """恢复种子数据（主要给测试和本地调试使用）。"""
        with self._lock:
            self._tables = _seed_tables()

    # ---- 表读写 ----
    def module_names(self) -> list[str]:
        return sorted(name for name in self._tables if name not in INTERNAL_MODULES)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
