import copy, json, uuid
from pathlib import Path
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.auth import FakeTokenVerifier
from app.core.db import get_admin_db, get_db
from app.core.errors import AppError, ErrorCode, register_exception_handlers
from app.core.llm import FakeLLMClient, get_llm
from types import SimpleNamespace
from app.core.ratelimit import InMemoryUsageStore, RateLimiter
from app.routers.resumes import router
from app.services.resume.storage import delete_original_file
from fastapi import Depends
from app.core.auth import current_user
from app.services.s2.privacy import consent_required
from tests.resume.test_s3_resume import make_pdf, FIX

UID = str(uuid.uuid4())


class FakeDb:
    def __init__(self, store): self.s = store
    def insert(self, table, rows):
        r = {**rows, "user_id": UID}; r.setdefault("id", str(uuid.uuid4()))
        self.s.setdefault(table, []).append(r); return [r]


class FakeAdmin:
    def __init__(self, store, fail_delete=False): self.s, self.files, self.fail_delete = store, {}, fail_delete
    def upload_resume_pdf(self, uid, rid, data): self.files[rid] = data
    def delete_resume_pdf(self, uid, rid):
        if self.fail_delete: raise AppError(ErrorCode.STORAGE_ERROR)
        self.files.pop(rid, None); return True
    def update(self, table, uid, values, *, filters):
        for r in self.s[table]:
            if r["id"] == filters["id"]: r.update(values)
        return []


def make_app(llm, consented=True, fail_delete=False, limit=5):
    app = FastAPI(); register_exception_handlers(app); app.include_router(router)
    rows = {}
    admin = FakeAdmin(rows, fail_delete)
    app.state.token_verifier = FakeTokenVerifier({"t": UID})
    def _consent(uid: str = Depends(current_user)):
        if not consented:
            raise AppError(ErrorCode.CONSENT_REQUIRED)
        return uid
    app.dependency_overrides[consent_required] = _consent  # 只測 S3 自己的邏輯，不依賴 S2 的 get_store
    app.state.rate_limiter = RateLimiter(SimpleNamespace(rate_limit_parse_per_day=limit, rate_limit_analysis_per_day=10), InMemoryUsageStore())  # RateLimiter 只讀這兩個欄位，不必建真正的 Settings
    app.dependency_overrides[get_db] = lambda: FakeDb(rows)
    app.dependency_overrides[get_admin_db] = lambda: admin
    app.dependency_overrides[get_llm] = lambda: llm
    return TestClient(app), rows, admin


H = {"Authorization": "Bearer t"}
def post(c, data, name=None):
    return c.post("/api/resumes", headers=H, files={"file": ("r.pdf", data, "application/pdf")}, data={"name_variants": name} if name else {})


def test_success_flow_and_name_not_stored(caplog):
    caplog.set_level("DEBUG")
    llm = FakeLLMClient([json.dumps(FIX)]); c, rows, admin = make_app(llm)
    r = post(c, make_pdf(), "林佳慧")
    assert r.status_code == 200, r.text
    b = r.json(); assert set(b) == {"resume_id", "profile_id", "parsed_json", "notes"}
    assert rows["resume_files"][0]["status"] == "parsed" and rows["resume_profiles"][0]["status"] == "draft"
    assert rows["resume_files"][0]["storage_path"] == f"{UID}/{b['resume_id']}.pdf"
    assert "林佳慧" not in json.dumps(rows, ensure_ascii=False) and "林佳慧" not in caplog.text
    assert "林佳慧" not in llm.calls[0][1]
    assert b["resume_id"] in admin.files  # 成功後原檔保留到使用者確認


def test_consent_required_before_rate_limit():
    c, rows, _ = make_app(FakeLLMClient([]), consented=False, limit=1)
    assert post(c, make_pdf()).json()["error"]["code"] == "CONSENT_REQUIRED"
    assert post(c, make_pdf()).json()["error"]["code"] == "CONSENT_REQUIRED"  # 沒有被扣額度
    assert "resume_files" not in rows


def test_rate_limited():
    c, *_ = make_app(FakeLLMClient([json.dumps(FIX)]), limit=1)
    assert post(c, make_pdf()).status_code == 200
    r = post(c, make_pdf()); assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"


def test_requires_login():
    c, *_ = make_app(FakeLLMClient([]))
    r = c.post("/api/resumes", files={"file": ("r.pdf", b"x", "application/pdf")})
    assert r.status_code == 401


@pytest.mark.parametrize("data,code,status", [(b"hello", "FILE_INVALID", 400), (make_pdf(blank=True, link=False), "SCANNED_OR_EMPTY", 422)])
def test_invalid_files(data, code, status):
    c, rows, admin = make_app(FakeLLMClient([]))
    r = post(c, data); assert r.status_code == status and r.json()["error"]["code"] == code
    assert rows["resume_files"][0]["status"] in ("failed",) and rows["resume_files"][0]["error_code"] == code
    assert not admin.files and "resume_profiles" not in rows


def test_schema_invalid_discards_original():
    c, rows, admin = make_app(FakeLLMClient(["APPROVED", "APPROVED"]))
    r = post(c, make_pdf()); assert r.status_code == 502 and r.json()["error"]["code"] == "SCHEMA_INVALID"
    assert rows["resume_files"][0]["status"] == "failed" and not admin.files


def test_llm_error_and_delete_failed_marked():
    from app.core.llm import LLMError
    c, rows, admin = make_app(FakeLLMClient([LLMError()]), fail_delete=True)
    r = post(c, make_pdf()); assert r.json()["error"]["code"] == "LLM_ERROR"
    assert rows["resume_files"][0]["status"] == "delete_failed" and rows["resume_files"][0]["error_code"] == "LLM_ERROR"


def test_delete_original_file_ok_and_failed():
    rows = {"resume_files": [{"id": "a"}, {"id": "b"}]}
    assert delete_original_file(FakeAdmin(rows), UID, "a") is True and rows["resume_files"][0]["status"] == "deleted"
    assert delete_original_file(FakeAdmin(rows, fail_delete=True), UID, "b") is False and rows["resume_files"][1]["status"] == "delete_failed"
