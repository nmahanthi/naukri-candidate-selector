"""Parser for uploaded PDF, DOCX, and TXT resumes."""

from __future__ import annotations

import io
import os
import re
from typing import Optional

from docx import Document
from pypdf import PdfReader

from app.ingestors.parsers import parse_ctc_lpa, parse_experience_years, parse_notice_days
from app.models import CandidateProfile
from app.skills_catalog import INDIAN_CITIES, extract_skills_from_text, normalize_location


def extract_text_from_resume(file_bytes: bytes, filename: str) -> str:
    """Extract plain text from PDF, DOCX, or TXT files."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages).strip()
    if lower.endswith(".docx"):
        doc = Document(io.BytesIO(file_bytes))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts).strip()
    if lower.endswith((".txt", ".md")):
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                return file_bytes.decode(enc).strip()
            except UnicodeDecodeError:
                continue
    raise ValueError(f"Unsupported resume format for '{filename}'. Use .pdf, .docx, or .txt.")


def _extract_name(text: str, filename: str) -> str:
    for line in text.splitlines()[:8]:
        cleaned = re.sub(r"[^a-zA-Z\s.]", "", line).strip()
        words = cleaned.split()
        if 1 <= len(words) <= 4 and not any(
            kw in cleaned.lower()
            for kw in ("resume", "curriculum", "vitae", "cv", "profile", "summary", "email", "phone")
        ):
            return cleaned.title()
    stem = os.path.splitext(os.path.basename(filename))[0]
    return re.sub(r"[_\-]+", " ", stem).strip().title() or "Uploaded Candidate"


def _extract_email(text: str) -> Optional[str]:
    match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", text)
    return match.group(0) if match else None


def _extract_phone(text: str) -> Optional[str]:
    match = re.search(r"(?:\+91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}", text)
    return re.sub(r"\s+", "", match.group(0)) if match else None


def _extract_location(text: str) -> Optional[str]:
    locs = _extract_all_locations(text)
    return locs[0] if locs else None


def _extract_all_locations(text: str) -> list[str]:
    lower = text.lower()
    # Record earliest position of each canonical city to preserve resume order (most recent first)
    found_positions: dict[str, int] = {}
    for city in INDIAN_CITIES:
        if city in {"remote", "hybrid", "work from home"}:
            continue
        m = re.search(rf"\b{re.escape(city)}\b", lower)
        if m:
            norm = normalize_location(city).title()
            if norm not in found_positions or m.start() < found_positions[norm]:
                found_positions[norm] = m.start()
    return [city for city, _ in sorted(found_positions.items(), key=lambda kv: kv[1])]


def _extract_experience(text: str) -> Optional[float]:
    patterns = [
        r"(?:total\s+experience|experience|exp)\s*[:\-]\s*(\d+(?:\.\d+)?\s*\+?\s*(?:years?|yrs?)(?:\s*\d+\s*(?:months?|mos?))?)",
        r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[a-zA-Z0-9,&/\-\s]{0,70}?\s+)?experience",
        r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+in\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            parsed = parse_experience_years(m.group(1))
            if parsed is not None:
                return parsed

    # Fallback: estimate span from employment date years (e.g. 2017 - 2026 / Present)
    from datetime import datetime

    exp_sec = re.search(r"(?:professional\s+experience|work\s+experience|experience)\b(.*?)(?:\n(?:education|certifications)\b|$)", text, re.IGNORECASE | re.DOTALL)
    if exp_sec:
        years = [int(y) for y in re.findall(r"\b(19\d{2}|20\d{2})\b", exp_sec.group(1))]
        if years:
            max_yr = datetime.now().year if re.search(r"\b(?:present|current|till\s+date)\b", exp_sec.group(1), re.IGNORECASE) else max(years)
            span = max(0, min(max_yr - min(years), 40))
            if span > 0:
                return float(span)
    return None


def _extract_designation_and_company(text: str, name: str) -> tuple[Optional[str], Optional[str]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    designation: Optional[str] = None
    company: Optional[str] = None

    # Headline under name is often the current designation
    if len(lines) >= 2 and name.lower() not in lines[1].lower() and "@" not in lines[1]:
        if len(lines[1]) <= 95 and not re.search(r"\d{5}", lines[1]):
            designation = lines[1]

    # Look inside Experience section for first company & role
    exp_idx = next(
        (i for i, ln in enumerate(lines) if re.match(r"^(?:professional\s+experience|work\s+experience|experience)\b", ln, re.IGNORECASE)),
        None,
    )
    if exp_idx is not None and exp_idx + 1 < len(lines):
        comp_line = lines[exp_idx + 1]
        comp_clean = re.sub(r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}.*$", "", comp_line).strip(" |–-")
        if comp_clean and len(comp_clean) <= 80:
            company = comp_clean
        if exp_idx + 2 < len(lines) and not designation:
            role_line = lines[exp_idx + 2]
            if len(role_line) <= 80 and not role_line.startswith(("•", "-", "*")):
                designation = role_line
    return designation, company


def _extract_education(text: str) -> Optional[str]:
    edu_sec = re.search(r"(?:^|\n)EDUCATION\b(.*)", text, re.IGNORECASE | re.DOTALL)
    search_area = edu_sec.group(1) if edu_sec else text
    edu_match = re.search(
        r"\b((?:Bachelor|Master|B\.Tech|B\.E\.?|M\.Tech|M\.E\.?|MCA|BCA|MBA|B\.Sc|M\.Sc|PhD)\b[^\n]{0,100})",
        search_area,
        re.IGNORECASE,
    )
    return edu_match.group(1).strip() if edu_match else None


def _extract_ctc(text: str, kind: str = "current") -> Optional[float]:
    if kind == "expected":
        pat = r"(?:expected\s*(?:ctc|salary)|ectc)\s*[:\-]?\s*([₹inr\s\d.,]+(?:lpa|lakhs?|lacs?|l)?)"
    else:
        pat = r"(?:current\s*(?:ctc|salary)|ctc|salary)\s*[:\-]?\s*([₹inr\s\d.,]+(?:lpa|lakhs?|lacs?|l)?)"
    m = re.search(pat, text, re.IGNORECASE)
    return parse_ctc_lpa(m.group(1)) if m else None


def _extract_notice(text: str) -> Optional[int]:
    m = re.search(
        r"(?:notice\s*period|availability)\s*[:\-]?\s*(immediate(?:\s+joiner)?|\d+\s*(?:days?|months?|mos?|weeks?)|serving\s*notice(?:\s*period)?)",
        text,
        re.IGNORECASE,
    )
    if m:
        return parse_notice_days(m.group(1))
    if re.search(r"\bimmediate\s+joiner\b", text, re.IGNORECASE):
        return 0
    return None


def parse_resume_file(file_bytes: bytes, filename: str) -> CandidateProfile:
    """Parse a single PDF/DOCX/TXT resume into a structured CandidateProfile."""
    text = extract_text_from_resume(file_bytes, filename)
    if not text:
        raise ValueError(f"Could not extract any readable text from '{filename}'.")

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    headline = lines[1][:160] if len(lines) > 1 else lines[0][:160]
    name = _extract_name(text, filename)
    designation, company = _extract_designation_and_company(text, name)
    locations = _extract_all_locations(text)

    return CandidateProfile(
        source="resume_upload",
        name=name,
        email=_extract_email(text),
        phone=_extract_phone(text),
        current_designation=designation,
        current_company=company,
        experience_years=_extract_experience(text),
        current_ctc_lpa=_extract_ctc(text, "current"),
        expected_ctc_lpa=_extract_ctc(text, "expected"),
        notice_period_days=_extract_notice(text),
        current_location=locations[0] if locations else None,
        preferred_locations=locations,
        skills=extract_skills_from_text(text),
        education=_extract_education(text),
        resume_headline=headline,
        resume_text=text[:50000],
    )
