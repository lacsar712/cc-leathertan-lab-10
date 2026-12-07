# -*- coding: utf-8 -*-
"""lt10 / 甲型事故夹具：签收后的正式鞣制证被拉回可改态，场站核验仍放行。"""
from __future__ import annotations

import json

import pytest


def _lab(tmp_path, monkeypatch):
    import db

    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "leathertan.sqlite3")
    db.ensure_db()
    from auth import ensure_users

    ensure_users()
    return db


def _new_cert(certs_svc):
    return certs_svc.create_item(
        {
            "cert_no": "CERT-A-1001",
            "drum_no": "DRUM-A-11",
            "grade": 12.5,
            "status": "正式",
            "note": "外发证待签收",
        },
        "dispatcher",
    )


def test_signed_cert_revert_rejected_and_station_verify_holds(tmp_path, monkeypatch):
    db = _lab(tmp_path, monkeypatch)
    from services import certs_svc, tan_gate

    item = _new_cert(certs_svc)
    signed = certs_svc.sign_off(
        item["id"],
        "dispatcher",
        handover_no="HJ-A-1001",
        reason="客商交接单已签收",
    )
    # 签收锁：状态保持外发形态，冻结标记、签收时刻、冻结核由都落档
    assert signed["status"] in ("已签发", "正式")
    assert signed.get("signed_at")
    assert bool(signed.get("frozen")) is True
    assert "签收" in (signed.get("freeze_reason") or "")

    detail = certs_svc.cert_detail(item["id"])
    assert "签收" in detail["freeze_reason"]
    assert detail["item"]["status"] in ("已签发", "正式")
    locks = {x["name"]: bool(x["locked"]) for x in detail["locks"]}
    assert locks.get("出库交接条")
    assert locks.get("客商复核名册")
    assert locks.get("烘干挂靠额度")

    # 甲：签收后同事务拒写可改态
    with pytest.raises(ValueError):
        certs_svc.update_status(item["id"], "草稿", "dispatcher")

    # 回褪失败须留审计痕迹
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT action, detail FROM audit_log WHERE table_name='tan_cert' AND row_id=? ORDER BY id DESC",
            (item["id"],),
        ).fetchall()
    assert any("回褪" in (r["action"] or "") + (r["detail"] or "") for r in rows)

    # 铬浴归档仍指外发证集合（不因回褪心愿改指）
    before = certs_svc.chrome_archive()
    assert item["cert_no"] in json.dumps(before, ensure_ascii=False)

    # 事故夹具：绕过写口把已签收证面直接改成可改态（历史脏数据场景）
    with db.connect() as conn:
        conn.execute("UPDATE tan_cert SET status='草稿' WHERE id=?", (item["id"],))
        conn.commit()

    station = tan_gate.station_verify()
    assert station["ok"] is False, "证面已回褪，场站核验不得放行"
    assert any(v["cert_no"] == item["cert_no"] for v in station["violations"])

    # 现行读轨只认签收正式证；回褪后的证不得混入外发读引用
    outbound = certs_svc.outbound_cert_set()
    assert all(r["status"] not in ("草稿", "未封") for r in outbound)
