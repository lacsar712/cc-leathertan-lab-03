# -*- coding: utf-8 -*-
"""LT-03 / C · 同槽双终端并发改酸碱。

失败复现：两名酸化员并发改同一槽目标酸碱，两笔都落账 → 争用红。
修复目标：
  * 并发改值至多一笔成功，余波整段回撤（幂等/乐观锁）。
  * 争用失败须可重试且不制造双写；主表零涨。
"""
from __future__ import annotations

import concurrent.futures
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("LEATHERTAN_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(ROOT / "frontend"))


def test_two_acid_clerks_concurrent_change_one_wins(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    from seed import seed_data

    seed_data()

    from services import pickles_svc, tan_gate
    from db import connect

    item = pickles_svc.create_item(
        {
            "pickle_no": "PICK-RACE-C",
            "hide_lot": "HIDE-RACE-C",
            "ph": 4.0,
            "status": "升温中",
            "note": "lt03-c fixture",
        },
        "acid-c",
    )
    pickles_svc.open_slot(item["id"], "acid-c")

    with connect() as conn:
        rows_before = conn.execute("SELECT COUNT(*) AS c FROM pickle_bath").fetchone()["c"]

    def clerk(ph, actor):
        try:
            return tan_gate.arbitrate_acid_change(item["id"], ph, f"{actor} 并发改酸", actor)
        except ValueError as e:
            return {"ok": False, "error": str(e)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        a = ex.submit(clerk, 3.2, "acid-c1")
        b = ex.submit(clerk, 2.8, "acid-c2")
        ra, rb = a.result(), b.result()

    oks = [r for r in (ra, rb) if r and r.get("ok")]
    fails = [r for r in (ra, rb) if not (r and r.get("ok"))]
    assert len(oks) == 1, f"双终端并发改酸至多一笔成功，实得 {len(oks)}"
    assert len(fails) == 1
    assert "争用" in str(fails[0].get("error") or ""), "争用失败须显式报错"

    # 失败方余波整段回撤：账册仅一笔、锁主档不漂、跑态不断。
    with connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM ph_change_ledger WHERE pickle_id=? AND committed=1",
            (item["id"],),
        ).fetchone()["c"]
        rows = conn.execute("SELECT COUNT(*) AS c FROM pickle_bath").fetchone()["c"]
    assert n == 1, "并发改酸至多一笔落账"
    assert rows == rows_before, "并发改酸主表零涨"

    detail = pickles_svc.get_detail(item["id"])
    assert detail["item"]["ph"] == pytest.approx(4.0), "主档不许被争用漂移"
    assert detail["item"]["status"] in pickles_svc.RUNNING_STATES
    assert detail["health"] in {"running-locked", "locked"}

    # 争用度读数可在编排中看见（红/失败计数）。
    pb = pickles_svc.page_bundle()
    assert pb["ph_lock"]["contention"] >= 1
