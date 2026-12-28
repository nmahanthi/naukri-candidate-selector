"""Pluggable Naukri Recruiter / Resdex portal connector + built-in sample dataset."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List

import httpx

from app.ingestors.parsers import (
    parse_ctc_lpa,
    parse_experience_years,
    parse_locations_field,
    parse_notice_days,
    parse_skills_field,
)
from app.models import AppSettings, CandidateProfile, NaukriSearchRequest
from app.skills_catalog import normalize_location, normalize_skill


class PortalConnectorError(RuntimeError):
    """Raised when an official portal connector is unconfigured or fails."""


class BasePortalConnector(ABC):
    connector_name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        ...

    @abstractmethod
    def test_connection(self) -> Dict[str, Any]:
        ...

    @abstractmethod
    def search_candidates(self, query: NaukriSearchRequest) -> List[CandidateProfile]:
        ...


class NaukriResdexConnector(BasePortalConnector):
    """
    Official Naukri Recruiter / Resdex REST API connector.

    Requires enterprise Naukri RMS / Resdex API credentials provided by the user.
    Does not scrape or bypass Naukri authentication or anti-bot controls.
    """

    connector_name = "naukri_resdex_api"

    def __init__(self, settings: AppSettings):
        self.base_url = settings.naukri_api_base_url.strip().rstrip("/")
        self.client_id = settings.naukri_client_id.strip()
        self.client_secret = settings.naukri_client_secret.strip()
        self.access_token = settings.naukri_access_token.strip()

    def is_configured(self) -> bool:
        return bool(self.base_url and (self.access_token or (self.client_id and self.client_secret)))

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        if self.client_id:
            headers["X-Client-Id"] = self.client_id
        if self.client_secret:
            headers["X-Client-Secret"] = self.client_secret
        return headers

    def test_connection(self) -> Dict[str, Any]:
        if not self.is_configured():
            return {
                "configured": False,
                "connected": False,
                "message": (
                    "Naukri Resdex API credentials are not configured. "
                    "Add your enterprise Base URL and Access Token (or Client ID/Secret) in Settings, "
                    "or upload Naukri Resdex CSV/XLSX exports directly."
                ),
            }
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(f"{self.base_url}/health", headers=self._headers())
            return {
                "configured": True,
                "connected": resp.status_code < 400,
                "status_code": resp.status_code,
                "message": f"Naukri API endpoint responded with HTTP {resp.status_code}.",
            }
        except Exception as exc:
            return {
                "configured": True,
                "connected": False,
                "message": f"Failed to reach Naukri API endpoint: {exc}",
            }

    def search_candidates(self, query: NaukriSearchRequest) -> List[CandidateProfile]:
        if not self.is_configured():
            raise PortalConnectorError(
                "Naukri Resdex API credentials are not configured. "
                "Please configure them in Settings or enable sample mode / upload a Naukri CSV/XLSX export."
            )

        payload = {
            "keywords": query.keywords,
            "minExp": query.min_exp_years,
            "maxExp": query.max_exp_years,
            "locations": query.locations,
            "maxNoticeDays": query.max_notice_days,
            "maxCtcLpa": query.max_ctc_lpa,
            "limit": query.limit,
        }
        search_url = (
            self.base_url
            if self.base_url.endswith("/search")
            else f"{self.base_url}/resdex/v1/candidates/search"
        )
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(search_url, json=payload, headers=self._headers())
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise PortalConnectorError(f"Naukri API search failed: {exc}") from exc

        raw_items = data.get("candidates") or data.get("profiles") or data.get("results") or []
        results: List[CandidateProfile] = []
        for idx, item in enumerate(raw_items):
            headline = item.get("resumeHeadline") or item.get("headline")
            designation = item.get("currentDesignation") or item.get("designation")
            results.append(
                CandidateProfile(
                    source="naukri_api",
                    naukri_profile_id=str(item.get("profileId") or item.get("id") or f"NK-{idx+1}"),
                    naukri_profile_url=item.get("profileUrl"),
                    name=item.get("name") or f"Candidate {idx+1}",
                    email=item.get("email"),
                    phone=item.get("phone") or item.get("mobile"),
                    current_designation=designation,
                    current_company=item.get("currentCompany") or item.get("company"),
                    experience_years=parse_experience_years(item.get("totalExperience") or item.get("experience")),
                    current_ctc_lpa=parse_ctc_lpa(item.get("currentCtc")),
                    expected_ctc_lpa=parse_ctc_lpa(item.get("expectedCtc")),
                    notice_period_days=parse_notice_days(item.get("noticePeriod")),
                    current_location=item.get("currentLocation") or item.get("location"),
                    preferred_locations=parse_locations_field(item.get("preferredLocations")),
                    skills=parse_skills_field(item.get("keySkills") or item.get("skills"), extra_text=f"{headline or ''} {designation or ''}"),
                    education=item.get("education"),
                    resume_headline=headline,
                    resume_text=item.get("resumeText") or item.get("summary"),
                    last_active=item.get("lastActive"),
                    raw_payload=item,
                )
            )
        return results


SAMPLE_NAUKRI_PROFILES: List[Dict[str, Any]] = [
    {
        "naukri_profile_id": "NK-RES-90124",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90124",
        "name": "Aarav Sharma",
        "email": "aarav.sharma@samplemail.in",
        "phone": "+91-9876543210",
        "current_designation": "Senior Python Backend Engineer",
        "current_company": "PayFlow Systems",
        "experience_years": 5.4,
        "current_ctc_lpa": 21.0,
        "expected_ctc_lpa": 26.0,
        "notice_period_days": 30,
        "current_location": "Bengaluru",
        "preferred_locations": ["Bengaluru", "Remote"],
        "skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "Kubernetes", "AWS", "Redis", "REST APIs", "Microservices"],
        "education": "B.Tech CSE - NIT Surathkal",
        "resume_headline": "5.4 yrs Python/FastAPI backend architect building high-throughput fintech microservices on AWS & PostgreSQL",
        "last_active": "Active Today",
    },
    {
        "naukri_profile_id": "NK-RES-90125",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90125",
        "name": "Priya Nair",
        "email": "priya.nair@samplemail.in",
        "phone": "+91-9811122334",
        "current_designation": "Software Engineer II (Python)",
        "current_company": "CloudPulse Analytics",
        "experience_years": 4.0,
        "current_ctc_lpa": 15.5,
        "expected_ctc_lpa": 20.0,
        "notice_period_days": 0,
        "current_location": "Bengaluru",
        "preferred_locations": ["Bengaluru", "Pune", "Hyderabad"],
        "skills": ["Python", "FastAPI", "Django", "PostgreSQL", "Docker", "Redis", "Pytest", "CI/CD"],
        "education": "B.E. Computer Science",
        "resume_headline": "Immediate joiner Python & FastAPI engineer experienced in event-driven APIs, PostgreSQL tuning, and Docker",
        "last_active": "Active Today",
    },
    {
        "naukri_profile_id": "NK-RES-90126",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90126",
        "name": "Rohan Kulkarni",
        "email": "rohan.kulkarni@samplemail.in",
        "phone": "+91-9922334455",
        "current_designation": "Full Stack Engineer",
        "current_company": "ShopSwift Commerce",
        "experience_years": 4.5,
        "current_ctc_lpa": 17.0,
        "expected_ctc_lpa": 22.0,
        "notice_period_days": 15,
        "current_location": "Pune",
        "preferred_locations": ["Pune", "Bengaluru", "Hybrid"],
        "skills": ["React", "TypeScript", "Node.js", "Next.js", "PostgreSQL", "Tailwind CSS", "Docker", "AWS"],
        "education": "B.E. IT - COEP Pune",
        "resume_headline": "Full Stack React + TypeScript + Node.js developer with production AWS & PostgreSQL e-commerce experience",
        "last_active": "Active 1 day ago",
    },
    {
        "naukri_profile_id": "NK-RES-90127",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90127",
        "name": "Ananya Iyer",
        "email": "ananya.iyer@samplemail.in",
        "phone": "+91-9740011223",
        "current_designation": "Applied AI / GenAI Engineer",
        "current_company": "NeuroScale Labs",
        "experience_years": 3.8,
        "current_ctc_lpa": 19.0,
        "expected_ctc_lpa": 25.0,
        "notice_period_days": 30,
        "current_location": "Bengaluru",
        "preferred_locations": ["Bengaluru", "Remote"],
        "skills": ["Python", "FastAPI", "Generative AI", "LLM", "RAG", "LangChain", "PyTorch", "Docker", "Elasticsearch"],
        "education": "M.Tech AI - IISc / IIIT",
        "resume_headline": "GenAI & Python engineer building production RAG pipelines, LLM agents, and FastAPI inference services",
        "last_active": "Active Today",
    },
    {
        "naukri_profile_id": "NK-RES-90128",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90128",
        "name": "Vikramaditya Singh",
        "email": "vikram.singh@samplemail.in",
        "phone": "+91-9899887766",
        "current_designation": "Lead Java Microservices Developer",
        "current_company": "CoreBank Digital",
        "experience_years": 7.2,
        "current_ctc_lpa": 28.0,
        "expected_ctc_lpa": 34.0,
        "notice_period_days": 90,
        "current_location": "Gurugram",
        "preferred_locations": ["Gurugram", "Noida", "Delhi"],
        "skills": ["Java", "Spring Boot", "Microservices", "Kafka", "PostgreSQL", "Kubernetes", "AWS", "System Design"],
        "education": "B.Tech IT",
        "resume_headline": "Tech Lead with 7+ yrs in Java Spring Boot, Kafka, distributed banking platforms, 90 days notice (negotiable)",
        "last_active": "Active 3 days ago",
    },
    {
        "naukri_profile_id": "NK-RES-90129",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90129",
        "name": "Sneha Reddy",
        "email": "sneha.reddy@samplemail.in",
        "phone": "+91-9849012345",
        "current_designation": "Python & Data Engineer",
        "current_company": "InsightGrid",
        "experience_years": 5.0,
        "current_ctc_lpa": 18.0,
        "expected_ctc_lpa": 23.0,
        "notice_period_days": 15,
        "current_location": "Hyderabad",
        "preferred_locations": ["Hyderabad", "Bengaluru"],
        "skills": ["Python", "PySpark", "SQL", "Airflow", "Snowflake", "AWS", "FastAPI", "PostgreSQL", "Docker"],
        "education": "B.Tech CSE",
        "resume_headline": "Serving notice period (15 days left) | Python, PySpark, AWS & PostgreSQL data platform engineer",
        "last_active": "Active Today",
    },
    {
        "naukri_profile_id": "NK-RES-90130",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90130",
        "name": "Karthik Subramanian",
        "email": "karthik.s@samplemail.in",
        "phone": "+91-9840123456",
        "current_designation": "DevOps & Platform Engineer",
        "current_company": "InfraEdge",
        "experience_years": 6.0,
        "current_ctc_lpa": 22.0,
        "expected_ctc_lpa": 27.0,
        "notice_period_days": 30,
        "current_location": "Chennai",
        "preferred_locations": ["Chennai", "Bengaluru", "Remote"],
        "skills": ["AWS", "Kubernetes", "Terraform", "Docker", "GitHub Actions", "CI/CD", "Linux", "Prometheus", "Python"],
        "education": "B.E. ECE",
        "resume_headline": "CKA-certified DevOps Engineer managing multi-region EKS clusters, Terraform IaC, and Python automation",
        "last_active": "Active 2 days ago",
    },
    {
        "naukri_profile_id": "NK-RES-90131",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90131",
        "name": "Meera Deshmukh",
        "email": "meera.deshmukh@samplemail.in",
        "phone": "+91-9820098765",
        "current_designation": "Frontend React Developer",
        "current_company": "PixelCraft SaaS",
        "experience_years": 3.2,
        "current_ctc_lpa": 12.0,
        "expected_ctc_lpa": 16.0,
        "notice_period_days": 0,
        "current_location": "Mumbai",
        "preferred_locations": ["Mumbai", "Pune", "Remote"],
        "skills": ["React", "TypeScript", "JavaScript", "Redux", "Tailwind CSS", "Next.js", "HTML", "CSS", "REST APIs"],
        "education": "B.Sc. IT",
        "resume_headline": "Immediate joiner React & TypeScript UI specialist focused on accessible SaaS dashboards",
        "last_active": "Active Today",
    },
    {
        "naukri_profile_id": "NK-RES-90132",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90132",
        "name": "Siddharth Verma",
        "email": "siddharth.v@samplemail.in",
        "phone": "+91-9910055443",
        "current_designation": "Junior Python Developer",
        "current_company": "WebSpark Solutions",
        "experience_years": 1.5,
        "current_ctc_lpa": 6.5,
        "expected_ctc_lpa": 9.0,
        "notice_period_days": 30,
        "current_location": "Noida",
        "preferred_locations": ["Noida", "Gurugram", "Bengaluru"],
        "skills": ["Python", "Flask", "SQL", "MySQL", "Git", "HTML", "CSS"],
        "education": "B.Tech CSE",
        "resume_headline": "Python & Flask developer with 1.5 years experience building internal CRUD apps and SQL reports",
        "last_active": "Active 4 days ago",
    },
    {
        "naukri_profile_id": "NK-RES-90133",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90133",
        "name": "Divya Menon",
        "email": "divya.menon@samplemail.in",
        "phone": "+91-9895011223",
        "current_designation": "Staff Backend Engineer",
        "current_company": "ScaleMart",
        "experience_years": 8.5,
        "current_ctc_lpa": 38.0,
        "expected_ctc_lpa": 46.0,
        "notice_period_days": 60,
        "current_location": "Bengaluru",
        "preferred_locations": ["Bengaluru"],
        "skills": ["Python", "Go", "FastAPI", "PostgreSQL", "Kafka", "Kubernetes", "AWS", "System Design", "Distributed Systems"],
        "education": "B.Tech CSE",
        "resume_headline": "Staff Engineer architecting high-scale Python/Go distributed systems handling 50k RPS",
        "last_active": "Active 1 day ago",
    },
    {
        "naukri_profile_id": "NK-RES-90134",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90134",
        "name": "Arjun Malhotra",
        "email": "arjun.m@samplemail.in",
        "phone": "+91-9818022334",
        "current_designation": "SDET / Automation Engineer",
        "current_company": "QualityFirst Tech",
        "experience_years": 4.2,
        "current_ctc_lpa": 13.0,
        "expected_ctc_lpa": 16.5,
        "notice_period_days": 15,
        "current_location": "Gurugram",
        "preferred_locations": ["Gurugram", "Noida", "Bengaluru"],
        "skills": ["Python", "Pytest", "Playwright", "Selenium", "REST APIs", "CI/CD", "Docker", "Automation Testing"],
        "education": "B.Tech ECE",
        "resume_headline": "SDET building Python + Playwright API and UI automation suites integrated with GitHub Actions",
        "last_active": "Active Today",
    },
    {
        "naukri_profile_id": "NK-RES-90135",
        "naukri_profile_url": "https://www.naukri.com/resdex/profile/NK-RES-90135",
        "name": "Neha Joshi",
        "email": "neha.joshi@samplemail.in",
        "phone": "+91-9765044332",
        "current_designation": "Senior Data Scientist",
        "current_company": "QuantLeap",
        "experience_years": 5.8,
        "current_ctc_lpa": 24.0,
        "expected_ctc_lpa": 30.0,
        "notice_period_days": 45,
        "current_location": "Pune",
        "preferred_locations": ["Pune", "Bengaluru", "Mumbai"],
        "skills": ["Python", "Machine Learning", "Deep Learning", "Natural Language Processing", "Scikit-learn", "Pandas", "NumPy", "SQL", "AWS"],
        "education": "M.Sc. Data Science",
        "resume_headline": "Senior Data Scientist delivering NLP & predictive ML models in production on AWS SageMaker",
        "last_active": "Active 5 days ago",
    },
]


class SampleNaukriPortalConnector(BasePortalConnector):
    """Realistic Naukri Resdex sample portal feed for immediate testing and demo."""

    connector_name = "sample_naukri"

    def is_configured(self) -> bool:
        return True

    def test_connection(self) -> Dict[str, Any]:
        return {
            "configured": True,
            "connected": True,
            "message": f"Built-in Sample Naukri Portal ready ({len(SAMPLE_NAUKRI_PROFILES)} candidate profiles).",
        }

    def search_candidates(self, query: NaukriSearchRequest) -> List[CandidateProfile]:
        results: List[CandidateProfile] = []
        kw_norm = [normalize_skill(k) for k in query.keywords if k.strip()]
        loc_norm = [normalize_location(loc) for loc in query.locations if loc.strip()]

        for raw in SAMPLE_NAUKRI_PROFILES:
            cand_skills = [normalize_skill(s) for s in raw["skills"]]
            haystack = " ".join([
                raw["name"],
                raw["current_designation"],
                raw["resume_headline"],
                " ".join(cand_skills),
            ]).lower()

            if kw_norm:
                if not any(k in cand_skills or k in haystack for k in kw_norm):
                    continue
            if query.min_exp_years is not None and raw["experience_years"] < query.min_exp_years:
                continue
            if query.max_exp_years is not None and raw["experience_years"] > query.max_exp_years:
                continue
            if query.max_notice_days is not None and raw["notice_period_days"] > query.max_notice_days:
                continue
            if query.max_ctc_lpa is not None and raw["expected_ctc_lpa"] > query.max_ctc_lpa:
                continue
            if loc_norm and "remote" not in loc_norm:
                cand_locs = [normalize_location(raw["current_location"])] + [
                    normalize_location(p) for p in raw["preferred_locations"]
                ]
                if not any(l in cand_locs for l in loc_norm):
                    continue

            results.append(
                CandidateProfile(
                    source="sample_naukri",
                    naukri_profile_id=raw["naukri_profile_id"],
                    naukri_profile_url=raw["naukri_profile_url"],
                    name=raw["name"],
                    email=raw["email"],
                    phone=raw["phone"],
                    current_designation=raw["current_designation"],
                    current_company=raw["current_company"],
                    experience_years=raw["experience_years"],
                    experience_raw=f"{raw['experience_years']} Years",
                    current_ctc_lpa=raw["current_ctc_lpa"],
                    expected_ctc_lpa=raw["expected_ctc_lpa"],
                    ctc_raw=f"{raw['current_ctc_lpa']} LPA -> {raw['expected_ctc_lpa']} LPA",
                    notice_period_days=raw["notice_period_days"],
                    notice_period_raw="Immediate" if raw["notice_period_days"] == 0 else f"{raw['notice_period_days']} Days",
                    current_location=raw["current_location"],
                    preferred_locations=raw["preferred_locations"],
                    skills=cand_skills,
                    education=raw["education"],
                    resume_headline=raw["resume_headline"],
                    last_active=raw["last_active"],
                    raw_payload=raw,
                )
            )
            if len(results) >= query.limit:
                break

        return results
