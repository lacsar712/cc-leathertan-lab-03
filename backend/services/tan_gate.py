# -*- coding: utf-8 -*-
"""联读门闩 · 皮革鞣制台。"""
from __future__ import annotations
from typing import Any
from db import audit, connect, now_iso


def arbitrate_acid_change(item_id: int, ph: float, reason: str, actor: str) -> dict[str, Any]:
    """同槽双终端并发改酸裁决：BEGIN IMMEDIATE 串行化，至多一笔成功，失败方整段回撤。"""
    value = float(ph)
    conn = connect()
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT s.frozen_ph, s.slot_state, s.commit_token, b.ph, b.status "
            "FROM pickle_slot s JOIN pickle_bath b ON b.id=s.pickle_id WHERE s.pickle_id=?",
            (item_id,),
        ).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            raise ValueError("槽位不存在")
        if row["slot_state"] != "running":
            conn.execute("ROLLBACK")
            raise ValueError("槽位非跑态，不可改酸")
        if row["commit_token"]:
            # 争用输家：写入争用账册（committed=0），余波整段回撤。
            conn.execute(
                "INSERT INTO ph_change_ledger(pickle_id, requested_ph, reason, actor, committed, kind, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (item_id, value, reason, actor, 0, "contention", now_iso()),
            )
            conn.execute("COMMIT")
            raise ValueError("争用：同槽已被改酸，请刷新后重试")
        token = f"{actor}:{now_iso()}"
        conn.execute(
            "UPDATE pickle_slot SET commit_token=? WHERE pickle_id=? AND commit_token IS NULL",
            (token, item_id),
        )
        conn.execute(
            "INSERT INTO ph_change_ledger(pickle_id, requested_ph, reason, actor, committed, kind, commit_token, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (item_id, value, reason, actor, 1, "wish", token, now_iso()),
        )
        conn.execute(
            "INSERT INTO ph_shadow(pickle_id, shadow_ph, track, reason, actor, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (item_id, value, "shadow-readonly", reason, actor, now_iso()),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    audit("pickle_bath", item_id, "ph-arbitrate", f"争用裁决胜出 ph={value} {reason}".strip(), actor)
    return {
        "ok": True,
        "pickle_id": item_id,
        "requested_ph": value,
        "read_track": "shadow-readonly",
        "main_ph": float(row["ph"]),
        "commit_token": token,
        "reason": reason,
    }


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "hides": conn.execute("SELECT * FROM raw_hide ORDER BY id DESC LIMIT 8").fetchall(),
        "limes": conn.execute("SELECT * FROM lime_unhair ORDER BY id DESC LIMIT 8").fetchall(),
        "pickles": conn.execute("SELECT * FROM pickle_bath ORDER BY id DESC LIMIT 8").fetchall(),
        "drums": conn.execute("SELECT * FROM tan_drum ORDER BY id DESC LIMIT 8").fetchall(),
        "neuts": conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT 8").fetchall(),
        "dyes": conn.execute("SELECT * FROM dye_fatliquor ORDER BY id DESC LIMIT 8").fetchall(),
        "dries": conn.execute("SELECT * FROM dry_set ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM tan_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（基线占位，功能题再钉门闩）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试硫", "试排", "试压", "试灰", "试酸", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '皮革鞣制台', "triage": t, "chain": '生皮点收 → 浸灰脱毛 → 软化浸酸 → 鞣制转鼓 → 中和复鞣 → 染色加脂 → 干燥定型 → 出厂鞣制签', "rules": rules_bundle()}
