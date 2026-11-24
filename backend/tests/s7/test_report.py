import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.services.report import evidence_labels, evidence_links
from tests.s6.test_analyses import CAREER, model_response, scenario, valid_result

ROOT = Path(__file__).resolve().parents[3]


def test_sample_conforms_to_result_schema():
    sample = json.loads((ROOT / "frontend/sample/analysis_sample.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "backend/app/schemas/analysis_result.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(sample["result"])


def test_owner_report_includes_labels_but_keeps_snapshot_private(scenario):
    _, client, llm, _ = scenario([model_response(valid_result())])
    created = client.post("/api/analyses", json={"career_input_id": CAREER})
    assert created.is_success
    run = client.get("/api/analyses/" + created.json()["analysis_id"]).json()
    assert run["career_input_id"] == CAREER
    assert run["result"] == valid_result()
    assert run["evidence_labels"] == {"resume": {"work_experience[0].title": "工作經歷：虛構紙飛機商店"}}
    assert run["evidence_excerpts"] == {"resume": {"work_experience[0].title": "庫存助理"}}
    assert "input_snapshot" not in run
    assert len(llm.calls) == 1
    assert client.get("/report.html").is_success
    assert client.get("/sample_report.html").is_success


def test_legacy_or_unavailable_evidence_uses_category():
    assert evidence_labels(valid_result(), {}) == {"resume": {"work_experience[0].title": "工作經歷"}}


def test_report_only_links_cited_portfolio_or_projects(scenario):
    result = valid_result()
    result["directions"][0]["fit_evidence"][0]["evidence_refs"].append({"source": "resume", "path": "portfolio[0]"})
    _, client, llm, db = scenario([model_response(result)])
    url = "https://example.test/portfolio"
    db.tables["resume_profiles"][0]["parsed_json"]["portfolio"] = [
        {"title": "庫存案例", "url": url}, {"title": "其他案例", "url": "https://example.test/other"},
    ]
    created = client.post("/api/analyses", json={"career_input_id": CAREER})
    assert created.is_success
    report = client.get("/api/analyses/" + created.json()["analysis_id"]).json()
    assert report["evidence_links"] == {"portfolio[0]": url}
    assert url not in llm.calls[0][1]
    assert evidence_links(report["evidence_labels"], {"portfolio": [{"url": "javascript:alert(1)"}]}) == {}


def test_alternative_directions_have_report_evidence_and_skip_invalid_options(scenario):
    result = valid_result()
    first = {
        "role_name": "庫存內控助理",
        "transfer": "把盤點經驗用於差異追蹤。",
        "gap": "還需證明能重現差異來源。",
        "validation": "請營運同事只看表格重現一筆盤點差異。",
        "evidence_refs": [{"source": "resume", "path": "work_experience[0].responsibilities"}],
    }
    second = {
        **first,
        "role_name": "營運訓練助理",
        "transfer": "用盤點步驟製作新人操作指南。",
        "gap": "還需驗證是否能讓新人獨立完成作業。",
        "validation": "請新人用模擬資料照指南完成一筆盤點。",
    }
    result["career_overview"]["alternatives"] = [
        first,
        {**first, "role_name": "營運稽核", "evidence_refs": [{"source": "resume", "path": "work_experience[99]"}]},
        {**first, "role_name": "資 料 助 理"},
        {**first, "role_name": "採購助理"},
        {**first, "role_name": "庫存內控 助理"},
        second,
    ]
    _, client, llm, db = scenario([model_response(result)])
    profile = db.tables["resume_profiles"][0]["parsed_json"]
    profile["job_preferences"] = {"desired_roles": ["資料助理"]}
    profile["work_experience"][0]["responsibilities"] = ["每週盤點並記錄差異"]
    db.tables["career_inputs"][0]["preferences"] = {"desired_job_categories": ["採購助理"]}

    created = client.post("/api/analyses", json={"career_input_id": CAREER})
    assert created.is_success, created.text
    report = client.get("/api/analyses/" + created.json()["analysis_id"]).json()
    assert report["result"]["career_overview"]["alternatives"] == [first, second]
    ref_path = "work_experience[0].responsibilities"
    assert report["evidence_labels"]["resume"][ref_path] == "工作經歷：虛構紙飛機商店"
    assert report["evidence_excerpts"]["resume"][ref_path] == "每週盤點並記錄差異"
    assert len(llm.calls) == 1
