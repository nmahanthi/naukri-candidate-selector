"""SQLite persistence layer for jobs, candidates, evaluations, and settings."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from app.models import (
    AIEvaluation,
    AppSettings,
    CandidateEvaluation,
    CandidateProfile,
    DecisionStatus,
    JobCriteria,
)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Storage:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS candidates (
                    id TEXT PRIMARY KEY,
                    dedup_key TEXT UNIQUE,
                    source TEXT NOT NULL,
                    name TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS evaluations (
                    job_id TEXT NOT NULL,
                    candidate_id TEXT NOT NULL,
                    final_score REAL NOT NULL,
                    effective_decision TEXT NOT NULL,
                    recruiter_decision TEXT,
                    recruiter_notes TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (job_id, candidate_id),
                    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
                    FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    # ---------- Jobs ----------
    def save_job(self, job: JobCriteria) -> JobCriteria:
        job_id = job.id or str(uuid.uuid4())[:8]
        created_at = job.created_at or _utcnow()
        stored = job.model_copy(update={"id": job_id, "created_at": created_at})
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, title, payload, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title = excluded.title, payload = excluded.payload
                """,
                (job_id, stored.title, stored.model_dump_json(), created_at),
            )
        return stored

    def list_jobs(self) -> List[JobCriteria]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload FROM jobs ORDER BY created_at DESC").fetchall()
        return [JobCriteria.model_validate_json(r["payload"]) for r in rows]

    def get_job(self, job_id: str) -> Optional[JobCriteria]:
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return JobCriteria.model_validate_json(row["payload"]) if row else None

    def delete_job(self, job_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0

    # ---------- Candidates ----------
    @staticmethod
    def _candidate_dedup_key(c: CandidateProfile) -> Optional[str]:
        if c.naukri_profile_id:
            return f"nk:{c.naukri_profile_id.strip().lower()}"
        if c.email:
            return f"em:{c.email.strip().lower()}"
        return None

    def save_candidates(self, candidates: List[CandidateProfile]) -> List[CandidateProfile]:
        saved: List[CandidateProfile] = []
        with self._connect() as conn:
            for c in candidates:
                dedup = self._candidate_dedup_key(c)
                existing_id: Optional[str] = None
                if dedup:
                    row = conn.execute(
                        "SELECT id FROM candidates WHERE dedup_key = ?", (dedup,)
                    ).fetchone()
                    if row:
                        existing_id = row["id"]

                cid = existing_id or c.id or str(uuid.uuid4())[:8]
                created_at = c.created_at or _utcnow()
                stored = c.model_copy(update={"id": cid, "created_at": created_at})
                conn.execute(
                    """
                    INSERT INTO candidates (id, dedup_key, source, name, payload, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        dedup_key = excluded.dedup_key,
                        source = excluded.source,
                        name = excluded.name,
                        payload = excluded.payload
                    """,
                    (cid, dedup, stored.source, stored.name, stored.model_dump_json(), created_at),
                )
                saved.append(stored)
        return saved

    def list_candidates(self) -> List[CandidateProfile]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload FROM candidates ORDER BY created_at DESC").fetchall()
        return [CandidateProfile.model_validate_json(r["payload"]) for r in rows]

    def get_candidates_by_ids(self, ids: List[str]) -> List[CandidateProfile]:
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT payload FROM candidates WHERE id IN ({placeholders})", ids
            ).fetchall()
        return [CandidateProfile.model_validate_json(r["payload"]) for r in rows]

    def delete_candidate(self, candidate_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
        return cur.rowcount > 0

    def clear_candidates(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM candidates")
        return cur.rowcount

    # ---------- Evaluations ----------
    def save_evaluations(self, job_id: str, evaluations: List[CandidateEvaluation]) -> List[CandidateEvaluation]:
        now = _utcnow()
        # Preserve existing manual recruiter decisions & notes if re-scoring
        existing = {ev.candidate_id: ev for ev in self.list_evaluations(job_id)}
        merged: List[CandidateEvaluation] = []

        with self._connect() as conn:
            for ev in evaluations:
                prev = existing.get(ev.candidate_id)
                if prev:
                    if prev.recruiter_decision:
                        ev.recruiter_decision = prev.recruiter_decision
                        ev.effective_decision = prev.recruiter_decision
                    if prev.recruiter_notes and not ev.recruiter_notes:
                        ev.recruiter_notes = prev.recruiter_notes
                    if prev.ai_evaluation and not ev.ai_evaluation:
                        from app.engine.llm_ranker import apply_ai_evaluation
                        job = self.get_job(job_id)
                        if job:
                            ev = apply_ai_evaluation(job, ev, prev.ai_evaluation)

                conn.execute(
                    """
                    INSERT INTO evaluations (
                        job_id, candidate_id, final_score, effective_decision,
                        recruiter_decision, recruiter_notes, payload, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id, candidate_id) DO UPDATE SET
                        final_score = excluded.final_score,
                        effective_decision = excluded.effective_decision,
                        recruiter_decision = excluded.recruiter_decision,
                        recruiter_notes = excluded.recruiter_notes,
                        payload = excluded.payload,
                        updated_at = excluded.updated_at
                    """,
                    (
                        job_id,
                        ev.candidate_id,
                        ev.final_score,
                        ev.effective_decision.value,
                        ev.recruiter_decision.value if ev.recruiter_decision else None,
                        ev.recruiter_notes,
                        ev.model_dump_json(),
                        now,
                    ),
                )
                merged.append(ev)
        merged.sort(key=lambda e: e.final_score, reverse=True)
        return merged

    def list_evaluations(self, job_id: str) -> List[CandidateEvaluation]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM evaluations WHERE job_id = ? ORDER BY final_score DESC",
                (job_id,),
            ).fetchall()
        return [CandidateEvaluation.model_validate_json(r["payload"]) for r in rows]

    def get_evaluation(self, job_id: str, candidate_id: str) -> Optional[CandidateEvaluation]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM evaluations WHERE job_id = ? AND candidate_id = ?",
                (job_id, candidate_id),
            ).fetchone()
        return CandidateEvaluation.model_validate_json(row["payload"]) if row else None

    def update_decision(
        self,
        job_id: str,
        candidate_id: str,
        decision: Optional[DecisionStatus] = None,
        notes: Optional[str] = None,
    ) -> Optional[CandidateEvaluation]:
        ev = self.get_evaluation(job_id, candidate_id)
        if not ev:
            return None
        if decision is not None:
            ev.recruiter_decision = decision
            ev.effective_decision = decision
        if notes is not None:
            ev.recruiter_notes = notes
        self.save_evaluations(job_id, [ev])
        return ev

    def save_ai_evaluation(
        self, job: JobCriteria, candidate_id: str, ai_eval: AIEvaluation
    ) -> Optional[CandidateEvaluation]:
        from app.engine.llm_ranker import apply_ai_evaluation

        ev = self.get_evaluation(job.id or "", candidate_id)
        if not ev:
            return None
        updated = apply_ai_evaluation(job, ev, ai_eval)
        self.save_evaluations(job.id or "", [updated])
        return updated

    # ---------- Settings ----------
    def get_settings(self) -> AppSettings:
        defaults = AppSettings(
            llm_provider=os.getenv("LLM_PROVIDER", "gemini"),
            llm_api_key=os.getenv("LLM_API_KEY", ""),
            llm_model=os.getenv("LLM_MODEL", "gemini-2.5-flash"),
            naukri_api_base_url=os.getenv("NAUKRI_API_BASE_URL", ""),
            naukri_client_id=os.getenv("NAUKRI_CLIENT_ID", ""),
            naukri_client_secret=os.getenv("NAUKRI_CLIENT_SECRET", ""),
            naukri_access_token=os.getenv("NAUKRI_ACCESS_TOKEN", ""),
        )
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'app_settings'").fetchone()
        if not row:
            return defaults
        stored_data = json.loads(row["value"])
        merged = {**defaults.model_dump(), **{k: v for k, v in stored_data.items() if v is not None}}
        return AppSettings.model_validate(merged)

    def save_settings(self, incoming: AppSettings) -> AppSettings:
        current = self.get_settings()
        # Preserve existing secret values if placeholder / empty sentinel passed
        data = incoming.model_dump()
        for secret_field in ("llm_api_key", "naukri_client_secret", "naukri_access_token"):
            val = str(data.get(secret_field) or "")
            if val.startswith("••••") or val == "__KEEP__":
                data[secret_field] = getattr(current, secret_field)

        final_settings = AppSettings.model_validate(data)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES ('app_settings', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (final_settings.model_dump_json(),),
            )
        return final_settings


def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 6:
        return "••••••"
    return "••••" + secret[-4:]
