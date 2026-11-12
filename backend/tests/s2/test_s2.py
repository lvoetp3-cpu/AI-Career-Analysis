import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.s2 import privacy
from app.services.s2.compat import AppError, current_user, get_store
from tests.s2.fakes import FakeDB

FRONT = pathlib.Path(__file__).resolve().parents[3] / "frontend"
A, B = "user-a", "user-b"


@pytest.fixture
def env():
    db, who = FakeDB(), {"u": A}
    app = create_app()
    app.dependency_overrides[get_store] = lambda: db
    app.dependency_overrides[current_user] = lambda: who["u"]
    return db, who, TestClient(app, raise_server_exceptions=False)


# ---- 同意記錄 ----
def test_consent_create_and_list(env):
    db, who, c = env
    r = c.post("/api/consents", json={"consent_type": "privacy", "version": privacy.PRIVACY_VERSION})
    assert r.status_code == 201 and {"id", "accepted_at"} <= r.json().keys()
    assert [x["version"] for x in c.get("/api/consents").json()] == [privacy.PRIVACY_VERSION]
    # 重複送出不會重複記錄
    c.post("/api/consents", json={"consent_type": "privacy", "version": privacy.PRIVACY_VERSION})
    assert len(db.tables["consent_records"]) == 1


@pytest.mark.parametrize("body", [
    {"consent_type": "marketing", "version": privacy.PRIVACY_VERSION},
    {"consent_type": "privacy", "version": "1999-01-01"},
])
def test_consent_rejects_bad_input(env, body):
    _, _, c = env
    r = c.post("/api/consents", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_consents_are_per_user(env):
    db, who, c = env
    c.post("/api/consents", json={"consent_type": "privacy", "version": privacy.PRIVACY_VERSION})
    who["u"] = B
    assert c.get("/api/consents").json() == []


# ---- require_consent ----
def test_require_consent(env):
    db, _, _ = env
    with pytest.raises(AppError) as e:
        privacy.require_consent(A, db)
    assert e.value.code == "CONSENT_REQUIRED"
    db.tables["consent_records"].append({"user_id": A, "consent_type": "privacy", "version": "2020-01-01"})
    with pytest.raises(AppError):  # 舊版不算
        privacy.require_consent(A, db)
    privacy.record_consent(db, A, "privacy", privacy.PRIVACY_VERSION)
    privacy.require_consent(A, db)
    with pytest.raises(AppError):  # 別人同意不算我的
        privacy.require_consent(B, db)


# ---- 刪除我的資料 ----
def test_delete_removes_everything_and_only_mine(env):
    db, _, c = env
    db.seed_user(A); db.seed_user(B)
    db.files.add(f"{A}/orphan.pdf")  # 資料表沒有紀錄的孤兒檔也要清掉
    r = c.delete("/api/me/data")
    assert r.status_code == 200
    assert r.json()["deleted"] == {"files": 1, "profiles": 1, "career_inputs": 1, "analyses": 1, "consents": 1}
    assert db.count(A) == 0 and db.files_of(A) == []
    assert db.count(B) == len(db.TABLES) and db.files_of(B) == [f"{B}/resume_files-{B}.pdf"]


def test_delete_storage_failure_keeps_rows_and_retry_works(env):
    db, _, c = env
    db.seed_user(A)
    db.fail.add(("storage", "remove"))
    r = c.delete("/api/me/data")
    assert r.status_code == 500 and r.json()["error"]["code"] == "STORAGE_ERROR"
    assert db.count(A) == len(db.TABLES)  # 路徑還在，才有辦法重試
    db.fail.clear()
    assert c.delete("/api/me/data").status_code == 200 and db.count(A) == 0 and db.files_of(A) == []


def test_delete_table_failure_is_not_reported_as_success(env):
    db, _, c = env
    db.seed_user(A)
    db.fail.add(("career_inputs", "delete"))
    r = c.delete("/api/me/data")
    assert r.status_code == 500 and r.json()["error"]["details"][0]["path"] == "career_inputs"
    db.fail.clear()
    assert c.delete("/api/me/data").status_code == 200 and db.count(A) == 0


def test_delete_is_idempotent(env):
    _, _, c = env
    r = c.delete("/api/me/data")
    assert r.status_code == 200 and sum(r.json()["deleted"].values()) == 0


# ---- 前端內容與契約 §10 對照 ----
def read(n): return (FRONT / n).read_text(encoding="utf-8")


def test_privacy_page_matches_contract():
    t = read("privacy.html")
    for item in ["姓名", "性別", "年齡／生日", "役別", "婚姻／家庭", "照片", "電話", "Email", "住址",
                 "身分證字號", "國籍", "宗教", "健康狀況", "就業狀態", "交通工具", "聯絡時段"]:
        assert f"<li>{item}</li>" in t, item
    assert "Google（Gemini）" in t and "姓名無法可靠遮蔽" in t and "立即刪除" in t
    assert privacy.PRIVACY_VERSION in t


def test_frontend_privacy_version_matches_backend():
    assert f"PRIVACY_VERSION = '{privacy.PRIVACY_VERSION}'" in read("js/s2-common.js")


def test_index_page_rules():
    t = read("index.html")
    assert "履歷文字會傳給 AI 供應商做分析；你確認資料後，原始檔案會立即刪除；你可以隨時刪除全部資料。" in t
    assert "不是職缺保證" in t
    assert not re.search(r"\d+\s*%", re.sub(r'style="[^"]*"', "", t))  # 示意卡不得有百分比分數（§10.9）
    assert "font-size:1rem" in read("css/s2-pages.css").split(".site-footer p{")[1].split("}")[0]


@pytest.mark.parametrize("f", ["index.html", "login.html", "register.html", "privacy.html", "settings.html",
                               "js/auth.js", "js/s2-common.js"])
def test_no_innerhtml_or_storage_of_resume_data(f):
    t = read(f)
    assert "innerHTML" not in t and "localStorage" not in t and "sessionStorage" not in t
