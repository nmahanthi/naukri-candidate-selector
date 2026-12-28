# Naukri Candidate Selector

A full-stack FastAPI + interactive web dashboard for selecting, scoring, and shortlisting candidates from **Naukri** against a **Job Description (JD)**.

## Key Features
- **Job Description Parser**: Automatically extracts role title, must-have vs. nice-to-have skills (with Indian tech alias normalization like `ReactJS` → `react`, `K8s` → `kubernetes`), experience range, preferred cities (e.g., `Bangalore` ↔ `Bengaluru`), max CTC budget (LPA), and max notice period.
- **Multiple Naukri Candidate Sources**:
  - **Naukri Resdex CSV / Excel Uploads** (with downloadable sample templates).
  - **Multi-file Resume Uploads** (`.pdf`, `.docx`, `.txt`) with automatic field extraction.
  - **Built-in Sample Naukri Portal Feed** (12 realistic Indian tech candidate profiles for immediate testing).
  - **Pluggable Official Naukri Recruiter / Resdex API Connector** (configurable in Settings).
- **Hybrid Scoring Engine**:
  - **Offline Deterministic + TF-IDF Semantic Scoring**: Weighted evaluation across Must-Have Skills, Nice-to-Have Skills, Experience Fit, TF-IDF Semantic Relevance, Location/Remote Fit, Notice Period, and CTC Budget — works 100% locally without any API keys.
  - **Optional AI Deep Evaluation (Gemini / OpenAI)**: Generates AI fit scores, strengths, gaps, tailored interview questions, and draft candidate outreach messages.
- **Shortlist & Export**: Filter by decision (`Selected`, `Consider`, `Rejected`), override decisions, add recruiter notes, and export formatted **Excel (`.xlsx`)** or **CSV** shortlists.

## Quick Start

```powershell
# 1. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Run the app
python run.py
```

Then open `http://127.0.0.1:8000` in your browser.

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
