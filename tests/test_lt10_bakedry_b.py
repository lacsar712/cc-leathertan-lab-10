# -*- coding: utf-8 -*-
"""lt10 / 乙型事故夹具：烘干挂靠灯把回褪证误涂成「已解绑」绿。"""
from __future__ import annotations


def _lab(tmp_path, monkeypatch):
    import db

    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "leathertan.sqlite3")
    db.ensure_db()
    from auth import ensure_users

    ensure_users()
    return db


def test_hang_lamp_does_not_paint_revoked_cert_as_unbound_green(tmp_path, monkeypatch):
    db = _lab(tmp_path, monkeypatch)
    from services import certs_svc, dries_svc

    cert = certs_svc.create_item(
        {
            "cert_no": "CERT-B-2001",
            "drum_no": "DRUM-B-21",
            "grade": 14.0,
            "status": "正式",
            "note": "外发证待签收",
        },
        "dispatcher",
    )
    certs_svc.sign_off(
        cert["id"], "dispatcher", handover_no="HJ-B-2001", reason="客商交接单已签收"
    )
    dries_svc.create_item(
        {
            "dry_no": "DRY-B-21",
            "drum_no": "DRUM-B-21",
            "moisture_pct": 7.5,
            "status": "未干",
            "note": "挂杆挂靠",
        },
        "dispatcher",
    )

    # 乙：回褪心愿进旁路队列，物化撤证包；主证档维持外发形态
    out = certs_svc.request_revert(
        cert["id"], "dispatcher", reason="文控误点回褪", handover_no="HJ-B-2001"
    )
    assert out["mode"] == "bypass"
    assert out["package"]["state"] == "已封"
    assert certs_svc.get_item(cert["id"])["status"] in ("已签发", "正式")

    # 证印详情写入冻结缘由，挂杆挂靠标保持
    detail = certs_svc.cert_detail(cert["id"])
    assert "回褪" in detail["freeze_reason"] or "撤证" in detail["freeze_reason"]
    assert any(
        bool(x["locked"]) for x in detail["locks"] if x["name"] == "烘干挂靠额度"
    )

    board = dries_svc.hang_board()
    entry = next(x for x in board["items"] if x["dry_no"] == "DRY-B-21")
    assert entry["cert_no"] == "CERT-B-2001"
    assert entry["locked"] is True, "回褪证挂靠额度必须显冻结锁"
    assert entry["state"] != "已解绑", "回褪证不得涂成已解绑"
    assert entry["color"] not in ("ok", "green"), "回褪证不得涂成绿色"

    quota = dries_svc.hang_quota()
    assert quota["locked_certs"] >= 1
    assert quota["revoked_certs"] >= 1

    # 撤证包进只读历史层，不进现行读轨
    from services import tan_gate

    snap = tan_gate.snapshot()
    current = [r.get("cert_no") for r in snap["pages"]["certs"]]
    assert "CERT-B-2001" in current
    history = [r.get("cert_no") for r in snap["pages"]["cert_history"]]
    assert "CERT-B-2001" in history
