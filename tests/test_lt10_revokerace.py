# -*- coding: utf-8 -*-
"""lt10 / 争用事故夹具：同号外发鞣制证两终端双会话抢回褪。"""
from __future__ import annotations

import json
import threading


def _lab(tmp_path, monkeypatch):
    import db

    monkeypatch.setattr(db, "DATA", tmp_path)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "leathertan.sqlite3")
    db.ensure_db()
    from auth import ensure_users

    ensure_users()
    return db


def test_two_sessions_racing_revert_at_most_one_accepted(tmp_path, monkeypatch):
    db = _lab(tmp_path, monkeypatch)
    from auth import login
    from http_core import handle
    from services import certs_svc

    cert = certs_svc.create_item(
        {
            "cert_no": "CERT-R-3001",
            "drum_no": "DRUM-R-31",
            "grade": 15.0,
            "status": "正式",
            "note": "外发证待签收",
        },
        "dispatcher",
    )
    certs_svc.sign_off(
        cert["id"], "dispatcher", handover_no="HJ-R-3001", reason="客商交接单已签收"
    )

    t1 = login("dispatcher", "leathertan")
    t2 = login("dispatcher", "leathertan")
    assert t1 and t2 and t1 != t2, "须为双会话"

    results = []
    barrier = threading.Barrier(2)

    def worker(token: str) -> None:
        barrier.wait()
        st, body, *_ = handle(
            "POST",
            f"/api/certs/{cert['id']}/revert",
            {"reason": "并发回褪", "handover_no": "HJ-R-3001"},
            {"leathertan_session": token},
            {},
        )
        results.append((st, json.loads(body.decode("utf-8") or "{}")))

    threads = [threading.Thread(target=worker, args=(t,)) for t in (t1, t2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert len(results) == 2
    statuses = sorted(st for st, _ in results)
    assert statuses == [200, 409], f"应恰好一路成功一路被拒，实际={statuses}"

    # 签收锁不解：主证仍外发形态
    assert certs_svc.get_item(cert["id"])["status"] in ("已签发", "正式")

    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cert_revoke_pkg WHERE cert_no=? AND state='已封'",
            ("CERT-R-3001",),
        ).fetchall()
    assert len(rows) == 1, "同号证至多一枚在途撤证包"
