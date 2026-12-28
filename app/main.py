"""FastAPI backend for Naukri Candidate Selector."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app.engine.jd_parser import SAMPLE_JD_TEMPLATES, parse_job_description
from app.engine.llm_ranker import LLMRankerError, evaluate_candidate_with_llm
from app.engine.scorer import score_candidates
from app.ingestors.naukri_connector import (
    NaukriResdexConnector,
    PortalConnectorError,
    SampleNaukriPortalConnector,
)
from app.ingestors.naukri_export import (
    build_naukri_template_csv,
    build_naukri_template_xlsx,
    export_evaluations_csv,
    export_evaluations_xlsx,
    parse_naukri_export,
)
from app.ingestors.resume_parser import extract_text_from_resume, parse_resume_file
from app.models import (
    AppSettings,
    BulkDecisionRequest,
    CandidateEvaluation,
    CandidateProfile,
    DecisionStatus,
    DecisionUpdateRequest,
    EvaluateRequest,
    JDParseRequest,
    JobCriteria,
    NaukriSearchRequest,
)
from app.storage import Storage, mask_secret

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
DEFAULT_DB_PATH = Path(os.getenv("APP_DB_PATH", str(BASE_DIR / "data" / "app.db")))


def create_app(db_path: str | Path = DEFAULT_DB_PATH) -> FastAPI:
    app = FastAPI(
        title="Naukri Candidate Selector",
        description="Select and rank Naukri candidates against Job Descriptions using hybrid deterministic + AI scoring.",
        version="1.0.0",
    )
    storage = Storage(db_path)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="Frontend index.html not found.")
        return FileResponse(str(index_path))

    @app.get("/api/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "jobs_count": len(storage.list_jobs()),
            "candidates_count": len(storage.list_candidates()),
        }

    # ---------- Job Descriptions ----------
    @app.get("/api/templates/jd")
    def get_jd_templates() -> Dict[str, Any]:
        return {"templates": SAMPLE_JD_TEMPLATES}

    @app.post("/api/jd/parse", response_model=JobCriteria)
    def parse_jd_endpoint(req: JDParseRequest) -> JobCriteria:
        if not req.raw_jd.strip():
            raise HTTPException(status_code=400, detail="Job description text cannot be empty.")
        return parse_job_description(req.raw_jd, req.title)

    @app.post("/api/jd/parse-file", response_model=JobCriteria)
    async def parse_jd_file_endpoint(
        file: UploadFile = File(...), title: Optional[str] = Form(default=None)
    ) -> JobCriteria:
        content = await file.read()
        try:
            text = extract_text_from_resume(content, file.filename or "jd.txt")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return parse_job_description(text, title)

    @app.get("/api/jobs", response_model=List[JobCriteria])
    def list_jobs() -> List[JobCriteria]:
        return storage.list_jobs()

    @app.post("/api/jobs", response_model=JobCriteria)
    def save_job(job: JobCriteria) -> JobCriteria:
        return storage.save_job(job)

    @app.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str) -> Dict[str, bool]:
        if not storage.delete_job(job_id):
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"deleted": True}

    # ---------- Candidates & Naukri Sources ----------
    @app.get("/api/candidates", response_model=List[CandidateProfile])
    def list_candidates() -> List[CandidateProfile]:
        return storage.list_candidates()

    @app.post("/api/candidates/upload-naukri")
    async def upload_naukri_exports(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
        all_candidates: List[CandidateProfile] = []
        warnings: List[str] = []
        for f in files:
            data = await f.read()
            try:
                parsed, file_warnings = parse_naukri_export(data, f.filename or "naukri.csv")
                all_candidates.extend(parsed)
                warnings.extend(file_warnings)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"{f.filename}: {exc}") from exc

        saved = storage.save_candidates(all_candidates)
        return {
            "imported_count": len(saved),
            "candidates": saved,
            "warnings": warnings,
        }

    @app.post("/api/candidates/upload-resumes")
    async def upload_resumes(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
        parsed: List[CandidateProfile] = []
        errors: List[str] = []
        for f in files:
            data = await f.read()
            try:
                parsed.append(parse_resume_file(data, f.filename or "resume.pdf"))
            except Exception as exc:
                errors.append(f"{f.filename}: {exc}")

        if not parsed and errors:
            raise HTTPException(status_code=400, detail="; ".join(errors))

        saved = storage.save_candidates(parsed)
        return {
            "imported_count": len(saved),
            "candidates": saved,
            "warnings": errors,
        }

    @app.post("/api/candidates/fetch-naukri")
    def fetch_naukri_candidates(req: NaukriSearchRequest) -> Dict[str, Any]:
        settings = storage.get_settings()
        official = NaukriResdexConnector(settings)
        if official.is_configured():
            try:
                fetched = official.search_candidates(req)
                source_used = official.connector_name
            except PortalConnectorError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
        elif req.use_sample_if_unconfigured:
            sample = SampleNaukriPortalConnector()
            fetched = sample.search_candidates(req)
            source_used = sample.connector_name
        else:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Official Naukri Resdex API credentials are not configured. "
                    "Add credentials in Settings, upload a Naukri CSV/XLSX export, "
                    "or load the built-in Sample Naukri Portal dataset."
                ),
            )

        saved = storage.save_candidates(fetched)
        return {
            "connector": source_used,
            "imported_count": len(saved),
            "candidates": saved,
        }

    @app.delete("/api/candidates/{candidate_id}")
    def delete_candidate(candidate_id: str) -> Dict[str, bool]:
        if not storage.delete_candidate(candidate_id):
            raise HTTPException(status_code=404, detail="Candidate not found.")
        return {"deleted": True}

    @app.delete("/api/candidates")
    def clear_candidates() -> Dict[str, int]:
        return {"deleted_count": storage.clear_candidates()}

    @app.get("/api/naukri/template/{fmt}")
    def download_naukri_template(fmt: str) -> Response:
        fmt_low = fmt.lower()
        if fmt_low == "csv":
            return Response(
                content=build_naukri_template_csv(),
                media_type="text/csv",
                headers={"Content-Disposition": "attachment; filename=naukri_resdex_template.csv"},
            )
        if fmt_low == "xlsx":
            return Response(
                content=build_naukri_template_xlsx(),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": "attachment; filename=naukri_resdex_template.xlsx"},
            )
        raise HTTPException(status_code=400, detail="Format must be 'csv' or 'xlsx'.")

    @app.post("/api/naukri/test-connection")
    def test_naukri_connection() -> Dict[str, Any]:
        connector = NaukriResdexConnector(storage.get_settings())
        return connector.test_connection()

    # ---------- Evaluation & Selection ----------
    def _build_eval_summary(evals: List[CandidateEvaluation]) -> Dict[str, Any]:
        total = len(evals)
        selected = sum(1 for e in evals if e.effective_decision == DecisionStatus.SELECTED)
        consider = sum(1 for e in evals if e.effective_decision == DecisionStatus.CONSIDER)
        rejected = sum(1 for e in evals if e.effective_decision == DecisionStatus.REJECTED)
        avg_score = round(sum(e.final_score for e in evals) / total, 1) if total else 0.0
        return {
            "total": total,
            "selected": selected,
            "consider": consider,
            "rejected": rejected,
            "avg_score": avg_score,
        }

    @app.post("/api/evaluate")
    def run_evaluation(req: EvaluateRequest) -> Dict[str, Any]:
        job = storage.get_job(req.job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        if not job.must_have_skills and not job.nice_to_have_skills:
            raise HTTPException(
                status_code=400,
                detail="Please add at least one Must-Have or Nice-to-Have skill before scoring candidates.",
            )

        candidates = (
            storage.get_candidates_by_ids(req.candidate_ids)
            if req.candidate_ids
            else storage.list_candidates()
        )
        if not candidates:
            raise HTTPException(status_code=400, detail="No candidates available to evaluate.")

        # Refresh parsed skills & missing resume metadata so Re-Score reflects parser upgrades
        from app.ingestors.resume_parser import (
            _extract_all_locations,
            _extract_designation_and_company,
            _extract_education,
            _extract_experience,
        )
        from app.skills_catalog import deduplicate_skills, extract_skills_from_text

        refreshed_candidates: List[CandidateProfile] = []
        for c in candidates:
            if c.resume_text:
                updates: Dict[str, Any] = {
                    "skills": deduplicate_skills(c.skills + extract_skills_from_text(c.resume_text))
                }
                if c.experience_years is None:
                    updates["experience_years"] = _extract_experience(c.resume_text)
                if not c.current_designation or not c.current_company:
                    desig, comp = _extract_designation_and_company(c.resume_text, c.name)
                    if not c.current_designation and desig:
                        updates["current_designation"] = desig
                    if not c.current_company and comp:
                        updates["current_company"] = comp
                if not c.preferred_locations:
                    locs = _extract_all_locations(c.resume_text)
                    if locs:
                        updates["preferred_locations"] = locs
                        if not c.current_location:
                            updates["current_location"] = locs[0]
                if not c.education:
                    edu = _extract_education(c.resume_text)
                    if edu:
                        updates["education"] = edu
                c = c.model_copy(update=updates)
            refreshed_candidates.append(c)
        candidates = storage.save_candidates(refreshed_candidates)

        scored = score_candidates(job, candidates)
        ai_warnings: List[str] = []
        if req.use_ai_for_top_n > 0:
            settings = storage.get_settings()
            for idx in range(min(req.use_ai_for_top_n, len(scored))):
                try:
                    ai_eval = evaluate_candidate_with_llm(job, scored[idx], settings)
                    from app.engine.llm_ranker import apply_ai_evaluation

                    scored[idx] = apply_ai_evaluation(job, scored[idx], ai_eval)
                except LLMRankerError as exc:
                    ai_warnings.append(str(exc))
                    break

        saved = storage.save_evaluations(job.id or req.job_id, scored)
        return {
            "job": job,
            "summary": _build_eval_summary(saved),
            "evaluations": saved,
            "ai_warnings": ai_warnings,
        }

    @app.get("/api/evaluations/{job_id}")
    def get_evaluations(job_id: str) -> Dict[str, Any]:
        job = storage.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        evals = storage.list_evaluations(job_id)
        return {
            "job": job,
            "summary": _build_eval_summary(evals),
            "evaluations": evals,
        }

    @app.post("/api/evaluations/{job_id}/{candidate_id}/ai-evaluate", response_model=CandidateEvaluation)
    def run_single_ai_evaluation(job_id: str, candidate_id: str) -> CandidateEvaluation:
        job = storage.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        ev = storage.get_evaluation(job_id, candidate_id)
        if not ev:
            raise HTTPException(status_code=404, detail="Evaluation record not found.")

        settings = storage.get_settings()
        try:
            ai_eval = evaluate_candidate_with_llm(job, ev, settings)
        except LLMRankerError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        updated = storage.save_ai_evaluation(job, candidate_id, ai_eval)
        assert updated is not None
        return updated

    @app.patch("/api/evaluations/{job_id}/{candidate_id}", response_model=CandidateEvaluation)
    def update_candidate_decision(
        job_id: str, candidate_id: str, req: DecisionUpdateRequest
    ) -> CandidateEvaluation:
        updated = storage.update_decision(job_id, candidate_id, req.decision, req.notes)
        if not updated:
            raise HTTPException(status_code=404, detail="Evaluation record not found.")
        return updated

    @app.post("/api/evaluations/{job_id}/bulk-decision")
    def bulk_update_decision(job_id: str, req: BulkDecisionRequest) -> Dict[str, Any]:
        updated_count = 0
        for cid in req.candidate_ids:
            if storage.update_decision(job_id, cid, decision=req.decision):
                updated_count += 1
        evals = storage.list_evaluations(job_id)
        return {
            "updated_count": updated_count,
            "summary": _build_eval_summary(evals),
            "evaluations": evals,
        }

    @app.get("/api/export/{job_id}/{fmt}")
    def export_shortlist(
        job_id: str,
        fmt: str,
        decision: Optional[DecisionStatus] = Query(default=None),
    ) -> Response:
        job = storage.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        evals = storage.list_evaluations(job_id)
        if decision is not None:
            evals = [e for e in evals if e.effective_decision == decision]

        fmt_low = fmt.lower()
        safe_slug = "".join(ch if ch.isalnum() else "_" for ch in job.title.lower()).strip("_")[:40] or "shortlist"
        if fmt_low == "csv":
            return Response(
                content=export_evaluations_csv(evals),
                media_type="text/csv",
                headers={"Content-Disposition": f"attachment; filename={safe_slug}_candidates.csv"},
            )
        if fmt_low == "xlsx":
            return Response(
                content=export_evaluations_xlsx(evals, job.title),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f"attachment; filename={safe_slug}_shortlist.xlsx"},
            )
        raise HTTPException(status_code=400, detail="Format must be 'csv' or 'xlsx'.")

    # ---------- Settings ----------
    @app.get("/api/settings")
    def get_settings() -> Dict[str, Any]:
        s = storage.get_settings()
        return {
            "llm_provider": s.llm_provider,
            "llm_model": s.llm_model,
            "has_llm_api_key": bool(s.llm_api_key),
            "llm_api_key_masked": mask_secret(s.llm_api_key),
            "naukri_api_base_url": s.naukri_api_base_url,
            "naukri_client_id": s.naukri_client_id,
            "has_naukri_client_secret": bool(s.naukri_client_secret),
            "naukri_client_secret_masked": mask_secret(s.naukri_client_secret),
            "has_naukri_access_token": bool(s.naukri_access_token),
            "naukri_access_token_masked": mask_secret(s.naukri_access_token),
        }

    @app.put("/api/settings")
    def update_settings(req: AppSettings) -> Dict[str, Any]:
        storage.save_settings(req)
        return get_settings()

    return app


app = create_app()
