"""Optional AI/LLM ranker using Gemini or OpenAI REST APIs."""

from __future__ import annotations

import json
import re
from typing import Any, Dict

import httpx

from app.models import (
    AIEvaluation,
    AppSettings,
    CandidateEvaluation,
    DecisionStatus,
    JobCriteria,
)


class LLMRankerError(RuntimeError):
    """Raised when LLM evaluation fails or is unconfigured."""


def _build_prompt(job: JobCriteria, ev: CandidateEvaluation) -> str:
    c = ev.candidate
    profile_summary = {
        "name": c.name,
        "current_designation": c.current_designation,
        "current_company": c.current_company,
        "experience_years": c.experience_years,
        "current_ctc_lpa": c.current_ctc_lpa,
        "expected_ctc_lpa": c.expected_ctc_lpa,
        "notice_period_days": c.notice_period_days,
        "current_location": c.current_location,
        "preferred_locations": c.preferred_locations,
        "skills": c.skills,
        "education": c.education,
        "resume_headline": c.resume_headline,
        "complete_cv_text": (c.resume_text or "")[:24000],
        "deterministic_match_score": ev.deterministic_score,
        "matched_must_have": ev.matched_must_have,
        "missing_must_have": ev.missing_must_have,
    }
    jd_summary = {
        "title": job.title,
        "must_have_skills": job.must_have_skills,
        "nice_to_have_skills": job.nice_to_have_skills,
        "responsibilities": job.responsibilities,
        "experience_range": f"{job.min_experience_years}-{job.max_experience_years} years",
        "preferred_locations": job.preferred_locations,
        "remote_allowed": job.remote_allowed,
        "max_notice_days": job.max_notice_days,
        "max_ctc_lpa": job.max_ctc_lpa,
        "raw_jd": job.raw_jd[:10000],
    }
    return (
        "You are an expert technical recruiter. Read the COMPLETE CV from start to finish and evaluate it strictly against EVERY requirement in the Job Description.\n"
        "Return ONLY valid JSON with keys:\n"
        "- ai_score (number 0-100)\n"
        "- summary (string, 2 sentences)\n"
        "- strengths (array of 2-4 short strings)\n"
        "- gaps (array of 1-3 short strings)\n"
        "- interview_questions (array of 3 tailored technical/behavioral questions)\n"
        "- outreach_message (string, short recruiter outreach message for Naukri/email)\n\n"
        f"JOB DESCRIPTION:\n{json.dumps(jd_summary, ensure_ascii=False)}\n\n"
        f"CANDIDATE PROFILE:\n{json.dumps(profile_summary, ensure_ascii=False)}"
    )


def _extract_json_block(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if brace:
            cleaned = brace.group(1)
    return json.loads(cleaned)


def evaluate_candidate_with_llm(
    job: JobCriteria, ev: CandidateEvaluation, settings: AppSettings
) -> AIEvaluation:
    """Call Gemini or OpenAI to deeply evaluate a candidate and draft interview questions."""
    api_key = settings.llm_api_key.strip()
    if not api_key:
        raise LLMRankerError(
            "No LLM API key configured. Add a Gemini or OpenAI API key in Settings to run AI evaluation."
        )

    provider = settings.llm_provider.strip().lower() or "gemini"
    prompt = _build_prompt(job, ev)

    if provider == "gemini":
        model = settings.llm_model.strip() or "gemini-2.5-flash"
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            f"?key={api_key}"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
        }
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                body = resp.json()
            raw_text = body["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as exc:
            raise LLMRankerError(f"Gemini evaluation failed: {exc}") from exc

    elif provider == "openai":
        model = settings.llm_model.strip() or "gpt-4o-mini"
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload = {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Return structured JSON recruiter evaluations."},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                body = resp.json()
            raw_text = body["choices"][0]["message"]["content"]
        except Exception as exc:
            raise LLMRankerError(f"OpenAI evaluation failed: {exc}") from exc
    else:
        raise LLMRankerError(f"Unsupported LLM provider '{provider}'. Choose 'gemini' or 'openai'.")

    try:
        parsed = _extract_json_block(raw_text)
    except Exception as exc:
        raise LLMRankerError(f"LLM returned invalid JSON: {exc}") from exc

    ai_score = float(max(0.0, min(100.0, float(parsed.get("ai_score", ev.deterministic_score)))))
    return AIEvaluation(
        provider=provider,
        model=model,
        ai_score=round(ai_score, 1),
        summary=str(parsed.get("summary") or "AI evaluation completed."),
        strengths=[str(x) for x in (parsed.get("strengths") or [])][:5],
        gaps=[str(x) for x in (parsed.get("gaps") or [])][:5],
        interview_questions=[str(x) for x in (parsed.get("interview_questions") or [])][:5],
        outreach_message=str(parsed.get("outreach_message") or "") or None,
    )


def apply_ai_evaluation(
    job: JobCriteria, ev: CandidateEvaluation, ai_eval: AIEvaluation
) -> CandidateEvaluation:
    """Blend deterministic score (60%) and AI score (40%) into final_score."""
    blended = round(0.60 * ev.deterministic_score + 0.40 * ai_eval.ai_score, 1)
    if blended >= job.select_threshold:
        auto_decision = DecisionStatus.SELECTED
    elif blended >= job.consider_threshold:
        auto_decision = DecisionStatus.CONSIDER
    else:
        auto_decision = DecisionStatus.REJECTED

    ev.ai_evaluation = ai_eval
    ev.final_score = blended
    ev.auto_decision = auto_decision
    ev.effective_decision = ev.recruiter_decision or auto_decision
    return ev
