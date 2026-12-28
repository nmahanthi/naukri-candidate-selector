from pathlib import Path

from fastapi.testclient import TestClient

from app.engine.jd_parser import SAMPLE_JD_TEMPLATES, parse_job_description
from app.engine.scorer import score_candidates
from app.ingestors.resume_parser import parse_resume_file
from app.main import create_app
from app.models import DecisionStatus

SAMPLE_M365_CV_TEXT = """PRIYA MENON
Microsoft 365 Administrator | Messaging & Collaboration Specialist
+91 9000012345 | priya.menon@example.com | linkedin.com/in/priya-menon
PROFESSIONAL SUMMARY
Microsoft 365 and Messaging & Collaboration specialist with 9+ years of enterprise support, administration, and escalation experience across Exchange Online, Exchange Hybrid, Outlook, Mail Flow, Recipient Management, and Migrations. Skilled in the Exchange Admin Center, Microsoft 365 Admin Center, and Entra portal, with working knowledge of Microsoft Purview and Defender for Office 365. Consistently resolves Severity A / P1 escalations for Premier customers within SLA, drives root-cause analysis with Product Engineering, and mentors L1/L2 engineers through triages and knowledge-base content.
CORE TECHNICAL SKILLS
Messaging & Collaboration: Exchange Online, Exchange Hybrid, Exchange On-Premises, Outlook, Mail Flow / Transport, Microsoft Teams, SharePoint Online
Administration: Exchange Admin Center (EAC), Microsoft 365 Admin Center, Azure / Entra Portal, Recipient Management, License Assignment, Mailbox Provisioning & Holds
Migrations & Recovery: On-Premises to Exchange Online Migration, Hybrid Migration, eDiscovery, Mailbox Data Recovery
Employee Experience (Viva): Viva Glint, Viva Insights
Security & Compliance: Microsoft Purview (DLP, Information Protection, eDiscovery, Audit), Microsoft Defender for Office 365, Entra ID (Azure AD), Conditional Access, SPF / DKIM / DMARC, Anti-Phishing / Anti-Spam Policies
Governance & Compliance: Retention & Sensitivity Labels, Data Classification, Litigation Hold, Journaling, Mailbox Auditing, eDiscovery (Standard & Premium)
Frameworks: Zero Trust Security, Defense-in-Depth (working knowledge)
Support & Escalation: Severity A / P1 & P2 Handling, SLA Management, Root-Cause Analysis (RCA), CFL Escalations, Service Incident (IcM) Management, VSO with Product Engineering, Live Bridge Coordination
Diagnostics & Tooling: Log & Trace Analysis, Message Trace, Test Connectivity / Remote Connectivity Analyzer, Telemetry & Diagnostics, KB Authoring, Triage
PROFESSIONAL EXPERIENCE
Contoso Cloud India Pvt. Ltd. 15 Jul 2024 – 31 Jul 2026
Technical Support Engineer (SE)
• Delivered enterprise-level Exchange Online support to Premier customers on complex, business-critical escalations.
• Supported Microsoft Purview Information Protection and DLP policies across Exchange Online, SharePoint Online, and Teams.
• Troubleshot Microsoft Defender for Office 365 policies, alerts, and incidents, along with Conditional Access and Entra ID role assignments.
Northwind Technologies 17 Apr 2023 – 24 Jun 2024
Sr. System Engineer – Messaging Specialist & Lead
• Applied retention policies and sensitivity labels, and ran Audit log searches and PowerShell-based reports for compliance and legal teams.
• Investigated suspicious mailbox and sign-in activity using KQL and Entra ID logs.
Fabrikam Support, Pune 17 Mar 2020 – 17 Sep 2021
Subject Matter Expert – Premier Support
Adventure Works, Mumbai Dec 2018 – 11 Mar 2020
Technical Consultant – Premier Support
Tailspin IT Services 06 Nov 2017 – 20 Dec 2018
Executive – IT Support Engineer
CERTIFICATIONS
• Microsoft Certified: Azure Fundamentals (AZ-900)
EDUCATION
Bachelor of Engineering – Electronics & Telecommunication | University of Mumbai | 2013 – 2017
"""


def test_m365_cv_extraction_and_jd_validation(tmp_path: Path):
    cand = parse_resume_file(SAMPLE_M365_CV_TEXT.encode("utf-8"), "Priya_Menon_CV.txt")

    assert cand.name == "Priya Menon"
    assert cand.email == "priya.menon@example.com"
    assert cand.phone == "+919000012345"
    assert cand.experience_years == 9.0
    assert cand.current_company == "Contoso Cloud India Pvt. Ltd."
    assert "Microsoft 365 Administrator" in (cand.current_designation or "")
    assert "Bachelor of Engineering" in (cand.education or "")
    assert "Pune" in cand.preferred_locations and "Mumbai" in cand.preferred_locations

    expected_skills = {
        "microsoft 365",
        "exchange online",
        "exchange hybrid",
        "microsoft teams",
        "sharepoint online",
        "entra id",
        "conditional access",
        "microsoft purview",
        "dlp",
        "ediscovery",
        "defender for office 365",
        "powershell",
        "kql",
        "zero trust",
        "az-900",
    }
    assert expected_skills.issubset(set(cand.skills))

    # 1. Validate against matching M365 Administrator JD
    m365_jd = parse_job_description(
        """
        Role: Senior Microsoft 365 & Exchange Online Administrator
        Location: Mumbai, Pune (Hybrid)
        Experience: 7 - 11 years
        Notice Period: 30 Days
        Required Skills:
        - Microsoft 365, Exchange Online, Exchange Hybrid, Microsoft Teams, SharePoint Online
        - Entra ID (Azure AD), Conditional Access, Microsoft Purview, DLP, eDiscovery
        - Microsoft Defender for Office 365, SPF/DKIM/DMARC, PowerShell
        Nice to Have:
        - Zero Trust, AZ-900, Viva, SLA Management, RCA
        """
    )
    assert "MBA" not in m365_jd.education_keywords
    m365_eval = score_candidates(m365_jd, [cand])[0]
    assert m365_eval.effective_decision == DecisionStatus.SELECTED
    assert m365_eval.final_score >= 85.0
    assert len(m365_eval.missing_must_have) == 0

    # 2. Validate against non-matching Python Backend JD
    python_jd = parse_job_description(SAMPLE_JD_TEMPLATES[0]["raw_jd"])
    py_eval = score_candidates(python_jd, [cand])[0]
    assert py_eval.effective_decision == DecisionStatus.REJECTED
    assert py_eval.final_score < 48.0
    assert "python" in py_eval.missing_must_have
    assert "fastapi" in py_eval.missing_must_have

    # 3. Validate upload + evaluation via FastAPI endpoint
    app = create_app(db_path=tmp_path / "cv_val.db")
    client = TestClient(app)
    saved_job = client.post("/api/jobs", json=m365_jd.model_dump()).json()
    up = client.post(
        "/api/candidates/upload-resumes",
        files={"files": ("Priya_Menon_CV.txt", SAMPLE_M365_CV_TEXT.encode("utf-8"), "text/plain")},
    )
    assert up.status_code == 200
    assert up.json()["imported_count"] == 1

    ev_res = client.post("/api/evaluate", json={"job_id": saved_job["id"], "use_ai_for_top_n": 0})
    assert ev_res.status_code == 200
    assert ev_res.json()["summary"]["selected"] == 1


def test_custom_m365_migration_skills_match_resume_text():
    """Ensure manually entered multi-word migration skills match CV text even outside KNOWN_SKILLS."""
    cand = parse_resume_file(SAMPLE_M365_CV_TEXT.encode("utf-8"), "Priya_Menon_CV.txt")
    jd = parse_job_description(
        """
        Kaara Info Systems
        Microsoft 365 Migration Consultant
        Experience: 8-12 Years
        Location: Remote
        """
    )
    assert jd.title == "Microsoft 365 Migration Consultant"
    jd.must_have_skills = [
        "m365",
        "exchange online",
        "exchange migrations",
        "on-premises to exchange online migration",
        "hybrid migration",
        "ediscovery",
        "mailbox data recovery",
    ]
    ev = score_candidates(jd, [cand])[0]
    assert ev.breakdown.must_have_score == 100.0
    assert len(ev.missing_must_have) == 0
    assert ev.effective_decision == DecisionStatus.SELECTED
    assert ev.breakdown.responsibility_score > 0
    assert len(ev.jd_evidence) >= len(jd.must_have_skills)
    assert any(item.evidence for item in ev.jd_evidence if item.status == "matched")
