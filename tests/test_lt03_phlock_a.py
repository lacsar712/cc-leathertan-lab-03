# -*- coding: utf-8 -*-
"""LT-03 / A · 跑态酸槽主档酸碱度锁死。

失败复现（甲）：主档酸碱度已被偷改漂移，槽面仍显示跑态（假绿）。
修复目标：
  * 跑态槽位主档 ph 不许漂移；直接改主档写口必须被锁并落缘由到浸酸卡。
  * 改酸只写切流账册 + 影子酸切片，主表零涨、跑态不断。
  * 主档被旁路改写后，详情卡必须挂红（drift），不得继续示为干净跑态。
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("LEATHERTAN_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(ROOT / "frontend"))


def test_running_pickle_ph_locked_zero_drift(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from seed import seed_data

    seed_data()

    from services import pickles_svc
    from db import connect

    item = pickles_svc.create_item(
        {
            "pickle_no": "PICK-LOCK-A",
            "hide_lot": "HIDE-LOCK-A",
            "ph": 4.0,
            "status": "升温中",
            "note": "lt03-a fixture",
        },
        "acid-a",
    )

    # 假绿 1：跑态槽位没有锁写/漂移读数可查。
    pb = pickles_svc.page_bundle()
    assert "ph_lock" in pb, "浸酸编排必须暴露 ph_lock 读数"
    assert pb["ph_lock"]["running"] >= 1, "跑态槽位应计入 ph_lock.running"

    # 开槽定格：开槽时把 ph 钉成定格酸，状态保持跑态。
    card = pickles_svc.open_slot(item["id"], "acid-a")
    assert card["frozen_ph"] == pytest.approx(4.0)
    assert card["item"]["status"] in pickles_svc.RUNNING_STATES
    assert card["health"] in {"running-locked", "locked"}

    # 直接改主档酸碱度必须被锁，主档零漂。
    with pytest.raises(ValueError) as ei:
        pickles_svc.update_ph(item["id"], 3.2, "acid-a", reason="升温途中偷改目标酸")
    assert "锁" in str(ei.value)

    locked = pickles_svc.get_detail(item["id"])
    assert locked["item"]["ph"] == pytest.approx(4.0), "跑态主档 ph 不许漂移"
    assert locked["item"]["status"] in pickles_svc.RUNNING_STATES, "跑态不许被写断"
    assert locked["locked"] is True
    assert "锁" in str(locked.get("lock_reason") or ""), "锁写缘由必须落浸酸卡"

    # 改酸心愿只进切流账册 + 影子酸切片；主表零涨、主档恒零变化。
    with connect() as conn:
        rows_before = conn.execute("SELECT COUNT(*) AS c FROM pickle_bath").fetchone()["c"]

    res = pickles_svc.request_ph_change(item["id"], 3.2, "升温途中改目标酸", "acid-a")
    assert res["ok"] is True
    assert res["read_track"] == "shadow-readonly"

    card2 = pickles_svc.get_detail(item["id"])
    assert card2["item"]["ph"] == pytest.approx(4.0), "影子改酸不得漂移主档"
    assert card2["shadow_ph"] == pytest.approx(3.2)
    assert card2["open_change"] is True

    with connect() as conn:
        rows_after = conn.execute("SELECT COUNT(*) AS c FROM pickle_bath").fetchone()["c"]
    assert rows_after == rows_before, "酸碱主表零涨"

    # 失败复现（甲）：旁路把主档改成 3.0，状态仍是跑态；槽面必须挂红而非干净跑态。
    with connect() as conn:
        conn.execute("UPDATE pickle_bath SET ph=? WHERE id=?", (3.0, item["id"]))
        conn.commit()

    drifted = pickles_svc.get_detail(item["id"])
    assert drifted["drift"] is True, "主档酸碱漂移必须被识别"
    assert drifted["health"] == "drift", "已漂槽面不得示为干净跑态"
    assert drifted["item"]["status"] in pickles_svc.RUNNING_STATES
    assert pickles_svc.page_bundle()["ph_lock"]["drift"] >= 1
