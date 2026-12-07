# -*- coding: utf-8 -*-
"""Test bootstrap: make the backend importable for individually-run test files."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture(autouse=True)
def _isolate_db(tmp_path, monkeypatch):
    """db 在导入时固定 DATA/DB_PATH；逐测试重绑，避免跨文件串库。"""
    import db

    data = tmp_path / "ltdata"
    monkeypatch.setattr(db, "DATA", data)
    monkeypatch.setattr(db, "DB_PATH", data / "leathertan.sqlite3")
    yield
