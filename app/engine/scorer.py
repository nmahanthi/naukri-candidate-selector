"""Deterministic + TF-IDF semantic candidate scoring engine."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List, Set, Tuple

from app.engine.jd_parser import extract_jd_responsibilities
from app.models import (
    CandidateEvaluation,
    CandidateProfile,
    DecisionStatus,
    JobCriteria,
    RequirementEvidence,
    ScoreBreakdown,
)
from app.skills_catalog import (
    deduplicate_skills,
    extract_skills_from_text,
    normalize_location,
    normalize_skill,
)

STOPWORDS: Set[str] = {
    "a", "an", "the", "and", "or", "in", "on", "of", "for", "to", "with", "by", "as",
    "at", "from", "is", "are", "be", "this", "that", "will", "should", "must", "have",
    "has", "good", "strong", "experience", "years", "year", "yrs", "role", "job", "work",
    "team", "using", "skills", "knowledge", "required", "preferred", "nice", "candidate",
}


def _tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9+#.]{2,}", text.lower())
    return [t for t in tokens if t not in STOPWORDS]


def compute_tfidf_similarities(jd_text: str, candidate_texts: List[str]) -> List[float]:
    """Compute pure-Python TF-IDF cosine similarity between JD and each candidate text."""
    if not jd_text.strip() or not candidate_texts:
        return [0.0] * len(candidate_texts)

    docs = [_tokenize(jd_text)] + [_tokenize(t) for t in candidate_texts]
    num_docs = len(docs)
    df: Counter[str] = Counter()
    for doc in docs:
        for tok in set(doc):
            df[tok] += 1

    def vectorize(tokens: List[str]) -> Dict[str, float]:
        if not tokens:
            return {}
        tf = Counter(tokens)
        total = len(tokens)
        vec: Dict[str, float] = {}
        for tok, cnt in tf.items():
            idf = math.log((1.0 + num_docs) / (1.0 + df[tok])) + 1.0
            vec[tok] = (cnt / total) * idf
        return vec

    def cosine(v1: Dict[str, float], v2: Dict[str, float]) -> float:
        if not v1 or not v2:
            return 0.0
        dot = sum(val * v2.get(k, 0.0) for k, val in v1.items())
        n1 = math.sqrt(sum(v * v for v in v1.values()))
        n2 = math.sqrt(sum(v * v for v in v2.values()))
        if n1 == 0.0 or n2 == 0.0:
            return 0.0
        return dot / (n1 * n2)

    jd_vec = vectorize(docs[0])
    return [cosine(jd_vec, vectorize(doc)) for doc in docs[1:]]


def _candidate_skill_set(candidate: CandidateProfile) -> Set[str]:
    direct = deduplicate_skills(candidate.skills)
    extra = " ".join(
        filter(
            None,
            [
                candidate.current_designation,
                candidate.resume_headline,
                candidate.resume_text,
            ],
        )
    )
    inferred = extract_skills_from_text(extra)
    return set(direct) | set(inferred)


def _candidate_search_text(candidate: CandidateProfile) -> str:
    return " ".join(
        filter(
            None,
            [
                candidate.current_designation,
                candidate.current_company,
                candidate.resume_headline,
                " ".join(candidate.skills),
                candidate.education,
                candidate.resume_text,
            ],
        )
    ).lower()


def _stem_token(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _skill_matches_candidate(
    raw_skill: str, norm_skill: str, cand_skills: Set[str], cand_text_lower: str, cand_stemmed_tokens: Set[str]
) -> bool:
    if norm_skill in cand_skills:
        return True

    # Direct or plural-tolerant phrase check in candidate's full text
    for variant in {raw_skill.strip().lower(), norm_skill}:
        if not variant:
            continue
        escaped = re.escape(variant)
        if re.search(rf"(?<![a-z0-9_]){escaped}s?(?![a-z0-9_])", cand_text_lower):
            return True

    # Token-level check for multi-word custom skills (e.g. "onedrive and teams migrations", "exchange migrations")
    tokens = [
        _stem_token(t)
        for t in re.findall(r"[a-z0-9+#.]{2,}", norm_skill)
        if t not in {"and", "or", "to", "for", "of", "with", "in", "on", "the"}
    ]
    if len(tokens) >= 2 and all(t in cand_stemmed_tokens for t in tokens):
        return True

    return False


def _score_skills(
    required: List[str],
    cand_skills: Set[str],
    cand_text_lower: str = "",
) -> Tuple[float, List[str], List[str]]:
    norm_req = deduplicate_skills(required)
    if not norm_req:
        return 100.0, [], []

    cand_stemmed_tokens = {
        _stem_token(t) for t in re.findall(r"[a-z0-9+#.]{2,}", cand_text_lower)
    } | {_stem_token(t) for s in cand_skills for t in re.findall(r"[a-z0-9+#.]{2,}", s)}

    matched: List[str] = []
    missing: List[str] = []
    for raw_s in required:
        norm_s = normalize_skill(raw_s)
        if not norm_s or norm_s in matched or norm_s in missing:
            continue
        if _skill_matches_candidate(raw_s, norm_s, cand_skills, cand_text_lower, cand_stemmed_tokens):
            matched.append(norm_s)
        else:
            missing.append(norm_s)

    total = len(matched) + len(missing)
    score = (len(matched) / total) * 100.0 if total else 100.0
    return round(score, 1), matched, missing


def _score_experience(
    exp: float | None, min_exp: float, max_exp: float
) -> Tuple[float, str | None, str | None]:
    if exp is None:
        return 50.0, None, "Total experience not mentioned in profile"
    if min_exp <= exp <= max_exp:
        return 100.0, f"Experience {exp:.1f} yrs fits {min_exp:.0f}-{max_exp:.0f} yrs target", None
    if exp < min_exp:
        gap = min_exp - exp
        if gap <= 1.0:
            return 78.0, None, f"Slightly under target experience ({exp:.1f} vs {min_exp:.0f}+ yrs)"
        score = max(10.0, 75.0 - gap * 20.0)
        return round(score, 1), None, f"Below minimum experience ({exp:.1f} vs {min_exp:.0f}+ yrs)"
    # Overqualified check
    excess = exp - max_exp
    if excess <= 2.0:
        return 85.0, f"{exp:.1f} yrs experience (slightly senior to {max_exp:.0f} yrs cap)", None
    score = max(50.0, 85.0 - (excess - 2.0) * 8.0)
    return round(score, 1), None, f"Potentially overqualified ({exp:.1f} vs {max_exp:.0f} yrs max)"


def _score_location(
    candidate: CandidateProfile, preferred_locations: List[str], remote_allowed: bool
) -> Tuple[float, str | None, str | None]:
    if not preferred_locations:
        return 100.0, None, None

    target_locs = {normalize_location(loc) for loc in preferred_locations if loc.strip()}
    curr = normalize_location(candidate.current_location or "")
    pref = {normalize_location(p) for p in candidate.preferred_locations if p.strip()}

    if curr and curr in target_locs:
        return 100.0, f"Currently in {candidate.current_location}", None
    if pref & target_locs:
        return 90.0, f"Open to relocating ({', '.join(candidate.preferred_locations)})", None
    if remote_allowed and ("remote" in pref or not curr):
        return 95.0, "Remote-compatible profile", None
    if remote_allowed:
        return 75.0, "Remote role (different current city)", None
    if not curr and not pref:
        return 55.0, None, "Location not specified"
    return 30.0, None, f"Location mismatch ({candidate.current_location or 'Unknown'})"


def _score_notice(
    notice_days: int | None, max_notice_days: int | None
) -> Tuple[float, str | None, str | None]:
    if notice_days is None:
        return 55.0, None, "Notice period not specified"
    if notice_days == 0:
        return 100.0, "Immediate joiner", None

    if max_notice_days is not None:
        if notice_days <= max_notice_days:
            return 100.0, f"Notice period ({notice_days} days) meets {max_notice_days}-day limit", None
        excess = notice_days - max_notice_days
        if excess <= 15:
            return 65.0, None, f"Notice period ({notice_days} days) slightly above {max_notice_days} days"
        return max(15.0, 55.0 - excess * 0.7), None, f"Long notice period ({notice_days} vs {max_notice_days} days max)"

    # No explicit cap in JD
    if notice_days <= 30:
        return 95.0, f"Short notice period ({notice_days} days)", None
    if notice_days <= 60:
        return 70.0, None, f"Moderate notice period ({notice_days} days)"
    return 40.0, None, f"Long notice period ({notice_days} days)"


def _score_ctc(
    candidate: CandidateProfile, max_ctc_lpa: float | None
) -> Tuple[float, str | None, str | None]:
    if max_ctc_lpa is None:
        return 100.0, None, None

    est_ctc = candidate.expected_ctc_lpa
    if est_ctc is None and candidate.current_ctc_lpa is not None:
        est_ctc = round(candidate.current_ctc_lpa * 1.25, 1)

    if est_ctc is None:
        return 60.0, None, "CTC expectation not disclosed"

    if est_ctc <= max_ctc_lpa:
        return 100.0, f"CTC (~{est_ctc:.1f} LPA) within {max_ctc_lpa:.1f} LPA budget", None
    ratio = (est_ctc - max_ctc_lpa) / max(max_ctc_lpa, 1.0)
    if ratio <= 0.15:
        return 65.0, None, f"Expected CTC ({est_ctc:.1f} LPA) slightly above {max_ctc_lpa:.1f} LPA budget"
    return max(15.0, round(60.0 - ratio * 100.0, 1)), None, (
        f"Expected CTC ({est_ctc:.1f} LPA) exceeds {max_ctc_lpa:.1f} LPA budget"
    )


def _split_cv_lines(candidate: CandidateProfile) -> List[str]:
    """Break the complete CV into clean, readable lines for evidence extraction."""
    raw_lines: List[str] = []
    if candidate.resume_headline:
        raw_lines.append(candidate.resume_headline)
    if candidate.current_designation:
        raw_lines.append(
            f"{candidate.current_designation}"
            + (f" at {candidate.current_company}" if candidate.current_company else "")
        )
    if candidate.resume_text:
        raw_lines.extend(candidate.resume_text.splitlines())
    elif candidate.skills:
        raw_lines.append("Skills: " + ", ".join(candidate.skills))

    cleaned: List[str] = []
    seen: Set[str] = set()
    for ln in raw_lines:
        s = re.sub(r"\s+", " ", ln.strip(" \t•\x7f-*"))
        if len(s) < 6:
            continue
        low = s.lower()
        if low not in seen:
            seen.add(low)
            cleaned.append(s)
    return cleaned


def _meaningful_stems(text: str) -> List[str]:
    extra_stop = STOPWORDS | {
        "execute", "perform", "manage", "handle", "work", "hands", "hands-on",
        "strong", "ability", "independently", "projects", "project", "environment",
        "environments", "activities", "tools", "looking", "experienced", "consultant",
    }
    return [
        _stem_token(t)
        for t in re.findall(r"[a-z0-9+#.]{2,}", text.lower())
        if t not in extra_stop
    ]


def _score_responsibilities_and_evidence(
    job: JobCriteria,
    candidate: CandidateProfile,
    cand_skills: Set[str],
    matched_must: List[str],
    missing_must: List[str],
) -> Tuple[float, List[RequirementEvidence]]:
    """Evaluate every JD must-have skill and responsibility against the complete CV."""
    cv_lines = _split_cv_lines(candidate)
    cv_line_stems = [(ln, set(_meaningful_stems(ln)), ln.lower()) for ln in cv_lines]
    all_cv_stems = set(_meaningful_stems(_candidate_search_text(candidate)))

    evidence_list: List[RequirementEvidence] = []

    # 1. Evidence for each Must-Have Skill across the entire CV
    for skill in matched_must:
        skill_stems = set(_meaningful_stems(skill))
        matching_lines: List[str] = []
        for ln, ln_stems, ln_low in cv_line_stems:
            if skill in ln_low or (skill_stems and skill_stems.issubset(ln_stems)):
                matching_lines.append(ln[:200])
                if len(matching_lines) >= 2:
                    break
        evidence_list.append(
            RequirementEvidence(
                requirement=skill,
                category="skill",
                status="matched",
                score=100.0,
                evidence=matching_lines,
            )
        )

    for skill in missing_must:
        evidence_list.append(
            RequirementEvidence(
                requirement=skill,
                category="skill",
                status="missing",
                score=0.0,
                evidence=[],
            )
        )

    # 2. Full-CV alignment against every JD responsibility / requirement bullet
    responsibilities = job.responsibilities or extract_jd_responsibilities(job.raw_jd, job.title)
    if not responsibilities:
        return (100.0 if not matched_must and not missing_must else round((len(matched_must) / max(len(matched_must) + len(missing_must), 1)) * 100.0, 1)), evidence_list

    resp_scores: List[float] = []
    for req in responsibilities:
        req_stems = _meaningful_stems(req)
        if not req_stems:
            continue
        req_set = set(req_stems)

        # Global CV coverage of this JD requirement
        global_overlap = len(req_set & all_cv_stems) / len(req_set)

        # Best single/top CV lines supporting this JD requirement
        scored_lines: List[Tuple[float, str]] = []
        for ln, ln_stems, _ in cv_line_stems:
            overlap = len(req_set & ln_stems)
            if overlap == 0:
                continue
            line_ratio = overlap / len(req_set)
            scored_lines.append((line_ratio, ln[:220]))

        scored_lines.sort(key=lambda x: x[0], reverse=True)
        top_evidence = [ln for _, ln in scored_lines[:2]]
        best_line_ratio = scored_lines[0][0] if scored_lines else 0.0

        # Blend global CV coverage (60%) + best single-line proof (40%)
        req_score = round(min(100.0, (0.60 * global_overlap + 0.40 * best_line_ratio) * 115.0), 1)
        if req_score >= 65.0:
            status = "matched"
        elif req_score >= 35.0:
            status = "partial"
        else:
            status = "missing"

        resp_scores.append(req_score)
        evidence_list.append(
            RequirementEvidence(
                requirement=req,
                category="responsibility",
                status=status,
                score=req_score,
                evidence=top_evidence,
            )
        )

    avg_resp_score = round(sum(resp_scores) / len(resp_scores), 1) if resp_scores else 100.0
    return avg_resp_score, evidence_list


def score_candidates(job: JobCriteria, candidates: List[CandidateProfile]) -> List[CandidateEvaluation]:
    """Score and rank all candidates against JobCriteria."""
    jd_corpus_text = " ".join(
        filter(
            None,
            [
                job.title,
                " ".join(job.must_have_skills),
                " ".join(job.nice_to_have_skills),
                job.raw_jd,
            ],
        )
    )
    cand_texts = [
        " ".join(
            filter(
                None,
                [
                    c.current_designation,
                    c.current_company,
                    c.resume_headline,
                    " ".join(c.skills),
                    c.education,
                    c.resume_text,
                ],
            )
        )
        for c in candidates
    ]
    sims = compute_tfidf_similarities(jd_corpus_text, cand_texts)

    w = job.weights
    evaluations: List[CandidateEvaluation] = []

    for candidate, raw_sim in zip(candidates, sims):
        cand_skills = _candidate_skill_set(candidate)
        cand_text_lower = _candidate_search_text(candidate)
        must_score, matched_must, missing_must = _score_skills(
            job.must_have_skills, cand_skills, cand_text_lower
        )
        nice_score, matched_nice, _ = _score_skills(
            job.nice_to_have_skills, cand_skills, cand_text_lower
        )
        resp_score, jd_evidence = _score_responsibilities_and_evidence(
            job, candidate, cand_skills, matched_must, missing_must
        )
        exp_score, exp_reason, exp_risk = _score_experience(
            candidate.experience_years, job.min_experience_years, job.max_experience_years
        )
        loc_score, loc_reason, loc_risk = _score_location(
            candidate, job.preferred_locations, job.remote_allowed
        )
        notice_score, notice_reason, notice_risk = _score_notice(
            candidate.notice_period_days, job.max_notice_days
        )
        ctc_score, ctc_reason, ctc_risk = _score_ctc(candidate, job.max_ctc_lpa)
        semantic_score = round(min(100.0, raw_sim * 190.0), 1)

        has_resps = bool(job.responsibilities or extract_jd_responsibilities(job.raw_jd, job.title))

        # Normalize active weights so optional empty criteria don't distort score
        weighted_parts: List[Tuple[float, float]] = [
            (w.must_have_skills if job.must_have_skills else 0.0, must_score),
            (w.nice_to_have_skills if job.nice_to_have_skills else 0.0, nice_score),
            (w.responsibility_alignment if has_resps else 0.0, resp_score),
            (w.experience, exp_score),
            (w.semantic_relevance, semantic_score),
            (w.location if job.preferred_locations else 0.0, loc_score),
            (w.notice_period, notice_score),
            (w.ctc_fit if job.max_ctc_lpa is not None else 0.0, ctc_score),
        ]
        total_weight = sum(wt for wt, _ in weighted_parts)
        if total_weight <= 0:
            det_score = semantic_score
        else:
            det_score = round(sum(wt * val for wt, val in weighted_parts) / total_weight, 1)

        # Auto decision logic with must-have coverage guardrail
        if det_score >= job.select_threshold:
            auto_decision = DecisionStatus.SELECTED
        elif det_score >= job.consider_threshold:
            auto_decision = DecisionStatus.CONSIDER
        else:
            auto_decision = DecisionStatus.REJECTED

        if job.must_have_skills:
            must_ratio = len(matched_must) / len(deduplicate_skills(job.must_have_skills))
            if must_ratio < 0.45 and auto_decision == DecisionStatus.SELECTED:
                auto_decision = DecisionStatus.CONSIDER

        reasons: List[str] = []
        risks: List[str] = []
        if matched_must:
            reasons.append(f"Matches {len(matched_must)}/{len(matched_must) + len(missing_must)} core skills: {', '.join(matched_must[:5])}")
        if has_resps:
            reasons.append(f"Full-CV JD responsibility alignment: {resp_score}%")
        if matched_nice:
            reasons.append(f"Bonus skills: {', '.join(matched_nice[:4])}")
        for r in (exp_reason, loc_reason, notice_reason, ctc_reason):
            if r:
                reasons.append(r)

        if missing_must:
            risks.append(f"Missing required skills: {', '.join(missing_must[:5])}")
        for rk in (exp_risk, loc_risk, notice_risk, ctc_risk):
            if rk:
                risks.append(rk)

        evaluations.append(
            CandidateEvaluation(
                candidate_id=candidate.id or "",
                job_id=job.id or "",
                candidate=candidate,
                deterministic_score=det_score,
                final_score=det_score,
                auto_decision=auto_decision,
                effective_decision=auto_decision,
                matched_must_have=matched_must,
                missing_must_have=missing_must,
                matched_nice_to_have=matched_nice,
                breakdown=ScoreBreakdown(
                    must_have_score=must_score,
                    nice_to_have_score=nice_score,
                    responsibility_score=resp_score,
                    experience_score=exp_score,
                    semantic_score=semantic_score,
                    location_score=loc_score,
                    notice_period_score=notice_score,
                    ctc_score=ctc_score,
                ),
                match_reasons=reasons,
                risk_flags=risks,
                jd_evidence=jd_evidence,
            )
        )

    evaluations.sort(key=lambda e: e.final_score, reverse=True)
    return evaluations
