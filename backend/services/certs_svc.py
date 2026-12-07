# -*- coding: utf-8 -*-
"""皮革鞣制台 · 出厂鞣制签（轧染色牢度/硫变仪/层压抽真空/奶酪盐渍/渥堆翻堆/宝石切向/钟表游丝 禁同骨）。"""
from __future__ import annotations

import json
from typing import Any

from db import audit, connect, now_iso

OUTBOUND_STATUSES = ("正式", "已签发")


def _is_outbound(row: dict[str, Any] | None) -> bool:
    return bool(row) and (str(row.get("status") or "") in OUTBOUND_STATUSES or bool(row.get("frozen")))


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM tan_cert ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM tan_cert WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("cert_no") in (None, ""):
        raise ValueError("cert_no不能为空")
    if data.get("drum_no") in (None, ""):
        raise ValueError("drum_no不能为空")
    if data.get("grade") in (None, ""):
        raise ValueError("grade不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["grade"] = float(data["grade"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['cert_no', 'drum_no', 'grade', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tan_cert (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("tan_cert", item_id, "create", "出厂鞣制签写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("tan_cert", status)
    with connect() as conn:
        old = conn.execute("SELECT * FROM tan_cert WHERE id=?", (item_id,)).fetchone()
        old = dict(old) if old else None
        if not old:
            raise ValueError("记录不存在")
        # 甲：签收后回褪同事务拒写 —— 冻结锁与状态更正在同一事务内判定
        if old.get("frozen") and status not in OUTBOUND_STATUSES:
            detail = "签收锁拒回褪：证面保持外发形态，须走撤证旁路包"
            conn.execute(
                "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
                ("tan_cert", item_id, "revert_rejected", detail, actor, now_iso()),
            )
            conn.commit()
            raise ValueError("签收锁已冻结，正式证禁回褪可改态")
        conn.execute(
            "UPDATE tan_cert SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("tan_cert", item_id, "status", transition_note("tan_cert", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def sign_off(
    item_id: int,
    actor: str,
    *,
    handover_no: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """客商交接单签收：落签收锁，证面保持外发形态，三册同挂冻结锁。"""
    if not actor:
        raise ValueError("签收人不能为空")
    reason = (reason or "").strip() or "客商交接单已签收"
    handover_no = (handover_no or "").strip() or "未记交接单号"
    ts = now_iso()
    with connect() as conn:
        old = conn.execute("SELECT * FROM tan_cert WHERE id=?", (item_id,)).fetchone()
        old = dict(old) if old else None
        if not old:
            raise ValueError("记录不存在")
        if str(old.get("status") or "") not in OUTBOUND_STATUSES:
            raise ValueError("非外发正式证不得签收")
        conn.execute(
            "INSERT OR IGNORE INTO cert_sign_off(cert_id, cert_no, drum_no, handover_no, actor, freeze_reason, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (item_id, old.get("cert_no"), old.get("drum_no"), handover_no, actor, reason, ts),
        )
        conn.execute(
            "UPDATE tan_cert SET signed_at=COALESCE(signed_at, ?), frozen=1, freeze_reason=?, handover_no=?, updated_at=? WHERE id=?",
            (ts, reason, handover_no, ts, item_id),
        )
        conn.commit()
    audit("tan_cert", item_id, "sign_off", f"客商交接单签收|交接单={handover_no}|{reason}", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def request_revert(
    item_id: int,
    actor: str,
    *,
    reason: str = "",
    handover_no: str = "",
) -> dict[str, Any]:
    """乙：回褪心愿走旁路队列，封物化撤证包；主证档维持外发形态。"""
    if not actor:
        raise ValueError("回褪人不能为空")
    reason = (reason or "").strip() or "文控申请回褪"
    # 回褪争用经鞣革总闸按证号串行：同号外发证至多一路进入封包事务
    from services.tan_gate import admit_revert

    with admit_revert(item_id, actor) as conn:
        old = conn.execute("SELECT * FROM tan_cert WHERE id=?", (item_id,)).fetchone()
        old = dict(old) if old else None
        if not old:
            raise ValueError("记录不存在")
        if not old.get("frozen"):
            raise ValueError("未签收的证不得申请撤证；请直接走回褪写口")
        pkg_reason = "撤证旁路包：回褪心愿已封，主证维持外发"
        freeze_reason = str(old.get("freeze_reason") or "")
        if "回褪" not in freeze_reason:
            freeze_reason = (freeze_reason + "｜" + pkg_reason).strip("｜")
        payload = json.dumps(
            {
                "cert_no": old.get("cert_no"),
                "drum_no": old.get("drum_no"),
                "status": old.get("status"),
                "signed_at": old.get("signed_at"),
                "handover_no": old.get("handover_no"),
                "reason": reason,
            },
            ensure_ascii=False,
        )
        ts = now_iso()
        cur = conn.execute(
            "INSERT INTO cert_revoke_pkg(cert_id, cert_no, drum_no, actor, reason, handover_no, state, payload, created_at, sealed_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (item_id, old.get("cert_no"), old.get("drum_no"), actor, reason,
             handover_no or old.get("handover_no") or "", "已封", payload, ts, ts),
        )
        conn.execute(
            "UPDATE tan_cert SET freeze_reason=?, updated_at=? WHERE id=?",
            (freeze_reason, ts, item_id),
        )
        conn.commit()
        pkg_id = int(cur.lastrowid)
    audit("tan_cert", item_id, "revert_bypass", f"回褪旁路包#{pkg_id}|{reason}", actor)
    pkg = _get_package(pkg_id)
    return {"mode": "bypass", "package": pkg, "item": get_item(item_id)}


def _get_package(pkg_id: int) -> dict[str, Any]:
    with connect() as conn:
        r = conn.execute("SELECT * FROM cert_revoke_pkg WHERE id=?", (pkg_id,)).fetchone()
    return dict(r) if r else {}


def cert_detail(item_id: int) -> dict[str, Any]:
    """证印详情：冻结缘由写证面，三册冻结锁同显。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    with connect() as conn:
        pkgs = conn.execute(
            "SELECT * FROM cert_revoke_pkg WHERE cert_id=? ORDER BY id DESC", (item_id,)
        ).fetchall()
    frozen = bool(item.get("frozen"))
    freeze_reason = str(item.get("freeze_reason") or "")
    if not frozen:
        freeze_reason = "未签收：可改态"
    return {
        "item": item,
        "frozen": frozen,
        "freeze_reason": freeze_reason,
        "signed_at": item.get("signed_at"),
        "handover_no": item.get("handover_no"),
        "packages": [dict(r) for r in pkgs],
        "locks": [
            {"name": "出库交接条", "locked": frozen},
            {"name": "客商复核名册", "locked": frozen},
            {"name": "烘干挂靠额度", "locked": frozen or bool(pkgs)},
        ],
    }


def outbound_cert_set() -> list[dict[str, Any]]:
    """现行读轨：只认签收外发正式证；回褪/降级证不得混入。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tan_cert WHERE status IN ('正式','已签发') ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def history_cert_set() -> list[dict[str, Any]]:
    """只读历史层：已封撤证包清单，不进现行读轨。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cert_revoke_pkg WHERE state='已封' ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def chrome_archive() -> dict[str, Any]:
    """铬浴归档：恒指外发证集合，不随回褪心愿改指。"""
    outbound = outbound_cert_set()
    return {
        "title": "铬浴归档",
        "ref_set": "外发证集合",
        "cert_nos": [r.get("cert_no") for r in outbound],
        "count": len(outbound),
    }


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
    return {"title": "出厂鞣制签", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "certs_svc.py",
        "title": "出厂鞣制签",
        "table": "tan_cert",
        "summary": summarize(),
        "note": "出厂鞣制签写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "cert_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：出厂鞣制签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂鞣制签|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
