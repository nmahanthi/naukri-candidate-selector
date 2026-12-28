"""Parser for Naukri Resdex CSV/Excel exports and shortlist workbook exporter."""

from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, List, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from app.ingestors.parsers import (
    parse_ctc_lpa,
    parse_experience_years,
    parse_locations_field,
    parse_notice_days,
    parse_skills_field,
)
from app.models import CandidateEvaluation, CandidateProfile, DecisionStatus

# Map normalized column header -> canonical CandidateProfile field
HEADER_MAP: Dict[str, str] = {
    "name": "name",
    "candidate name": "name",
    "full name": "name",
    "applicant name": "name",
    "email": "email",
    "email id": "email",
    "email address": "email",
    "mobile": "phone",
    "mobile no": "phone",
    "mobile number": "phone",
    "phone": "phone",
    "contact": "phone",
    "contact number": "phone",
    "naukri id": "naukri_profile_id",
    "profile id": "naukri_profile_id",
    "candidate id": "naukri_profile_id",
    "resdex id": "naukri_profile_id",
    "profile url": "naukri_profile_url",
    "naukri url": "naukri_profile_url",
    "naukri profile link": "naukri_profile_url",
    "resume link": "naukri_profile_url",
    "current designation": "current_designation",
    "designation": "current_designation",
    "current role": "current_designation",
    "job title": "current_designation",
    "current company": "current_company",
    "company": "current_company",
    "employer": "current_company",
    "current employer": "current_company",
    "organization": "current_company",
    "total experience": "experience",
    "experience": "experience",
    "work experience": "experience",
    "exp": "experience",
    "total exp": "experience",
    "current ctc": "current_ctc",
    "ctc": "current_ctc",
    "current salary": "current_ctc",
    "annual salary": "current_ctc",
    "expected ctc": "expected_ctc",
    "expected salary": "expected_ctc",
    "notice period": "notice_period",
    "notice": "notice_period",
    "availability": "notice_period",
    "current location": "current_location",
    "location": "current_location",
    "city": "current_location",
    "preferred location": "preferred_locations",
    "preferred locations": "preferred_locations",
    "key skills": "skills",
    "skills": "skills",
    "technical skills": "skills",
    "it skills": "skills",
    "education": "education",
    "highest qualification": "education",
    "qualification": "education",
    "degree": "education",
    "resume headline": "resume_headline",
    "headline": "resume_headline",
    "profile summary": "resume_headline",
    "summary": "resume_text",
    "resume text": "resume_text",
    "last active": "last_active",
    "last modified": "last_active",
    "updated on": "last_active",
}


def _normalize_header(header: Any) -> str:
    text = re.sub(r"[_\-]+", " ", str(header or "").strip().lower())
    text = re.sub(r"\s+", " ", text)
    return text


def _map_row_dict(raw_row: Dict[str, Any]) -> Dict[str, Any]:
    mapped: Dict[str, Any] = {}
    for col, val in raw_row.items():
        norm = _normalize_header(col)
        target = HEADER_MAP.get(norm)
        if not target:
            # Fuzzy fallback matching
            if "skill" in norm:
                target = "skills"
            elif "notice" in norm:
                target = "notice_period"
            elif "expected" in norm and ("ctc" in norm or "salary" in norm):
                target = "expected_ctc"
            elif "ctc" in norm or "salary" in norm:
                target = "current_ctc"
            elif "exp" in norm:
                target = "experience"
            elif "preferred" in norm and "loc" in norm:
                target = "preferred_locations"
            elif "loc" in norm or norm == "city":
                target = "current_location"
            elif "headline" in norm or "summary" in norm:
                target = "resume_headline"
            elif "email" in norm:
                target = "email"
            elif "phone" in norm or "mobile" in norm:
                target = "phone"
            elif "name" in norm:
                target = "name"

        if target and (target not in mapped or not mapped[target]):
            mapped[target] = val
    return mapped


def _row_to_candidate(raw_row: Dict[str, Any], index: int) -> CandidateProfile:
    m = _map_row_dict(raw_row)
    name = str(m.get("name") or f"Naukri Candidate #{index + 1}").strip()
    headline = str(m.get("resume_headline") or "").strip() or None
    resume_text = str(m.get("resume_text") or "").strip() or None
    designation = str(m.get("current_designation") or "").strip() or None
    extra_skill_text = " ".join(filter(None, [headline, designation, resume_text]))

    exp_raw = str(m.get("experience") or "").strip() or None
    curr_ctc_raw = str(m.get("current_ctc") or "").strip() or None
    exp_ctc_raw = str(m.get("expected_ctc") or "").strip() or None
    notice_raw = str(m.get("notice_period") or "").strip() or None

    return CandidateProfile(
        source="naukri_export",
        naukri_profile_id=str(m.get("naukri_profile_id") or "").strip() or None,
        naukri_profile_url=str(m.get("naukri_profile_url") or "").strip() or None,
        name=name,
        email=str(m.get("email") or "").strip() or None,
        phone=str(m.get("phone") or "").strip() or None,
        current_designation=designation,
        current_company=str(m.get("current_company") or "").strip() or None,
        experience_years=parse_experience_years(m.get("experience")),
        experience_raw=exp_raw,
        current_ctc_lpa=parse_ctc_lpa(m.get("current_ctc")),
        expected_ctc_lpa=parse_ctc_lpa(m.get("expected_ctc")),
        ctc_raw=curr_ctc_raw or exp_ctc_raw,
        notice_period_days=parse_notice_days(m.get("notice_period")),
        notice_period_raw=notice_raw,
        current_location=str(m.get("current_location") or "").strip() or None,
        preferred_locations=parse_locations_field(m.get("preferred_locations")),
        skills=parse_skills_field(m.get("skills"), extra_text=extra_skill_text),
        education=str(m.get("education") or "").strip() or None,
        resume_headline=headline,
        resume_text=resume_text,
        last_active=str(m.get("last_active") or "").strip() or None,
        raw_payload={str(k): ("" if v is None else str(v)) for k, v in raw_row.items()},
    )


def parse_naukri_export(file_bytes: bytes, filename: str) -> Tuple[List[CandidateProfile], List[str]]:
    """Parse CSV or XLSX Naukri export file into CandidateProfile objects."""
    lower_name = filename.lower()
    warnings: List[str] = []
    rows: List[Dict[str, Any]] = []

    if lower_name.endswith(".csv"):
        decoded = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                decoded = file_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if decoded is None:
            raise ValueError("Unable to decode CSV file with supported encodings.")

        reader = csv.DictReader(io.StringIO(decoded))
        for row in reader:
            if any(str(v or "").strip() for v in row.values()):
                rows.append(row)

    elif lower_name.endswith((".xlsx", ".xlsm")):
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return [], ["Uploaded Excel workbook is empty."]

        # Find first row that looks like a header row (at least 2 non-empty cells)
        header_idx = 0
        for idx, row_vals in enumerate(all_rows[:10]):
            non_empty = [c for c in row_vals if c is not None and str(c).strip()]
            if len(non_empty) >= 2:
                header_idx = idx
                break

        headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(all_rows[header_idx])]
        for row_vals in all_rows[header_idx + 1 :]:
            if not any(c is not None and str(c).strip() for c in row_vals):
                continue
            row_dict = {headers[i]: (row_vals[i] if i < len(row_vals) else None) for i in range(len(headers))}
            rows.append(row_dict)
    else:
        raise ValueError("Unsupported Naukri export format. Please upload .csv or .xlsx.")

    if not rows:
        warnings.append("No candidate rows were found in the uploaded file.")
        return [], warnings

    candidates = [_row_to_candidate(r, i) for i, r in enumerate(rows)]
    return candidates, warnings


TEMPLATE_HEADERS = [
    "Candidate Name",
    "Email",
    "Mobile",
    "Current Designation",
    "Current Company",
    "Total Experience",
    "Current CTC",
    "Expected CTC",
    "Notice Period",
    "Current Location",
    "Preferred Location",
    "Key Skills",
    "Education",
    "Resume Headline",
    "Profile URL",
    "Last Active",
]

TEMPLATE_SAMPLE_ROWS = [
    [
        "Aarav Sharma",
        "aarav.sharma@example.com",
        "+91-9876543210",
        "Senior Python Developer",
        "FinStack Technologies",
        "5 Years 4 Months",
        "18 LPA",
        "22 LPA",
        "30 Days",
        "Bengaluru",
        "Bengaluru, Remote",
        "Python, FastAPI, PostgreSQL, Docker, AWS, Redis, REST APIs, Microservices",
        "B.Tech Computer Science",
        "Senior Backend Engineer specializing in scalable FastAPI & AWS microservices",
        "https://www.naukri.com/mnjuser/profile/sample-001",
        "Active Today",
    ],
    [
        "Priya Nair",
        "priya.nair@example.com",
        "+91-9811122233",
        "Backend Software Engineer",
        "CloudPulse India",
        "3 Years 6 Months",
        "13.5 LPA",
        "17 LPA",
        "Immediate",
        "Pune",
        "Bengaluru, Pune, Hyderabad",
        "Python, Django, FastAPI, PostgreSQL, Kubernetes, CI/CD, Git",
        "B.E. Information Technology",
        "Immediate joiner Python/FastAPI engineer with Kubernetes experience",
        "https://www.naukri.com/mnjuser/profile/sample-002",
        "Active 2 days ago",
    ],
]


def build_naukri_template_csv() -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerows(TEMPLATE_SAMPLE_ROWS)
    return buf.getvalue().encode("utf-8-sig")


def build_naukri_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Naukri Resdex Export"
    ws.append(TEMPLATE_HEADERS)
    for row in TEMPLATE_SAMPLE_ROWS:
        ws.append(row)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 4, 14), 42)
    ws.freeze_panes = "A2"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_evaluations_csv(evaluations: List[CandidateEvaluation]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Rank",
        "Decision",
        "Final Score",
        "Deterministic Score",
        "AI Score",
        "Candidate Name",
        "Email",
        "Phone",
        "Designation",
        "Company",
        "Experience (Yrs)",
        "Current CTC (LPA)",
        "Expected CTC (LPA)",
        "Notice Period (Days)",
        "Location",
        "Matched Must-Have Skills",
        "Missing Must-Have Skills",
        "Matched Nice-to-Have Skills",
        "Match Reasons",
        "Risk Flags",
        "Recruiter Notes",
        "Source",
        "Naukri Profile URL",
    ])
    for idx, ev in enumerate(evaluations, start=1):
        c = ev.candidate
        writer.writerow([
            idx,
            ev.effective_decision.value.upper(),
            ev.final_score,
            ev.deterministic_score,
            ev.ai_evaluation.ai_score if ev.ai_evaluation else "",
            c.name,
            c.email or "",
            c.phone or "",
            c.current_designation or "",
            c.current_company or "",
            c.experience_years if c.experience_years is not None else "",
            c.current_ctc_lpa if c.current_ctc_lpa is not None else "",
            c.expected_ctc_lpa if c.expected_ctc_lpa is not None else "",
            c.notice_period_days if c.notice_period_days is not None else "",
            c.current_location or "",
            ", ".join(ev.matched_must_have),
            ", ".join(ev.missing_must_have),
            ", ".join(ev.matched_nice_to_have),
            " | ".join(ev.match_reasons),
            " | ".join(ev.risk_flags),
            ev.recruiter_notes,
            c.source,
            c.naukri_profile_url or "",
        ])
    return buf.getvalue().encode("utf-8-sig")


def export_evaluations_xlsx(evaluations: List[CandidateEvaluation], job_title: str) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Shortlisted Candidates"

    headers = [
        "Rank",
        "Decision",
        "Final Score",
        "Det. Score",
        "AI Score",
        "Candidate Name",
        "Email",
        "Phone",
        "Current Role",
        "Company",
        "Exp (Yrs)",
        "Current CTC (LPA)",
        "Expected CTC (LPA)",
        "Notice (Days)",
        "Location",
        "Matched Must-Have",
        "Missing Must-Have",
        "Match Summary",
        "Risks / Gaps",
        "Recruiter Notes",
        "Profile URL",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    status_fills = {
        DecisionStatus.SELECTED: PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid"),
        DecisionStatus.CONSIDER: PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid"),
        DecisionStatus.REJECTED: PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid"),
    }

    for idx, ev in enumerate(evaluations, start=1):
        c = ev.candidate
        row = [
            idx,
            ev.effective_decision.value.upper(),
            ev.final_score,
            ev.deterministic_score,
            ev.ai_evaluation.ai_score if ev.ai_evaluation else "",
            c.name,
            c.email or "",
            c.phone or "",
            c.current_designation or "",
            c.current_company or "",
            c.experience_years if c.experience_years is not None else "",
            c.current_ctc_lpa if c.current_ctc_lpa is not None else "",
            c.expected_ctc_lpa if c.expected_ctc_lpa is not None else "",
            c.notice_period_days if c.notice_period_days is not None else "",
            c.current_location or "",
            ", ".join(ev.matched_must_have),
            ", ".join(ev.missing_must_have),
            " | ".join(ev.match_reasons),
            " | ".join(ev.risk_flags),
            ev.recruiter_notes,
            c.naukri_profile_url or "",
        ]
        ws.append(row)
        decision_cell = ws.cell(row=idx + 1, column=2)
        decision_cell.fill = status_fills[ev.effective_decision]
        decision_cell.font = Font(bold=True)

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 45)
    ws.freeze_panes = "A2"

    # Add a summary sheet
    meta = wb.create_sheet("Run Summary")
    meta.append(["Job Title", job_title])
    meta.append(["Total Evaluated", len(evaluations)])
    meta.append(["Selected", sum(1 for e in evaluations if e.effective_decision == DecisionStatus.SELECTED)])
    meta.append(["Consider", sum(1 for e in evaluations if e.effective_decision == DecisionStatus.CONSIDER)])
    meta.append(["Rejected", sum(1 for e in evaluations if e.effective_decision == DecisionStatus.REJECTED)])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
