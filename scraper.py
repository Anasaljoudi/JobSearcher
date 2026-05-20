"""
scraper.py — Automated job scraper.

Sources (default run):
  • Glassdoor  — via jobspy
  • Jooble     — REST API

Optional (pass --all, max twice/day to avoid bans):
  • LinkedIn   — via jobspy
  • Indeed     — via jobspy

Usage:
  python scraper.py          # Glassdoor + Jooble
  python scraper.py --all    # + LinkedIn + Indeed
"""

import argparse
import random
import hashlib
import http.client
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone

import pandas as pd
from jobspy import scrape_jobs

# ─── Configuration ────────────────────────────────────────────────────────────
# ─── Configuration ────────────────────────────────────────────────────────────

SEARCH_TERMS = [

    # UX / Interaction Design
    "UX Designer",
    "Interaction Designer",
    "User Experience Designer",
    "UX Researcher",
    "Product Designer",
    "Digital Product Designer",

    # Technical / Hybrid Design
    "Design Engineer",
    "Creative Frontend Developer",
    "Frontend Developer",
    "Frontend Designer",
    "UX Engineer",
    "Creative Technologist",

    # Human Computer Interaction
    "Human Computer Interaction",
    "HCI Designer",
    "Experience Designer",
    "Service Designer",

    # AI + Emerging Technology
    "AI UX Designer",
    "AI Product Designer",
    "Conversational Designer",
    "Multimodal Designer",
    "Spatial Designer",
    "XR Designer",

    # Junior / Internship
    "UX Internship",
    "Interaction Design Internship",
    "Design Internship",
    "Junior UX Designer",
    "Junior Product Designer",
]

LOCATIONS = [
    "Malmö, Sweden",
    "Lund, Sweden",
    "Stockholm, Sweden",
    "Gothenburg, Sweden",

    "Copenhagen, Denmark",
    "Aarhus, Denmark",

    "Remote"
]

HOURS_OLD      = 72
RESULTS_WANTED = 50
DB_PATH        = "jobs.db"

JOOBLE_API_KEY = "ff7e2e25-348b-4588-a2de-fbf0767ffedb"
JOOBLE_HOST    = "jooble.org"

# ── Roles / responsibilities to exclude ───────────────────────────────────────

NEGATIVE_KEYWORDS = [

    # Sales / commercial
    "bdr",
    "sales representative",
    "account executive",
    "account manager",
    "quota",
    "cold calling",
    "cold-calling",

    # Pure engineering only
    "senior backend engineer",
    "principal engineer",
    "devops",
    "infrastructure engineer",
    "site reliability",
    "platform engineer",
    "java developer",
    ".net developer",
    "c++ developer",
    "golang engineer",
]

# ── Seniority: words that indicate overqualified roles ────────────────────────

SENIORITY_KEYWORDS = [
    "senior",
    "sr.",
    " sr ",
    "lead ",
    "lead,",
    "tech lead",
    "principal",
    "head of",
    "director",
    "vp ",
    "vice president",
    "chief",
    "staff designer",
    "staff engineer",
    "manager",
    "associate director",
    "gruppe",
]

# ── Language: signals the role requires Danish or Swedish ─────────────────────

LANGUAGE_BLOCK_PHRASES = [

    # Explicit requirements in English
    "fluent in danish",
    "fluency in danish",
    "danish is a requirement",
    "danish is required",
    "must speak danish",
    "speak danish",
    "written danish",
    "professional danish",
    "danish language skills",
    "communicate in danish",

    "fluent in swedish",
    "fluency in swedish",
    "swedish is a requirement",
    "swedish is required",
    "must speak swedish",
    "speak swedish",
    "written swedish",
    "professional swedish",
    "swedish language skills",
    "communicate in swedish",

    # Native phrases
    "på dansk",
    "danskkundskaber",
    "danskkyndig",
    "dansktalende",

    "på svenska",
    "svenska kunskaper",
    "svensktalande",
]

# ── Foreign language job title indicators ─────────────────────────────────────

FOREIGN_TITLE_WORDS = [

    # Danish
    "udvikler",
    "ingeniør",
    "ansvarlig",
    "leder",
    "konsulent",
    "rådgiver",
    "koordinator",
    "projektleder",
    "teamleder",
    "seniorkonsulent",
    "softwareudvikler",

    # Swedish
    "utvecklare",
    "ingenjör",
    "ansvarig",
    "ledare",
    "konsult",
    "rådgivare",
    "koordinator",
    "projektledare",
    "teamledare",
    "seniorkonsult",
]

# ── Title-level Danish/Swedish words (job is likely advertised in that language)
FOREIGN_TITLE_WORDS = [
    # Danish job-title words
    "udvikler",
    "ingeniør",
    "ansvarlig",
    "leder",
    "konsulent",
    "rådgiver",
    "specialist",   # also English — skip; covered by description
    "koordinator",
    "projektleder",
    "teamleder",
    "seniorkonsulent",
    "softwareudvikler",
    # Swedish job-title words
    "utvecklare",
    "ingenjör",
    "ansvarig",
    "ledare",
    "konsult",
    "rådgivare",
    "koordinator",
    "projektledare",
    "teamledare",
    "seniorkonsult",
]

# ─── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Database ─────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              TEXT PRIMARY KEY,
    title           TEXT,
    company         TEXT,
    location        TEXT,
    job_url         TEXT,
    description     TEXT,
    date_posted     TEXT,
    site            TEXT,
    search_term     TEXT,
    scraped_at      TEXT,
    is_remote       INTEGER,
    job_type        TEXT,
    salary_min      REAL,
    salary_max      REAL,
    salary_currency TEXT,
    source_city     TEXT,
    is_featured     INTEGER
);
"""


def init_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute(SCHEMA)
    
    # Migrations for existing databases
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN source_city TEXT")
    except sqlite3.OperationalError:
        pass
        
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN is_featured INTEGER")
    except sqlite3.OperationalError:
        pass
        
    conn.commit()
    return conn


def _make_id(url: str, title: str, company: str) -> str:
    return hashlib.md5(f"{url}-{title}-{company}".encode()).hexdigest()


def _safe_float(val) -> float | None:
    try:
        return float(val) if val is not None and val == val else None
    except (TypeError, ValueError):
        return None


def save_jobs(conn: sqlite3.Connection, df: pd.DataFrame, search_term: str) -> int:
    """Insert new jobs, skipping exact duplicates. Returns count inserted."""
    if df.empty:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    inserted = 0
    for _, row in df.iterrows():
        job_id = _make_id(
            str(row.get("job_url", "") or ""),
            str(row.get("title", "") or ""),
            str(row.get("company", "") or ""),
        )
        if conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone():
            continue
        conn.execute(
            """INSERT INTO jobs (
                id, title, company, location, job_url, description,
                date_posted, site, search_term, scraped_at,
                is_remote, job_type, salary_min, salary_max, salary_currency,
                source_city, is_featured
               ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id,
                str(row.get("title", "") or ""),
                str(row.get("company", "") or ""),
                str(row.get("location", "") or ""),
                str(row.get("job_url", "") or ""),
                str(row.get("description", "") or ""),
                str(row.get("date_posted", "") or ""),
                str(row.get("site", "") or ""),
                search_term,
                now,
                int(bool(row.get("is_remote"))),
                str(row.get("job_type", "") or ""),
                _safe_float(row.get("min_amount") or row.get("salary_min")),
                _safe_float(row.get("max_amount") or row.get("salary_max")),
                str(row.get("currency", "") or row.get("salary_currency", "") or ""),
                str(row.get("source_city", "") or ""),
                int(bool(row.get("is_featured"))) if "is_featured" in row and row["is_featured"] is not None else 0,
            ),
        )
        inserted += 1
    conn.commit()
    return inserted


# ─── Filtering ────────────────────────────────────────────────────────────────

def _haystack(row: pd.Series, title_only: bool = False) -> str:
    title = str(row.get("title", "") or "").lower()
    desc  = str(row.get("description", "") or "").lower()
    return title if title_only else f"{title} {desc}"


def filter_jobs(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply three independent filter passes and log each count.
    1. Negative role keywords  (title + description)
    2. Seniority keywords      (title only — avoids false positives in job descriptions
                                that say "you don't need to be senior")
    3. Language requirement    (description) + foreign-language title words
    """
    if df.empty:
        return df

    n0 = len(df)

    # Pass 1 — role type
    df = df[df.apply(
        lambda r: not any(kw in _haystack(r) for kw in NEGATIVE_KEYWORDS), axis=1
    )].reset_index(drop=True)
    log.info("  ✂  Role filter:     %d → %d", n0, len(df))

    n1 = len(df)

    # Pass 2 — seniority (title only, so "senior" in a description like
    # "no senior experience required" doesn't block the listing)
    df = df[df.apply(
        lambda r: not any(kw in _haystack(r, title_only=True) for kw in SENIORITY_KEYWORDS), axis=1
    )].reset_index(drop=True)
    log.info("  ✂  Seniority filter:%d → %d", n1, len(df))

    n2 = len(df)

    # Pass 3 — language (description phrases + title foreign words)
    def _language_ok(row: pd.Series) -> bool:
        desc_hay  = _haystack(row)           # full
        title_hay = _haystack(row, title_only=True)
        if any(phrase in desc_hay for phrase in LANGUAGE_BLOCK_PHRASES):
            return False
        if any(word in title_hay for word in FOREIGN_TITLE_WORDS):
            return False
        return True

    df = df[df.apply(_language_ok, axis=1)].reset_index(drop=True)
    log.info("  ✂  Language filter: %d → %d", n2, len(df))

    return df


# ─── Source: Glassdoor (via jobspy) ───────────────────────────────────────────

def scrape_glassdoor(conn: sqlite3.Connection) -> int:
    log.info("=" * 60)
    log.info("🪟  SOURCE: Glassdoor (via jobspy)")
    log.info("=" * 60)

    SE_CITIES = {"malmo", "lund", "malmö"}
    total = 0

    for location in LOCATIONS:
        for term in SEARCH_TERMS:
            log.info("🔍  %-25s  ×  %s", f'"{term}"', location)
            country = "Sweden" if any(c in location.lower() for c in SE_CITIES) else "Denmark"
            try:
                jobs = scrape_jobs(
                    site_name=["glassdoor"],
                    search_term=term,
                    location=location,
                    hours_old=HOURS_OLD,
                    results_wanted=RESULTS_WANTED,
                    country_indeed=country,
                )
            except Exception as exc:
                log.warning("  ⚠  Failed: %s", exc)
                continue

            if jobs is None or jobs.empty:
                log.info("  →  No results.")
                continue

            log.info("  →  %d raw", len(jobs))
            jobs["search_term"] = term
            jobs = filter_jobs(jobs)
            n = save_jobs(conn, jobs, term)
            log.info("  💾  %d new saved.", n)
            total += n
            time.sleep(random.uniform(1.5, 4.0))

    return total


# ─── Source: Jooble API ───────────────────────────────────────────────────────

def scrape_jooble(conn: sqlite3.Connection) -> int:
    log.info("=" * 60)
    log.info("🟠  SOURCE: Jooble API")
    log.info("=" * 60)

    total = 0

    for location in LOCATIONS:
        for term in SEARCH_TERMS:
            log.info("🔍  %-25s  ×  %s", f'"{term}"', location)
            body    = json.dumps({"keywords": term, "location": location, "resultsOnPage": 20})
            headers = {"Content-type": "application/json"}

            try:
                conn_http = http.client.HTTPConnection(JOOBLE_HOST, timeout=15)
                conn_http.request("POST", f"/api/{JOOBLE_API_KEY}", body, headers)
                response = conn_http.getresponse()
                raw = response.read().decode("utf-8")
                conn_http.close()

                if response.status != 200:
                    log.warning("  ⚠  HTTP %d from Jooble", response.status)
                    continue

                data = json.loads(raw)
            except Exception as exc:
                log.warning("  ⚠  Failed: %s", exc)
                continue

            jobs_raw = data.get("jobs", [])
            if not jobs_raw:
                log.info("  →  No results.")
                continue

            log.info("  →  %d raw", len(jobs_raw))

            rows = [
                {
                    "title":           job.get("title", ""),
                    "company":         job.get("company", ""),
                    "location":        job.get("location", location),
                    "job_url":         job.get("link", ""),
                    "description":     job.get("snippet", ""),
                    "date_posted":     job.get("updated", ""),
                    "site":            "jooble",
                    "search_term":     term,
                    "is_remote":       0,
                    "job_type":        job.get("type", ""),
                    "salary_min":      None,
                    "salary_max":      None,
                    "salary_currency": "",
                }
                for job in jobs_raw
            ]

            df = pd.DataFrame(rows)
            df = filter_jobs(df)
            n = save_jobs(conn, df, term)
            log.info("  💾  %d new saved.", n)
            total += n
            time.sleep(1)

    return total


# ─── Source: LinkedIn + Indeed (use sparingly) ────────────────────────────────

def scrape_jobspy_sites(conn: sqlite3.Connection) -> int:
    """⚠  Max twice per day — triggered by --all flag only."""
    log.info("=" * 60)
    log.info("🔗  SOURCE: LinkedIn + Indeed  ⚠ max 2×/day")
    log.info("=" * 60)

    SE_CITIES = {"malmo", "lund", "malmö"}
    total = 0

    for location in LOCATIONS:
        for term in SEARCH_TERMS:
            log.info("🔍  %-25s  ×  %s", f'"{term}"', location)
            country = "Sweden" if any(c in location.lower() for c in SE_CITIES) else "Denmark"
            try:
                jobs = scrape_jobs(
                    site_name=["linkedin", "indeed"],
                    search_term=term,
                    location=location,
                    hours_old=HOURS_OLD,
                    results_wanted=RESULTS_WANTED,
                    country_indeed=country,
                    linkedin_fetch_description=True,
                )
            except Exception as exc:
                log.warning("  ⚠  Failed: %s", exc)
                continue

            if jobs is None or jobs.empty:
                log.info("  →  No results.")
                continue

            log.info("  →  %d raw", len(jobs))
            jobs["search_term"] = term
            jobs = filter_jobs(jobs)
            n = save_jobs(conn, jobs, term)
            log.info("  💾  %d new saved.", n)
            total += n
            time.sleep(random.uniform(2.0, 5.0))

    return total


# ─── Entry point ──────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Job scraper — Glassdoor + Jooble (add --all for LinkedIn/Indeed)"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Also run LinkedIn & Indeed via jobspy (max 2×/day to avoid bans)",
    )
    args = parser.parse_args()

    db_conn = init_db(DB_PATH)
    grand_total = 0

    grand_total += scrape_glassdoor(db_conn)
    grand_total += scrape_jooble(db_conn)

    if args.all:
        log.info("⚠  --all flag: running LinkedIn + Indeed (use max twice/day!)")
        grand_total += scrape_jobspy_sites(db_conn)

    db_conn.close()
    log.info("")
    log.info("✅  All done. Total new jobs saved this run: %d", grand_total)


if __name__ == "__main__":
    main()
