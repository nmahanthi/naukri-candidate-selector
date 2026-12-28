"""Automatic Job Description parser and built-in Indian tech JD templates."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from app.ingestors.parsers import parse_ctc_lpa, parse_notice_days
from app.models import JobCriteria
from app.skills_catalog import (
    INDIAN_CITIES,
    deduplicate_skills,
    extract_skills_from_text,
    normalize_location,
)

EDUCATION_PATTERNS: List[str] = [
    "b.tech",
    "b.e",
    "m.tech",
    "mca",
    "bca",
    "b.sc",
    "m.sc",
    "mba",
    "phd",
    "computer science",
]


def _extract_title(raw_jd: str, explicit_title: Optional[str]) -> str:
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()
    non_empty = [re.sub(r"^[#*\-\s\x7f]+", "", ln).strip() for ln in raw_jd.splitlines() if ln.strip()]
    for idx, cleaned in enumerate(non_empty[:5]):
        m = re.match(r"^(?:job\s*title|role|position|title)\s*[:\-]\s*(.+)$", cleaned, re.IGNORECASE)
        if m:
            return m.group(1).strip()[:100]
    if non_empty:
        first = non_empty[0]
        # If line 1 looks like a company name and line 2 looks like a job title, prefer line 2
        if (
            len(non_empty) >= 2
            and re.search(r"\b(?:systems|technologies|tech|pvt|ltd|inc|solutions|consulting|services|corp)\b", first, re.IGNORECASE)
            and len(non_empty[1]) <= 90
            and not re.match(r"^(?:experience|location|role\s+purpose|about)\b", non_empty[1], re.IGNORECASE)
        ):
            return non_empty[1]
        if len(first) <= 90:
            return first
    return "Untitled Role"


def _split_required_preferred(raw_jd: str) -> Tuple[str, str]:
    """Split JD into required vs. nice-to-have sections when explicit headings exist."""
    lines = raw_jd.splitlines()
    req_lines: List[str] = []
    pref_lines: List[str] = []
    mode = "req"

    for line in lines:
        low = line.strip().lower()
        if re.match(r"^(?:nice\s*to\s*have|good\s*to\s*have|preferred|bonus|plus|optional)\b", low):
            mode = "pref"
            continue
        if re.match(r"^(?:must\s*have|required|mandatory|responsibilities|qualifications|skills)\b", low):
            mode = "req"
        if mode == "pref":
            pref_lines.append(line)
        else:
            req_lines.append(line)

    return "\n".join(req_lines), "\n".join(pref_lines)


def _extract_experience_range(raw_jd: str) -> Tuple[float, float]:
    # Range: "3 - 6 years", "4 to 7 yrs"
    range_match = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)",
        raw_jd,
        re.IGNORECASE,
    )
    if range_match:
        lo = float(range_match.group(1))
        hi = float(range_match.group(2))
        return min(lo, hi), max(lo, hi)

    # Minimum: "4+ years", "minimum 3 years"
    min_match = re.search(
        r"(?:minimum|min\.?|at\s*least)?\s*(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)|(?:minimum|min\.?|at\s*least)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)",
        raw_jd,
        re.IGNORECASE,
    )
    if min_match:
        val = float(min_match.group(1) or min_match.group(2))
        return val, round(val + 4.0, 1)

    return 0.0, 15.0


def _extract_locations(raw_jd: str) -> Tuple[List[str], bool]:
    lower = raw_jd.lower()
    remote_allowed = bool(re.search(r"\b(?:remote|work\s+from\s+home|wfh|hybrid)\b", lower))
    found: List[str] = []
    for city in INDIAN_CITIES:
        if city in {"remote", "work from home", "hybrid"}:
            continue
        if re.search(rf"\b{re.escape(city)}\b", lower):
            norm = normalize_location(city).title()
            if norm not in found:
                found.append(norm)
    return found, remote_allowed


def _extract_max_notice(raw_jd: str) -> Optional[int]:
    m = re.search(
        r"(?:notice\s*period|joining\s*time|availability)\s*[:\-]?\s*(?:up\s*to|max\.?|within|immediate\s*to)?\s*(immediate|\d+\s*(?:days?|months?|mos?|weeks?))",
        raw_jd,
        re.IGNORECASE,
    )
    if m:
        return parse_notice_days(m.group(1))
    if re.search(r"\bimmediate\s*joiner\b", raw_jd, re.IGNORECASE):
        return 15
    return None


def _extract_max_ctc(raw_jd: str) -> Optional[float]:
    # Range: "18 - 25 LPA" -> max 25.0
    range_m = re.search(
        r"(?:ctc|salary|budget|compensation|package)\s*[:\-]?\s*(?:inr|rs\.?|₹)?\s*\d+(?:\.\d+)?\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?|lacs?)",
        raw_jd,
        re.IGNORECASE,
    )
    if range_m:
        return float(range_m.group(1))

    single_m = re.search(
        r"(?:up\s*to|max\.?|budget|ctc|salary|package)\s*[:\-]?\s*(?:up\s*to\s*)?(?:inr|rs\.?|₹)?\s*(\d+(?:\.\d+)?\s*(?:lpa|lakhs?|lacs?))",
        raw_jd,
        re.IGNORECASE,
    )
    if single_m:
        return parse_ctc_lpa(single_m.group(1))
    return None


def extract_jd_responsibilities(raw_jd: str, title: Optional[str] = None) -> List[str]:
    """Extract substantive requirement and responsibility lines from the full JD."""
    items: List[str] = []
    seen: set[str] = set()
    title_low = (title or "").strip().lower()
    skip_prefixes = (
        "job title:",
        "role:",
        "position:",
        "title:",
        "location:",
        "experience:",
        "ctc:",
        "salary:",
        "budget:",
        "notice period:",
        "key responsibilities",
        "responsibilities",
        "required skills",
        "requirements",
        "must have",
        "good to have",
        "nice to have",
        "preferred",
        "role purpose",
        "candidate profile",
        "qualifications",
    )

    for idx, raw_line in enumerate(raw_jd.splitlines()):
        cleaned = re.sub(r"^[\s•\-\*\x7f\u2022\d.)]+", "", raw_line).strip()
        if not cleaned or len(cleaned) < 12:
            continue
        low = cleaned.lower().rstrip(":")
        if title_low and low == title_low:
            continue
        # Skip short company header on the very first line
        if idx == 0 and len(cleaned.split()) <= 5 and not raw_line.lstrip().startswith(("•", "-", "*", "\x7f")):
            continue
        if any(low == p or low.startswith(p + " ") and len(low) <= len(p) + 2 for p in skip_prefixes):
            continue
        if re.match(r"^(?:role|location|experience|ctc|salary|budget|notice\s*period)\s*[:\-]", low):
            continue
        # Skip pure 1-2 word company/section headers
        if len(cleaned.split()) < 3:
            continue
        key = low
        if key not in seen:
            seen.add(key)
            items.append(cleaned)
        if len(items) >= 18:
            break
    return items


def parse_job_description(raw_jd: str, title: Optional[str] = None) -> JobCriteria:
    """Parse a raw Job Description into structured JobCriteria."""
    req_section, pref_section = _split_required_preferred(raw_jd)
    req_skills = extract_skills_from_text(req_section)
    pref_skills = extract_skills_from_text(pref_section)

    # Remove skills from nice-to-have if already in must-have
    req_set = set(req_skills)
    pref_skills = [s for s in pref_skills if s not in req_set]

    # If no explicit preferred section existed and many skills were found, keep top 7 must-have & rest nice-to-have
    if not pref_section.strip() and len(req_skills) > 7:
        pref_skills = req_skills[7:]
        req_skills = req_skills[:7]

    min_exp, max_exp = _extract_experience_range(raw_jd)
    locations, remote_allowed = _extract_locations(raw_jd)
    max_notice = _extract_max_notice(raw_jd)
    max_ctc = _extract_max_ctc(raw_jd)

    lower = raw_jd.lower()
    edu_keywords = [
        kw.upper() if len(kw) <= 5 else kw.title()
        for kw in EDUCATION_PATTERNS
        if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", lower)
    ]

    extracted_title = _extract_title(raw_jd, title)
    return JobCriteria(
        title=extracted_title,
        raw_jd=raw_jd.strip(),
        must_have_skills=deduplicate_skills(req_skills),
        nice_to_have_skills=deduplicate_skills(pref_skills),
        responsibilities=extract_jd_responsibilities(raw_jd, extracted_title),
        min_experience_years=min_exp,
        max_experience_years=max_exp,
        preferred_locations=locations,
        remote_allowed=remote_allowed,
        max_notice_days=max_notice,
        max_ctc_lpa=max_ctc,
        education_keywords=edu_keywords,
    )


SAMPLE_JD_TEMPLATES: List[Dict[str, str]] = [
    {
        "id": "python_fastapi",
        "title": "Senior Python / FastAPI Backend Engineer",
        "raw_jd": (
            "Role: Senior Python / FastAPI Backend Engineer\n"
            "Location: Bengaluru (Hybrid / Remote flexible)\n"
            "Experience: 3 - 7 years\n"
            "Budget / CTC: Up to 26 LPA\n"
            "Notice Period: Immediate to 30 Days\n\n"
            "Required Skills:\n"
            "- Strong production experience in Python, FastAPI, and REST APIs\n"
            "- Deep knowledge of PostgreSQL, Redis, Docker, and Microservices architecture\n"
            "- Cloud deployment experience with AWS and CI/CD pipelines\n"
            "- Automated testing with Pytest\n\n"
            "Good to Have:\n"
            "- Kubernetes, Kafka, Generative AI / LLM or RAG integration experience\n"
            "- B.Tech / B.E. in Computer Science or equivalent\n"
        ),
    },
    {
        "id": "fullstack_react_node",
        "title": "Full-Stack React + TypeScript + Node.js Developer",
        "raw_jd": (
            "Role: Full-Stack React + TypeScript + Node.js Developer\n"
            "Location: Pune, Bengaluru (Hybrid)\n"
            "Experience: 3 - 6 years\n"
            "CTC: 16 - 24 LPA\n"
            "Notice Period: Up to 30 Days\n\n"
            "Must Have:\n"
            "- React, TypeScript, Node.js, PostgreSQL, REST APIs, Tailwind CSS\n"
            "- Docker and AWS deployment familiarity\n\n"
            "Preferred:\n"
            "- Next.js, GraphQL, Redis, CI/CD\n"
        ),
    },
    {
        "id": "genai_engineer",
        "title": "Applied AI / GenAI Engineer (Python + RAG)",
        "raw_jd": (
            "Role: Applied AI / GenAI Engineer\n"
            "Location: Bengaluru, Hyderabad (Remote allowed)\n"
            "Experience: 3 - 6 years\n"
            "Budget: Up to 28 LPA\n"
            "Notice Period: Up to 45 Days\n\n"
            "Required:\n"
            "- Python, FastAPI, Generative AI, LLM, RAG, LangChain, Docker\n"
            "- Experience deploying ML/NLP services using PyTorch or Elasticsearch\n\n"
            "Nice to Have:\n"
            "- Kubernetes, AWS, Microservices, React\n"
        ),
    },
]
