"""Pydantic schemas for jobs, candidates, scoring breakdowns, and integrations."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DecisionStatus(str, Enum):
    SELECTED = "selected"
    CONSIDER = "consider"
    REJECTED = "rejected"


class ScoringWeights(BaseModel):
    must_have_skills: float = Field(default=0.35, ge=0.0, le=1.0)
    nice_to_have_skills: float = Field(default=0.10, ge=0.0, le=1.0)
    responsibility_alignment: float = Field(default=0.15, ge=0.0, le=1.0)
    experience: float = Field(default=0.15, ge=0.0, le=1.0)
    semantic_relevance: float = Field(default=0.15, ge=0.0, le=1.0)
    location: float = Field(default=0.04, ge=0.0, le=1.0)
    notice_period: float = Field(default=0.03, ge=0.0, le=1.0)
    ctc_fit: float = Field(default=0.03, ge=0.0, le=1.0)


class JobCriteria(BaseModel):
    id: Optional[str] = None
    title: str = "Untitled Role"
    raw_jd: str = ""
    must_have_skills: List[str] = Field(default_factory=list)
    nice_to_have_skills: List[str] = Field(default_factory=list)
    responsibilities: List[str] = Field(default_factory=list)
    min_experience_years: float = Field(default=0.0, ge=0.0)
    max_experience_years: float = Field(default=20.0, ge=0.0)
    preferred_locations: List[str] = Field(default_factory=list)
    remote_allowed: bool = False
    max_notice_days: Optional[int] = Field(default=None, ge=0)
    max_ctc_lpa: Optional[float] = Field(default=None, ge=0.0)
    education_keywords: List[str] = Field(default_factory=list)
    select_threshold: float = Field(default=70.0, ge=0.0, le=100.0)
    consider_threshold: float = Field(default=48.0, ge=0.0, le=100.0)
    weights: ScoringWeights = Field(default_factory=ScoringWeights)
    created_at: Optional[str] = None


class CandidateProfile(BaseModel):
    id: Optional[str] = None
    source: str = "naukri_export"  # naukri_export | naukri_api | resume_upload | sample_naukri
    naukri_profile_id: Optional[str] = None
    naukri_profile_url: Optional[str] = None
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    current_designation: Optional[str] = None
    current_company: Optional[str] = None
    experience_years: Optional[float] = None
    experience_raw: Optional[str] = None
    current_ctc_lpa: Optional[float] = None
    expected_ctc_lpa: Optional[float] = None
    ctc_raw: Optional[str] = None
    notice_period_days: Optional[int] = None
    notice_period_raw: Optional[str] = None
    current_location: Optional[str] = None
    preferred_locations: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    education: Optional[str] = None
    resume_headline: Optional[str] = None
    resume_text: Optional[str] = None
    last_active: Optional[str] = None
    raw_payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None


class ScoreBreakdown(BaseModel):
    must_have_score: float = 0.0
    nice_to_have_score: float = 0.0
    responsibility_score: float = 0.0
    experience_score: float = 0.0
    semantic_score: float = 0.0
    location_score: float = 0.0
    notice_period_score: float = 0.0
    ctc_score: float = 0.0


class RequirementEvidence(BaseModel):
    requirement: str
    category: str = "responsibility"  # skill | responsibility
    status: str = "missing"  # matched | partial | missing
    score: float = 0.0
    evidence: List[str] = Field(default_factory=list)


class AIEvaluation(BaseModel):
    provider: str
    model: str
    ai_score: float = Field(ge=0.0, le=100.0)
    summary: str
    strengths: List[str] = Field(default_factory=list)
    gaps: List[str] = Field(default_factory=list)
    interview_questions: List[str] = Field(default_factory=list)
    outreach_message: Optional[str] = None
    evaluated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CandidateEvaluation(BaseModel):
    candidate_id: str
    job_id: str
    candidate: CandidateProfile
    deterministic_score: float
    final_score: float
    auto_decision: DecisionStatus
    recruiter_decision: Optional[DecisionStatus] = None
    effective_decision: DecisionStatus
    matched_must_have: List[str] = Field(default_factory=list)
    missing_must_have: List[str] = Field(default_factory=list)
    matched_nice_to_have: List[str] = Field(default_factory=list)
    breakdown: ScoreBreakdown
    match_reasons: List[str] = Field(default_factory=list)
    risk_flags: List[str] = Field(default_factory=list)
    jd_evidence: List[RequirementEvidence] = Field(default_factory=list)
    recruiter_notes: str = ""
    ai_evaluation: Optional[AIEvaluation] = None


class JDParseRequest(BaseModel):
    raw_jd: str
    title: Optional[str] = None


class EvaluateRequest(BaseModel):
    job_id: str
    candidate_ids: Optional[List[str]] = None
    use_ai_for_top_n: int = 0


class DecisionUpdateRequest(BaseModel):
    decision: Optional[DecisionStatus] = None
    notes: Optional[str] = None


class BulkDecisionRequest(BaseModel):
    candidate_ids: List[str]
    decision: DecisionStatus


class NaukriSearchRequest(BaseModel):
    keywords: List[str] = Field(default_factory=list)
    min_exp_years: Optional[float] = None
    max_exp_years: Optional[float] = None
    locations: List[str] = Field(default_factory=list)
    max_notice_days: Optional[int] = None
    max_ctc_lpa: Optional[float] = None
    limit: int = Field(default=25, ge=1, le=200)
    use_sample_if_unconfigured: bool = False


class AppSettings(BaseModel):
    llm_provider: str = "gemini"
    llm_api_key: str = ""
    llm_model: str = "gemini-2.5-flash"
    naukri_api_base_url: str = ""
    naukri_client_id: str = ""
    naukri_client_secret: str = ""
    naukri_access_token: str = ""
