# -*- coding: utf-8 -*-
"""LT-03 / B · 转鼓等候水线 · 活改酸不得标成可进鼓绿。

失败复现（乙）：转鼓大屏把活改酸标成可进鼓绿。
修复目标：
  * 转鼓只引用开槽定格酸读；活改（切流账册/影子切片）不算进鼓依据。
  * 跑态活参与结案读轨混读必须被判红：不得同轨混读。
  * 结案后转鼓改绑定格酸 read ref；浸灰页不浮现伪造新酸值。
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("LEATHERTAN_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(ROOT / "frontend"))


def test_drum_gate_reads_frozen_acid_only(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from seed import seed_data

    seed_data()

    from services import pickles_svc, drums_svc

    item = pickles_svc.create_item(
        {
            "pickle_no": "PICK-DRUM-B",
            "hide_lot": "HIDE-DRUM-B",
            "ph": 4.0,
            "status": "升温中",
            "note": "lt03-b fixture",
        },
        "acid-b",
    )
    card = pickles_svc.open_slot(item["id"], "acid-b")
    frozen = card["frozen_ph"]
    assert frozen == pytest.approx(4.0)

    # 活改：影子酸切片 3.2，主档不变、跑态不断。
    pickles_svc.request_ph_change(item["id"], 3.2, "等水线途中改目标酸", "acid-b")
    live = pickles_svc.get_detail(item["id"])
    assert live["item"]["status"] in pickles_svc.RUNNING_STATES
    assert live["shadow_ph"] == pytest.approx(3.2)

    # 转鼓画布：活改酸不得标成可进鼓绿。
    board = drums_svc.acid_gate_board()
    assert "rows" in board
    row = next(r for r in board["rows"] if r["pickle_no"] == "PICK-DRUM-B")
    assert row["frozen_ph"] == pytest.approx(4.0)
    assert row["live_shadow_ph"] == pytest.approx(3.2)
    assert row["read_ref"] == f"pickle_bath:{item['id']}"
    assert row["note_track"] == f"pickle_bath:{item['id']}" or "定格" in str(row.get("read_basis") or "")
    assert row["green"] is False, "跑态活改酸不得标成可进鼓绿"
    assert row["health"] == "live-hold", "活改酸应挂在等候水线"
    assert "活改" in str(row["hint"])

    # 结案后转鼓改绑定格酸读引用，活改影子进只读新轨。
    done = pickles_svc.close_slot(item["id"], "acid-b")
    assert done["health"] == "closed"
    assert done["read_track"] == "frozen-readonly"

    board2 = drums_svc.acid_gate_board()
    row2 = next(r for r in board2["rows"] if r["pickle_no"] == "PICK-DRUM-B")
    assert row2["read_ref"] == f"pickle_bath:{item['id']}#frozen"
    assert row2["green"] is True, "结案后转鼓可绑定定格酸读引用进鼓"
    assert row2["health"] == "frozen-bound"

    # 浸灰水线不得浮现伪造新酸值（影子只进只读新轨，不回流浸灰）。
    assert board2["lime_echo"] == [], "浸灰页不得浮现伪造新酸值"
    assert board["lime_echo"] == [], "浸灰页不得浮现伪造新酸值"
