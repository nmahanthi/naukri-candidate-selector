from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_end_to_end_api_workflow(tmp_path: Path):
    app = create_app(db_path=tmp_path / "test.db")
    client = TestClient(app)

    # 1. Health & templates
    assert client.get("/api/health").status_code == 200
    tpl_resp = client.get("/api/templates/jd")
    assert tpl_resp.status_code == 200
    templates = tpl_resp.json()["templates"]
    assert len(templates) >= 1

    # 2. Parse & Save JD
    parse_resp = client.post("/api/jd/parse", json={"raw_jd": templates[0]["raw_jd"]})
    assert parse_resp.status_code == 200
    job_payload = parse_resp.json()
    save_job_resp = client.post("/api/jobs", json=job_payload)
    assert save_job_resp.status_code == 200
    job_id = save_job_resp.json()["id"]

    # 3. Load sample Naukri profiles
    fetch_resp = client.post(
        "/api/candidates/fetch-naukri",
        json={"keywords": [], "limit": 20, "use_sample_if_unconfigured": True},
    )
    assert fetch_resp.status_code == 200
    assert fetch_resp.json()["imported_count"] >= 10

    # 4. Upload additional Naukri CSV export
    csv_bytes = (
        "Candidate Name,Email,Total Experience,Current CTC,Expected CTC,Notice Period,Current Location,Key Skills\n"
        "Vikash Kumar,vikash@example.com,5 Years,18 LPA,22 LPA,Immediate,Bengaluru,\"Python, FastAPI, PostgreSQL, Docker, AWS, Redis\"\n"
    ).encode("utf-8")
    upload_resp = client.post(
        "/api/candidates/upload-naukri",
        files={"files": ("resdex.csv", csv_bytes, "text/csv")},
    )
    assert upload_resp.status_code == 200
    assert upload_resp.json()["imported_count"] == 1

    # 5. Run evaluation
    eval_resp = client.post("/api/evaluate", json={"job_id": job_id, "use_ai_for_top_n": 0})
    assert eval_resp.status_code == 200
    data = eval_resp.json()
    assert data["summary"]["total"] >= 11
    assert data["summary"]["selected"] >= 1

    top_cand_id = data["evaluations"][0]["candidate_id"]
    last_cand_id = data["evaluations"][-1]["candidate_id"]

    # 6. Manual decision & notes
    patch_resp = client.patch(
        f"/api/evaluations/{job_id}/{last_cand_id}",
        json={"decision": "consider", "notes": "Hold for QA pipeline"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["effective_decision"] == "consider"
    assert patch_resp.json()["recruiter_notes"] == "Hold for QA pipeline"

    # 7. Bulk decision
    bulk_resp = client.post(
        f"/api/evaluations/{job_id}/bulk-decision",
        json={"candidate_ids": [top_cand_id], "decision": "selected"},
    )
    assert bulk_resp.status_code == 200
    assert bulk_resp.json()["updated_count"] == 1

    # 8. Export XLSX and CSV shortlists
    xlsx_resp = client.get(f"/api/export/{job_id}/xlsx?decision=selected")
    assert xlsx_resp.status_code == 200
    assert len(xlsx_resp.content) > 500

    csv_resp = client.get(f"/api/export/{job_id}/csv")
    assert csv_resp.status_code == 200
    assert b"Vikash Kumar" in csv_resp.content

    # 9. Settings masking & secret preservation
    put_res = client.put(
        "/api/settings",
        json={
            "llm_provider": "gemini",
            "llm_api_key": "AIzaSyTestSecretKey1234",
            "llm_model": "gemini-2.5-flash",
            "naukri_api_base_url": "",
            "naukri_client_id": "",
            "naukri_client_secret": "",
            "naukri_access_token": "",
        },
    )
    assert put_res.status_code == 200
    assert put_res.json()["has_llm_api_key"] is True
    assert put_res.json()["llm_api_key_masked"] == "••••1234"

    # 10. Reject evaluation when neither must-have nor nice-to-have skills are provided
    empty_skills_job = client.post(
        "/api/jobs",
        json={"title": "Empty Skills Role", "raw_jd": "Some role", "must_have_skills": [], "nice_to_have_skills": []},
    ).json()
    bad_eval = client.post("/api/evaluate", json={"job_id": empty_skills_job["id"], "use_ai_for_top_n": 0})
    assert bad_eval.status_code == 400
    assert "Must-Have or Nice-to-Have" in bad_eval.json()["detail"]
