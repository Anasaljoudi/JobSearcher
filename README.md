# Job Radar AI

AI-powered UX/UI job discovery and ranking platform built for interaction designers and junior creatives.

Automatically:
- scrapes jobs
- filters irrelevant roles
- scores opportunities using Gemini AI
- ranks jobs by career fit
- sends daily email digests
- tracks applications through a Streamlit dashboard

---

# Features

## AI Job Scoring
Uses Gemini AI to evaluate:
- UX relevance
- junior friendliness
- innovation potential
- technical creativity
- research alignment
- overall career fit

---

## Smart Filtering

Filters jobs by:
- Sweden
- Denmark
- Remote
- UX/UI
- Interaction Design
- Product Design
- Junior-friendly roles

Automatically removes:
- senior jobs
- management roles
- sales/marketing
- unrelated engineering positions

---

## Streamlit Dashboard

Interactive dashboard with:
- save jobs
- favorite jobs
- application status tracking
- fit score visualization
- job filtering
- recent jobs
- direct apply links

---

## Automated Email Reports

Daily AI-generated digest:
- top 10 matching jobs
- jobs posted within 24 hours
- fit reasoning
- direct links

---

# Tech Stack

- Python
- Streamlit
- SQLite
- Gemini API
- Playwright
- GitHub Actions

---

# Project Structure

```bash
app.py                # Streamlit dashboard
scraper.py            # Job scraping engine
scorer.py             # Gemini AI scoring engine
email_report.py       # Automated email digest
profile.py            # Candidate profile/preferences
templates/            # Resume templates
.github/workflows/    # Automation pipelines
```

---

# Local Setup

## Clone Repository

```bash
git clone https://github.com/Anasaljoudi/JobSearcher.git

cd JobSearcher
```

## Create Virtual Environment

```bash
python3 -m venv venv

source venv/bin/activate
```

## Install Dependencies

```bash
pip install -r requirements.txt

playwright install
```

---

# Environment Variables

Create:

```bash
.streamlit/secrets.toml
```

Add:

```toml
GEMINI_API_KEY = "your_key"

GMAIL_USER = "your_email"

GMAIL_APP_PASSWORD = "your_gmail_app_password"
```

---

# Run Application

```bash
streamlit run app.py
```

---

# Run Scraper

```bash
python scraper.py
```

---

# Run AI Scoring

```bash
python scorer.py
```

---

# Send Email Digest

```bash
python email_report.py
```

---

# Automation

GitHub Actions automatically:
- scrape jobs daily
- score jobs using Gemini AI
- send email reports

No local machine required.

---

# Future Improvements

- semantic vector search
- recruiter detection
- salary extraction
- auto-apply assistant
- company blacklist
- PostgreSQL migration
- browser extension
- LinkedIn integrations

---

# Author

Anas Aljoudi

Interaction Designer & AI-focused UX Researcher

Portfolio:
https://anasaljoudi.com

LinkedIn:
https://linkedin.com/in/anasaljoudi
