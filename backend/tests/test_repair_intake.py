"""整修受理链路测试：隐患确认、回执重投、班组资格、重启恢复。

这些用例直接走服务层，确保：
- 一处隐患的同次确认只对应一项有效整修；
- 保养班组领办后，重复确认/其他班组重投都不能变更领办人；
- 受理号持久化，重启后仍可按号找回领办与验收进度。
"""
from __future__ import annotations

import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NORTH_FENCE_ID = 9  # 厂区北侧道路 / 北侧护栏


def _fresh_store():
    # 领域服务在 import 时绑定了同一个 store 单例；直接重置它，避免 reload 产生第二个实例。
    from app.services import intake as intake_service

    store = intake_service.store
    store.reset()
    store._disk_enabled = False
    return store


def _confirm(store, safety_id=NORTH_FENCE_ID, team="保养甲班", confirmation="QR-N-001"):
    from app.services import service_for

    svc = service_for("safety_check")
    context = {"team": team, "confirmation_id": confirmation}
    return svc.run_action(safety_id, "确认隐患", context)


def _intakes(store):
    return store.rows("repair_intake")


def test_one_confirmation_creates_one_effective_intake():
    store = _fresh_store()
    entry, message = _confirm(store)
    assert entry is not None
    assert entry["status"] == "已确认"
    assert entry["整修受理号"].startswith("ZX-")
    assert len(_intakes(store)) == 1
    maintain_ids = [row["id"] for row in store.rows("maintain_record") if row.get("整修受理号") == entry["整修受理号"]]
    assert len(maintain_ids) == 1


def test_repeat_confirmation_reuses_intake_without_changing_owner():
    store = _fresh_store()
    entry, _ = _confirm(store)
    intake_no = entry["整修受理号"]

    from app.services import service_for

    safety = service_for("safety_check")
    safety.run_action(NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})

    # 首次回执丢失，同一确认重投：不能新增整修，也不能变更领办人。
    entry2, message2 = _confirm(store, team="保养乙班", confirmation="QR-N-001")
    assert entry2["整修受理号"] == intake_no
    assert entry2["领办班组"] == "保养甲班"
    assert len(_intakes(store)) == 1

    intake = next(row for row in _intakes(store) if row["整修受理号"] == intake_no)
    assert intake["领办班组"] == "保养甲班"

    # 乙班按受理号重投领办也不行：返回检查单用于展示，但动作被拒绝。
    entry3, message = safety.run_action(
        NORTH_FENCE_ID, "领办整修", {"team": "保养乙班", "intake_no": intake_no})
    assert entry3 is not None
    assert "保养甲班" in message
    assert intake["领办班组"] == "保养甲班"


def test_other_team_cannot_take_over_via_intake_endpoint():
    store = _fresh_store()
    entry, _ = _confirm(store)
    intake_no = entry["整修受理号"]

    from app.services import service_for

    safety = service_for("safety_check")
    safety.run_action(NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})

    from app.services.intake import find_intake, run_intake_action

    intake = find_intake(intake_no)
    ok, message = run_intake_action(intake, "领办整修", {"team": "保养乙班"})
    assert ok is False
    assert "保养甲班" in message
    assert intake["领办班组"] == "保养甲班"


def test_owner_can_apply_for_and_finish_acceptance_other_team_cannot():
    store = _fresh_store()
    entry, _ = _confirm(store)
    intake_no = entry["整修受理号"]

    from app.services import service_for
    from app.services.intake import find_intake, run_intake_action

    safety = service_for("safety_check")
    safety.run_action(NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})
    intake = find_intake(intake_no)

    ok, message = run_intake_action(intake, "申请验收", {"team": "保养乙班"})
    assert ok is False
    assert "不具资格" in message

    ok, message = run_intake_action(intake, "申请验收", {"team": "保养甲班"})
    assert ok is True
    assert intake["整修状态"] == "待验收"

    ok, message = run_intake_action(intake, "办理验收", {"team": "保养乙班"})
    assert ok is False
    assert intake["整修状态"] == "待验收"

    ok, message = run_intake_action(intake, "办理验收", {"team": "保养甲班"})
    assert ok is True
    assert intake["整修状态"] == "已验收"
    assert intake["验收人"] == "保养甲班"


def test_intake_survives_restart(tmp_path):
    store_path = tmp_path / "store.json"
    store = _fresh_store()
    store._path = store_path
    store._disk_enabled = True

    entry, _ = _confirm(store)
    intake_no = entry["整修受理号"]

    from app.services import service_for
    from app.services.intake import find_intake, run_intake_action

    service_for("safety_check").run_action(
        NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})
    run_intake_action(find_intake(intake_no), "申请验收", {"team": "保养甲班"})
    store.persist()

    # 模拟进程重启：新建 Store 实例，按磁盘文件恢复。
    from app.store import Store as DiskStore
    restarted = DiskStore(store_path)
    restarted_intake = next(
        row for row in restarted.rows("repair_intake") if row["整修受理号"] == intake_no)
    assert restarted_intake["领办班组"] == "保养甲班"
    assert restarted_intake["整修状态"] == "待验收"
    assert restarted_intake["验收状态"] == "待验收"

    maintain = next(
        row for row in restarted.rows("maintain_record") if row.get("整修受理号") == intake_no)
    assert maintain["领办班组"] == "保养甲班"

    # 恢复后的仓库仍能按受理号办理验收。
    from app.services import intake as intake_service

    original_store = intake_service.store
    intake_service.store = restarted
    try:
        ok, message = intake_service.run_intake_action(
            restarted_intake, "办理验收", {"team": "保养甲班"})
        assert ok is True
        assert restarted_intake["整修状态"] == "已验收"
    finally:
        intake_service.store = original_store


def test_restart_rejects_other_team(tmp_path):
    store_path = tmp_path / "store.json"
    store = _fresh_store()
    store._path = store_path
    store._disk_enabled = True

    entry, _ = _confirm(store)
    intake_no = entry["整修受理号"]
    from app.services import service_for

    service_for("safety_check").run_action(
        NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})
    store.persist()

    from app.store import Store as DiskStore
    restarted = DiskStore(store_path)
    restarted_intake = next(
        row for row in restarted.rows("repair_intake") if row["整修受理号"] == intake_no)
    assert restarted_intake["领办班组"] == "保养甲班"

    from app.services import intake as intake_service

    original_store = intake_service.store
    intake_service.store = restarted
    try:
        ok, message = intake_service.run_intake_action(
            restarted_intake, "申请验收", {"team": "保养乙班"})
        assert ok is False
        assert "不具资格" in message
    finally:
        intake_service.store = original_store


def test_safety_acceptance_action_marks_hazard_cleared():
    store = _fresh_store()
    entry, _ = _confirm(store)
    intake_no = entry["整修受理号"]

    from app.services import service_for

    safety = service_for("safety_check")
    safety.run_action(NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})
    safety.run_action(NORTH_FENCE_ID, "申请验收", {"team": "保养甲班", "intake_no": intake_no})
    entry, message = safety.run_action(
        NORTH_FENCE_ID, "办理验收", {"team": "保养甲班", "intake_no": intake_no})
    assert entry is not None
    assert entry["status"] == "已消除"
    assert entry["整修受理号"] == intake_no


def test_lost_first_receipt_then_restart_keeps_owner_and_acceptance(tmp_path):
    """完整场景：甲班领办 → 首次回执未送达时重启 → 同一次确认重投 → 甲班继续验收。"""
    store_path = tmp_path / "store.json"
    store = _fresh_store()
    store._path = store_path
    store._disk_enabled = True

    entry, _ = _confirm(store, team="保养甲班", confirmation="QR-NORTH-01")
    intake_no = entry["整修受理号"]

    from app.services import service_for
    from app.services.intake import find_intake, run_intake_action

    # 甲班在保养记录中领办。
    safety = service_for("safety_check")
    entry, message = safety.run_action(
        NORTH_FENCE_ID, "领办整修", {"team": "保养甲班", "intake_no": intake_no})
    assert entry is not None
    assert find_intake(intake_no)["领办班组"] == "保养甲班"

    # 首次确认响应尚未送达，服务重启：内存状态全部丢失，只剩磁盘。
    from app.store import Store as DiskStore
    restarted = DiskStore(store_path)
    restarted_intake = next(
        row for row in restarted.rows("repair_intake") if row["整修受理号"] == intake_no)
    assert restarted_intake["领办班组"] == "保养甲班"

    original_store = find_intake.__globals__["store"]
    import app.services.intake as intake_service
    intake_service.store = restarted
    try:
        # 同一次确认重投：沿用原受理号，领办人不变。
        restarted_safety = service_for("safety_check")
        # safety 服务与 base 共享 store 单例，这里直接复用重启后的数据验证数据流。
        from app.services.data_flow import run_all_flows_for_module

        restarted_entry = restarted.find("safety_check", NORTH_FENCE_ID)
        run_all_flows_for_module(
            "safety_check", restarted_entry,
            {"team": "保养乙班", "confirmation_id": "QR-NORTH-01"})
        assert restarted_entry["整修受理号"] == intake_no
        assert len(restarted.rows("repair_intake")) == 1
        assert restarted_intake["领办班组"] == "保养甲班"

        # 甲班按受理号继续申请并办理验收；乙班不具资格。
        ok, _ = intake_service.run_intake_action(
            restarted_intake, "申请验收", {"team": "保养乙班"})
        assert ok is False
        ok, _ = intake_service.run_intake_action(
            restarted_intake, "申请验收", {"team": "保养甲班"})
        assert ok is True
        ok, _ = intake_service.run_intake_action(
            restarted_intake, "办理验收", {"team": "保养甲班"})
        assert ok is True
        assert restarted_intake["整修状态"] == "已验收"
        maintain = next(
            row for row in restarted.rows("maintain_record")
            if row.get("整修受理号") == intake_no)
        assert maintain["整修状态"] == "已验收"
        assert maintain["验收人"] == "保养甲班"
        restarted.persist()
    finally:
        intake_service.store = original_store
