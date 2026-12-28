from app.engine.jd_parser import parse_job_description
from app.engine.llm_ranker import apply_ai_evaluation
from app.engine.scorer import score_candidates
from app.models import AIEvaluation, CandidateProfile, DecisionStatus


def test_jd_parser_extracts_structured_criteria():
    jd_text = """
    Role: Senior Python Backend Developer
    Location: Bangalore (Hybrid)
    Experience: 4 - 7 years
    CTC: Up to 25 LPA
    Notice Period: 30 Days

    Required Skills:
    Python, FastAPI, PostgreSQL, Docker, AWS

    Nice to Have:
    Kubernetes, Redis
    """
    criteria = parse_job_description(jd_text)
    assert criteria.title == "Senior Python Backend Developer"
    assert criteria.min_experience_years == 4.0
    assert criteria.max_experience_years == 7.0
    assert criteria.max_ctc_lpa == 25.0
    assert criteria.max_notice_days == 30
    assert "Bengaluru" in criteria.preferred_locations
    assert criteria.remote_allowed is True
    assert {"python", "fastapi", "postgresql", "docker", "aws"}.issubset(set(criteria.must_have_skills))
    assert {"kubernetes", "redis"}.issubset(set(criteria.nice_to_have_skills))


def test_scorer_ranks_strong_match_above_mismatch():
    jd = parse_job_description(
        """
        Role: Python FastAPI Engineer
        Location: Bengaluru
        Experience: 3 - 6 years
        Budget: Up to 24 LPA
        Notice Period: 30 Days
        Required: Python, FastAPI, PostgreSQL, Docker, AWS
        Preferred: Redis, Kubernetes
        """
    )

    strong = CandidateProfile(
        id="c1",
        name="Strong Match",
        current_designation="Senior Python Engineer",
        experience_years=4.5,
        current_ctc_lpa=17.0,
        expected_ctc_lpa=21.0,
        notice_period_days=15,
        current_location="Bangalore",
        skills=["Python", "FastAPI", "PostgreSQL", "Docker", "AWS", "Redis"],
        resume_headline="Senior Python FastAPI PostgreSQL microservices engineer on AWS",
    )

    weak = CandidateProfile(
        id="c2",
        name="Mismatch Candidate",
        current_designation="Manual QA Tester",
        experience_years=1.0,
        current_ctc_lpa=25.0,
        expected_ctc_lpa=32.0,
        notice_period_days=90,
        current_location="Kolkata",
        skills=["Excel", "Jira"],
        resume_headline="Manual QA tester looking for software testing roles",
    )

    evals = score_candidates(jd, [weak, strong])
    assert evals[0].candidate_id == "c1"
    assert evals[0].final_score > 75.0
    assert evals[0].effective_decision == DecisionStatus.SELECTED
    assert evals[1].candidate_id == "c2"
    assert evals[1].effective_decision == DecisionStatus.REJECTED


def test_apply_ai_evaluation_blends_score():
    jd = parse_job_description("Role: Python Engineer\nRequired: Python, FastAPI")
    cand = CandidateProfile(id="c1", name="Test Dev", skills=["Python", "FastAPI"], experience_years=4.0)
    ev = score_candidates(jd, [cand])[0]
    det = ev.deterministic_score

    ai = AIEvaluation(
        provider="gemini",
        model="gemini-2.5-flash",
        ai_score=90.0,
        summary="Great fit.",
        strengths=["Strong FastAPI"],
        gaps=[],
        interview_questions=["Explain async in FastAPI."],
    )
    updated = apply_ai_evaluation(jd, ev, ai)
    expected = round(0.60 * det + 0.40 * 90.0, 1)
    assert updated.final_score == expected
    assert updated.ai_evaluation is not None
