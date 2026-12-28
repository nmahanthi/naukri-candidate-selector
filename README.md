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

## Deploying from GitHub (Render / Railway / Docker)

GitHub Pages only serves static sites and cannot run Python/FastAPI, so deploy directly from this GitHub repository to any Python or container host:

### Option 1: Render (Free Tier via `render.yaml`)
1. Go to [Render Dashboard](https://dashboard.render.com/) &rarr; **New +** &rarr; **Blueprint** (or **Web Service**).
2. Connect your GitHub repo `nmahanthi/naukri-candidate-selector` (Render auto-detects `render.yaml`).
3. Click **Apply** — Render installs `requirements.txt`, starts `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and checks `/api/health`.
4. *(Optional)* Add `LLM_API_KEY` (`LLM_PROVIDER=gemini`) or Naukri Resdex credentials under **Environment**.

### Option 2: Railway (`Procfile` / `Dockerfile`)
1. In [Railway](https://railway.app/), choose **New Project &rarr; Deploy from GitHub repo** and select `nmahanthi/naukri-candidate-selector`.
2. Railway automatically uses the `Dockerfile` or `Procfile` and exposes a public URL.

### Option 3: Local or Cloud Docker
```bash
docker build -t naukri-candidate-selector .
docker run -p 8000:8000 naukri-candidate-selector
```

