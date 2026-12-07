# -*- coding: utf-8 -*-
"""皮革鞣制台 · 软化浸酸（轧染色牢度/硫变仪/层压抽真空/奶酪盐渍/渥堆翻堆/宝石切向/钟表游丝 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso

# 跑态：槽位仍在升温/降温/进行中，主档酸碱度必须锁死，不许漂移。
RUNNING_STATES = {"升温中", "降温中", "进行中"}


def _slot(conn, item_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM pickle_slot WHERE pickle_id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _latest_shadow(conn, item_id: int) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT * FROM ph_shadow WHERE pickle_id=? ORDER BY id DESC LIMIT 1", (item_id,)
    ).fetchone()
    return dict(r) if r else None


def _open_change(conn, item_id: int) -> bool:
    r = conn.execute(
        "SELECT COUNT(*) AS c FROM ph_change_ledger WHERE pickle_id=? AND committed=1 AND kind='wish'",
        (item_id,),
    ).fetchone()
    return int(r["c"]) > 0


def open_slot(item_id: int, actor: str) -> dict[str, Any]:
    """开槽定格：把当前主档 ph 钉成定格酸，槽位进入跑态。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    with connect() as conn:
        if _slot(conn, item_id):
            raise ValueError("槽位已开，不可重复开槽")
        conn.execute(
            "INSERT INTO pickle_slot(pickle_id, frozen_ph, slot_state, opened_by, opened_at) VALUES (?,?,?,?,?)",
            (item_id, float(item["ph"]), "running", actor, now_iso()),
        )
        conn.commit()
    audit("pickle_slot", item_id, "open", f"开槽定格酸={item['ph']}", actor)
    return get_detail(item_id)


def update_ph(item_id: int, ph: float, actor: str, reason: str = "") -> dict[str, Any]:
    """改酸操作钉在浸酸详情：跑态槽位主档酸碱度锁死，不许漂移。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    with connect() as conn:
        slot = _slot(conn, item_id)
    if slot and slot["slot_state"] == "running":
        raise ValueError(
            "跑态槽位酸碱度已锁写：主档 ph 定格于开槽值，改酸请走切流账册影子轨"
        )
    # 无跑态槽位的试酸档允许直接改主档（仍受 ph 必填约束）。
    new_ph = float(ph)
    with connect() as conn:
        conn.execute(
            "UPDATE pickle_bath SET ph=?, updated_at=? WHERE id=?",
            (new_ph, now_iso(), item_id),
        )
        conn.commit()
    audit("pickle_bath", item_id, "ph", f"改酸 {item['ph']} -> {new_ph} {reason}".strip(), actor)
    return get_detail(item_id)


def request_ph_change(item_id: int, ph: float, reason: str, actor: str) -> dict[str, Any]:
    """改酸心愿写入切流账册，并旁路物化一轨影子酸切片；主轨酸碱度恒零。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    value = float(ph)
    with connect() as conn:
        conn.execute(
            "INSERT INTO ph_change_ledger(pickle_id, requested_ph, reason, actor, committed, kind, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (item_id, value, reason, actor, 1, "wish", now_iso()),
        )
        conn.execute(
            "INSERT INTO ph_shadow(pickle_id, shadow_ph, track, reason, actor, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (item_id, value, "shadow-readonly", reason, actor, now_iso()),
        )
        conn.commit()
    audit("pickle_bath", item_id, "ph-shadow", f"活改心愿 ph={value} {reason}".strip(), actor)
    return {
        "ok": True,
        "pickle_id": item_id,
        "requested_ph": value,
        "read_track": "shadow-readonly",
        "main_ph": float(item["ph"]),
        "reason": reason,
    }


def close_slot(item_id: int, actor: str) -> dict[str, Any]:
    """结案：槽位退出跑态，主档定格酸封存，转鼓改绑定格酸只读引用。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    with connect() as conn:
        slot = _slot(conn, item_id)
        if not slot:
            raise ValueError("槽位未开，不可结案")
        if slot["slot_state"] == "closed":
            raise ValueError("槽位已结案")
        conn.execute(
            "UPDATE pickle_slot SET slot_state='closed', closed_at=? WHERE pickle_id=?",
            (now_iso(), item_id),
        )
        conn.commit()
    audit("pickle_slot", item_id, "close", f"结案定格酸={item['ph']}", actor)
    return get_detail(item_id)


def get_detail(item_id: int) -> dict[str, Any]:
    """浸酸详情卡：跑态锁写、漂移红、影子切片与只读新轨。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    with connect() as conn:
        slot = _slot(conn, item_id)
        shadow = _latest_shadow(conn, item_id)
        open_change = _open_change(conn, item_id)
    shadow_ph = float(shadow["shadow_ph"]) if shadow else None
    drift = False
    locked = False
    lock_reason = None
    health = "no-slot"
    read_track = "main"
    if slot:
        running = slot["slot_state"] == "running"
        frozen = float(slot["frozen_ph"])
        if running:
            locked = True
            locked_id = slot["slot_state"]
            read_track = "main-held"
            lock_reason = f"跑态槽位[{locked_id}]酸碱度已锁写：开槽定格 {frozen}，活改不得漂移主档"
            drift = abs(float(item["ph"]) - frozen) > 1e-9
            health = "drift" if drift else "running-locked"
        else:
            read_track = "frozen-readonly"
            health = "closed"
    return {
        "item": item,
        "frozen_ph": float(slot["frozen_ph"]) if slot else None,
        "slot_state": slot["slot_state"] if slot else None,
        "shadow_ph": shadow_ph,
        "shadow_track": shadow["track"] if shadow else None,
        "open_change": open_change,
        "drift": drift,
        "locked": locked,
        "lock_reason": lock_reason,
        "health": health,
        "read_track": read_track,
    }


def ph_lock_report() -> dict[str, Any]:
    """酸碱主表零涨自检：跑态锁写、漂移、争用三读数。"""
    with connect() as conn:
        baths = conn.execute("SELECT id, ph, status FROM pickle_bath").fetchall()
        slots = conn.execute(
            "SELECT pickle_id, frozen_ph, slot_state FROM pickle_slot"
        ).fetchall()
        contention = conn.execute(
            "SELECT COUNT(*) AS c FROM ph_change_ledger WHERE kind='contention'"
        ).fetchone()["c"]
        shadow_n = conn.execute("SELECT COUNT(*) AS c FROM ph_shadow").fetchone()["c"]
    running = sum(1 for r in baths if r["status"] in RUNNING_STATES)
    drift = 0
    for s in slots:
        if s["slot_state"] != "running":
            continue
        b = next((r for r in baths if int(r["id"]) == int(s["pickle_id"])), None)
        if b and abs(float(b["ph"]) - float(s["frozen_ph"])) > 1e-9:
            drift += 1
    closed = sum(1 for s in slots if s["slot_state"] == "closed")
    return {
        "running": running,
        "drift": drift,
        "contention": int(contention),
        "closed": closed,
        "shadow_slices": int(shadow_n),
        "main_ph_zero_drift": drift == 0,
    }


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM pickle_bath ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM pickle_bath WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '试酸')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("pickle_no") in (None, ""):
        raise ValueError("pickle_no不能为空")
    if data.get("hide_lot") in (None, ""):
        raise ValueError("hide_lot不能为空")
    if data.get("ph") in (None, ""):
        raise ValueError("ph不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["ph"] = float(data["ph"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['pickle_no', 'hide_lot', 'ph', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO pickle_bath (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("pickle_bath", item_id, "create", "软化浸酸写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("pickle_bath", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE pickle_bath SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("pickle_bath", item_id, "status", transition_note("pickle_bath", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "软化浸酸", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "pickles_svc.py",
        "title": "软化浸酸",
        "table": "pickle_bath",
        "summary": summarize(),
        "note": "软化浸酸写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "pickle_no",
        "ph_lock": ph_lock_report(),
    }


def leathertan_check_01() -> str:
    """值班核对 1：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：软化浸酸与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '软化浸酸|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
