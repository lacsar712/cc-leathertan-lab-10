# -*- coding: utf-8 -*-
"""联读门闩 · 皮革鞣制台。"""
from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from typing import Any
from db import connect, now_iso

OUTBOUND_STATUSES = ("正式", "已签发")


@contextmanager
def admit_revert(item_id: int, actor: str = "dispatcher"):
    """鞣革总闸：同号外发证回褪入场券。

    以 BEGIN IMMEDIATE 拿 SQLite 写锁，串行化两终端并发；抢到锁后再查
    同号在途撤证包——第二路必然看见第一路已封的包，于此被拒。
    """
    conn = connect()
    conn.isolation_level = None  # 手动事务
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT cert_no FROM tan_cert WHERE id=?", (item_id,)).fetchone()
        cert_no = str(row["cert_no"]) if row else ""
        existing = conn.execute(
            "SELECT id FROM cert_revoke_pkg WHERE cert_no=? AND state='已封'",
            (cert_no,),
        ).fetchone()
        if existing is not None:
            conn.execute(
                "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
                ("tan_cert", item_id, "revert_race_rejected",
                 "同号外发证已有在途撤证包，第二路回褪被拒", actor, now_iso()),
            )
            conn.commit()
            raise ValueError("同号外发证已有在途撤证包，本路回褪被拒")
        yield conn
    except BaseException:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def _history_rows(conn) -> list:
    return conn.execute(
        "SELECT * FROM cert_revoke_pkg WHERE state='已封' ORDER BY id DESC LIMIT 8"
    ).fetchall()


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
        # 现行读轨：只认签收外发正式证；回褪/降级证不得混入
        "certs": conn.execute(
            "SELECT * FROM tan_cert WHERE status IN ('正式','已签发') ORDER BY id DESC LIMIT 8"
        ).fetchall(),
        # 只读历史层：撤证包单独一层，不污染外发读引用
        "cert_history": _history_rows(conn),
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


def station_verify() -> dict[str, Any]:
    """场站核验：只读已签收正式证集合；证面已回褪（外发证降回可改态）即判违规。"""
    from services.certs_svc import outbound_cert_set

    outbound = outbound_cert_set()
    violations = []
    with connect() as conn:
        signed = conn.execute(
            "SELECT cert_no, drum_no FROM cert_sign_off ORDER BY id DESC"
        ).fetchall()
    signed_nos = {str(r["cert_no"]) for r in signed}
    live_nos = {str(r.get("cert_no")) for r in outbound}
    for no in sorted(signed_nos - live_nos):
        violations.append({
            "cert_no": no,
            "kind": "已签收证面回褪",
            "detail": "签收锁未解，证面却已离开外发读轨",
        })
    return {
        "ok": not violations,
        "checked": len(signed_nos),
        "live": len(live_nos),
        "violations": violations,
        "passed_certs": [r.get("cert_no") for r in outbound],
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
