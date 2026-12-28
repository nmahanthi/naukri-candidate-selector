import io

import pytest
from docx import Document

from app.ingestors.naukri_connector import (
    NaukriResdexConnector,
    PortalConnectorError,
    SampleNaukriPortalConnector,
)
from app.ingestors.naukri_export import build_naukri_template_xlsx, parse_naukri_export
from app.ingestors.parsers import parse_ctc_lpa, parse_experience_years, parse_notice_days
from app.ingestors.resume_parser import parse_resume_file
from app.models import AppSettings, NaukriSearchRequest


def test_naukri_field_normalizers():
    assert parse_experience_years("4 Years 6 Months") == 4.5
    assert parse_experience_years("Fresher") == 0.0
    assert parse_ctc_lpa("14.5 LPA") == 14.5
    assert parse_ctc_lpa("18,00,000") == 18.0
    assert parse_notice_days("Immediate Joiner") == 0
    assert parse_notice_days("0 Days") == 0
    assert parse_notice_days("30 Days") == 30
    assert parse_notice_days("2 Months") == 60
    assert parse_notice_days("15 Days") == 15


def test_parse_naukri_csv_and_xlsx_exports():
    csv_data = (
        "Candidate Name,Email,Total Experience,Current CTC,Expected CTC,Notice Period,Current Location,Key Skills\n"
        "Kiran Rao,kiran@example.com,5 Years,16 LPA,20 LPA,15 Days,Bangalore,\"Python, FastAPI, PostgreSQL, Docker\"\n"
    ).encode("utf-8")
    candidates, warnings = parse_naukri_export(csv_data, "resdex_export.csv")
    assert not warnings
    assert len(candidates) == 1
    c = candidates[0]
    assert c.name == "Kiran Rao"
    assert c.experience_years == 5.0
    assert c.current_ctc_lpa == 16.0
    assert c.expected_ctc_lpa == 20.0
    assert c.notice_period_days == 15
    assert "fastapi" in c.skills

    # Also verify our generated XLSX template parses cleanly
    xlsx_bytes = build_naukri_template_xlsx()
    xlsx_cands, xlsx_warn = parse_naukri_export(xlsx_bytes, "template.xlsx")
    assert not xlsx_warn
    assert len(xlsx_cands) == 2
    assert xlsx_cands[0].name == "Aarav Sharma"


def test_parse_docx_resume():
    doc = Document()
    doc.add_paragraph("Ankita Verma")
    doc.add_paragraph("Email: ankita.verma@example.com | Mobile: +91-9876501234")
    doc.add_paragraph("Total Experience: 4.5 Years | Current Location: Pune")
    doc.add_paragraph("Current CTC: 14 LPA | Expected CTC: 18 LPA | Notice Period: 30 Days")
    doc.add_paragraph("Skills: Python, FastAPI, ReactJS, PostgreSQL, Docker, AWS")
    buf = io.BytesIO()
    doc.save(buf)

    cand = parse_resume_file(buf.getvalue(), "ankita_resume.docx")
    assert cand.name == "Ankita Verma"
    assert cand.email == "ankita.verma@example.com"
    assert cand.experience_years == 4.5
    assert cand.current_ctc_lpa == 14.0
    assert cand.expected_ctc_lpa == 18.0
    assert cand.notice_period_days == 30
    assert cand.current_location == "Pune"
    assert {"python", "fastapi", "react", "postgresql"}.issubset(set(cand.skills))


def test_connectors():
    sample = SampleNaukriPortalConnector()
    assert sample.is_configured()
    python_cands = sample.search_candidates(
        NaukriSearchRequest(keywords=["FastAPI"], max_notice_days=30, limit=10)
    )
    assert len(python_cands) >= 2
    assert all((c.notice_period_days or 0) <= 30 for c in python_cands)

    official = NaukriResdexConnector(AppSettings())
    assert not official.is_configured()
    with pytest.raises(PortalConnectorError):
        official.search_candidates(NaukriSearchRequest(keywords=["Python"]))
