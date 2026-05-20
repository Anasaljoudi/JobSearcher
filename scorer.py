"""
scorer.py — AI scoring engine for scraped jobs.

Loops through all unscored jobs in jobs.db, sends each one to the
Gemini API with a tailored career-fit prompt, and writes the scores
back to the database.

Usage:
    python scorer.py           # score all unscored jobs
    python scorer.py --rescore # force re-score every job (overwrite)
"""

import argparse
import json
import logging
import re
import sqlite3
import time
from pathlib import Path

import google.generativeai as genai

import os

import json
import re


def _extract_json(text):

    text = text.replace("```json", "")
    text = text.replace("```", "")
    text = text.strip()

    match = re.search(
        r"\{.*\}",
        text,
        re.DOTALL
    )

    if not match:
        raise ValueError("No JSON found")

    return json.loads(match.group())

# ─── Config ───────────────────────────────────────────────────────────────────

try:
    import streamlit as st
    GEMINI_API_KEY = st.secrets["GEMINI_API_KEY"]

except Exception:
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash-lite"
DB_PATH        = "jobs.db"
DELAY_SECONDS  = 10   # polite pause between API calls (free tier: 15 req/min)

# ─── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── DB migration ─────────────────────────────────────────────────────────────

SCORE_COLUMNS = {
    "hands_on_maker_score":  "REAL",
    "hybrid_brain_score":    "REAL",
    "no_code_score":         "REAL",
    "boundary_safety_score": "REAL",
    "junior_entry_score":    "REAL",
    "overall_fit_score":     "REAL",
    "one_sentence_reasoning":"TEXT",
}


def migrate_db(conn: sqlite3.Connection) -> None:
    """Add scoring columns to the jobs table if they don't already exist."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    for col, dtype in SCORE_COLUMNS.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {dtype}")
            log.info("  DB ➕ Added column: %s", col)
    conn.commit()


# ─── Master prompt ────────────────────────────────────────────────────────────

PROMPT_TEMPLATE = """You are an expert UX and interaction design career advisor.

Your task is to evaluate how well a job matches the following candidate profile and return ONLY a valid JSON object.

THE CANDIDATE:

Name: Anas Aljoudi

Background:
- Interaction Designer based in Malmö, Sweden
- Master’s student in Interaction Design at Malmö University
- Strong focus on human centered AI systems, multimodal communication, UX research, and interactive technologies
- Experience with frontend prototyping, React, Figma, Webflow, AI assisted systems, and usability testing
- Interested in AI driven experiences, interaction systems, design engineering, UX/UI, product design, HCI, and emerging technologies
- Comfortable with technical implementation and frontend development
- Strong combination of research thinking and practical execution

LOOKING FOR:
- UX Design
- Interaction Design
- UX Research
- Product Design
- Design Engineering
- Frontend Creative Development
- Human Computer Interaction
- AI Assisted Experiences
- Junior and internship opportunities
- Remote friendly roles
- Product companies, startups, and creative agencies

GREEN FLAGS:
- Human centered design
- AI and emerging technology
- Interaction systems
- Prototyping
- User research
- Accessibility
- Creative technology
- Frontend experimentation
- Design systems
- Innovation
- Collaboration
- Learning opportunities

RED FLAGS:
- Pure sales roles
- Heavy enterprise bureaucracy
- Senior or managerial requirements
- Backend only engineering
- Highly repetitive production work
- Jobs requiring many years of senior experience
- Non design technical support roles

THE JOB TO EVALUATE:

Job Title: {job_title}

Company: {company_name}

Description:
{job_description}

INSTRUCTIONS:

Return ONLY a valid JSON object using this exact structure:

{{
  "ux_relevance_score": [0-10],
  "research_score": [0-10],
  "technical_creative_score": [0-10],
  "junior_friendliness_score": [0-10],
  "innovation_score": [0-10],
  "overall_fit_score": [0-10],
  "one_sentence_reasoning": "[one concise explanation]"
}}
"""

# ─── Gemini call ──────────────────────────────────────────────────────────────

def score_job(model, title: str, company: str, description: str) -> dict | None:
    """Send one job to Gemini and return parsed score dict."""

    prompt = PROMPT_TEMPLATE.format(
        job_title=title or "Unknown",
        company_name=company or "Unknown",
        job_description=(description or "No description provided.")[:6000],
    )

    try:
        response = model.generate_content(
            prompt,
            generation_config={
                "temperature": 0.2,
                "response_mime_type": "application/json"
            }
        )

        return _extract_json(response.text)

    except Exception as exc:

        error_text = str(exc)

        if "429" in error_text:
            log.warning("  ⏳ Rate limited. Waiting 60 seconds...")
            time.sleep(60)

            try:
                response = model.generate_content(
                    prompt,
                    generation_config={
                        "temperature": 0.2,
                        "response_mime_type": "application/json"
                    }
                )

                return _extract_json(response.text)

            except Exception as retry_exc:
                log.warning("  ⚠ Retry failed: %s", retry_exc)
                return None

        log.warning("  ⚠ Gemini error: %s", exc)
        return None

# ─── Main loop ────────────────────────────────────────────────────────────────

def run_scorer(rescore: bool = False) -> None:
    if not Path(DB_PATH).exists():
        log.error("jobs.db not found — run scraper.py first.")
        return

    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel(GEMINI_MODEL)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    migrate_db(conn)

    if rescore:
        # Fetch ONLY junior/english jobs to rescore
        rows = conn.execute("""
            SELECT id, title, company, description 
            FROM jobs 
            WHERE (
                LOWER(title) NOT LIKE '%senior%' AND 
                LOWER(title) NOT LIKE '%sr%' AND 
                LOWER(title) NOT LIKE '%lead%' AND 
                LOWER(title) NOT LIKE '%principal%' AND 
                LOWER(title) NOT LIKE '%head of%' AND 
                LOWER(title) NOT LIKE '%director%' AND 
                LOWER(title) NOT LIKE '%vp%' AND 
                LOWER(title) NOT LIKE '%vice president%' AND 
                LOWER(title) NOT LIKE '%chief%' AND 
                LOWER(title) NOT LIKE '%staff%' AND 
                LOWER(title) NOT LIKE '%manager%'
            )
            AND (
                LOWER(title) NOT LIKE '%udvikler%' AND
                LOWER(title) NOT LIKE '%ingeniør%' AND
                LOWER(title) NOT LIKE '%ansvarlig%' AND
                LOWER(title) NOT LIKE '%leder%' AND
                LOWER(title) NOT LIKE '%konsulent%' AND
                LOWER(title) NOT LIKE '%rådgiver%' AND
                LOWER(title) NOT LIKE '%koordinator%' AND
                LOWER(title) NOT LIKE '%projektleder%' AND
                LOWER(title) NOT LIKE '%teamleder%' AND
                LOWER(title) NOT LIKE '%seniorkonsulent%' AND
                LOWER(title) NOT LIKE '%softwareudvikler%' AND
                LOWER(title) NOT LIKE '%utvecklare%' AND
                LOWER(title) NOT LIKE '%ingenjör%' AND
                LOWER(title) NOT LIKE '%ansvarig%' AND
                LOWER(title) NOT LIKE '%ledare%' AND
                LOWER(title) NOT LIKE '%konsult%' AND
                LOWER(title) NOT LIKE '%rådgivare%' AND
                LOWER(title) NOT LIKE '%projektledare%' AND
                LOWER(title) NOT LIKE '%teamledare%' AND
                LOWER(title) NOT LIKE '%seniorkonsult%'
            )
            AND (
                LOWER(description) NOT LIKE '%fluent in danish%' AND
                LOWER(description) NOT LIKE '%fluency in danish%' AND
                LOWER(description) NOT LIKE '%danish is a requirement%' AND
                LOWER(description) NOT LIKE '%danish is required%' AND
                LOWER(description) NOT LIKE '%must speak danish%' AND
                LOWER(description) NOT LIKE '%speak danish%' AND
                LOWER(description) NOT LIKE '%written danish%' AND
                LOWER(description) NOT LIKE '%professional danish%' AND
                LOWER(description) NOT LIKE '%danish language%' AND
                LOWER(description) NOT LIKE '%communicate in danish%' AND
                LOWER(description) NOT LIKE '%fluent in swedish%' AND
                LOWER(description) NOT LIKE '%fluency in swedish%' AND
                LOWER(description) NOT LIKE '%swedish is a requirement%' AND
                LOWER(description) NOT LIKE '%swedish is required%' AND
                LOWER(description) NOT LIKE '%must speak swedish%' AND
                LOWER(description) NOT LIKE '%speak swedish%' AND
                LOWER(description) NOT LIKE '%written swedish%' AND
                LOWER(description) NOT LIKE '%professional swedish%' AND
                LOWER(description) NOT LIKE '%swedish language%' AND
                LOWER(description) NOT LIKE '%communicate in swedish%' AND
                LOWER(description) NOT LIKE '%på dansk%' AND
                LOWER(description) NOT LIKE '%danskkundskaber%' AND
                LOWER(description) NOT LIKE '%danskkyndig%' AND
                LOWER(description) NOT LIKE '%dansktalende%' AND
                LOWER(description) NOT LIKE '%på svenska%' AND
                LOWER(description) NOT LIKE '%svenska kunskaper%' AND
                LOWER(description) NOT LIKE '%svensktalande%'
            )
        """).fetchall()
        log.info("🔁  --rescore: will re-score %d junior English jobs.", len(rows))
    else:

        rows = conn.execute("""
            SELECT
                id,
                title,
                company,
                location,
                description

            FROM jobs

            WHERE overall_fit_score IS NULL

            AND (

                LOWER(title) LIKE '%ux%'
                OR LOWER(title) LIKE '%ui%'
                OR LOWER(title) LIKE '%interaction%'
                OR LOWER(title) LIKE '%product designer%'
                OR LOWER(title) LIKE '%user experience%'
                OR LOWER(title) LIKE '%design engineer%'

            )

            AND (

                LOWER(location) LIKE '%sweden%'
                OR LOWER(location) LIKE '%malmö%'
                OR LOWER(location) LIKE '%malmo%'
                OR LOWER(location) LIKE '%stockholm%'
                OR LOWER(location) LIKE '%gothenburg%'

                OR LOWER(location) LIKE '%denmark%'
                OR LOWER(location) LIKE '%copenhagen%'

                OR LOWER(location) LIKE '%remote%'
                OR LOWER(location) LIKE '%hybrid%'

            )

            AND LOWER(title) NOT LIKE '%senior%'
            AND LOWER(title) NOT LIKE '%lead%'
            AND LOWER(title) NOT LIKE '%manager%'
            AND LOWER(title) NOT LIKE '%director%'
            AND LOWER(title) NOT LIKE '%sales%'
            AND LOWER(title) NOT LIKE '%consultant%'
            AND LOWER(title) NOT LIKE '%marketing%'
            AND LOWER(title) NOT LIKE '%coordinator%'
            AND LOWER(title) NOT LIKE '%business%'
            AND LOWER(title) NOT LIKE '%account%'
            AND LOWER(title) NOT LIKE '%software engineer%'

            ORDER BY scraped_at DESC

            LIMIT 20

        """).fetchall()

        log.info(
            "🤖  Found %d filtered UX/UI jobs to process.",
            len(rows)
        )

    if not rows:
        log.info("✅  Nothing to score.")
        conn.close()
        return

    success = 0
    failed  = 0

    rows = rows[:20]
    for i, row in enumerate(rows, 1):
        job_id  = row["id"]
        title   = row["title"]
        company = row["company"]
        log.info("[%d/%d]  %-30s  @  %s", i, len(rows), (title or "?")[:30], company or "?")

        scores = score_job(model, title, company, row["description"])

        if scores is None:
            log.warning("  ⚠  Could not parse scores — skipping.")
            failed += 1
            time.sleep(DELAY_SECONDS)
            continue

        # Clamp all numeric scores to [0, 10]
        def _clamp(v):
            try:
                return max(0.0, min(10.0, float(v)))
            except (TypeError, ValueError):
                return None

        conn.execute(
            """UPDATE jobs SET
                hands_on_maker_score  = ?,
                hybrid_brain_score    = ?,
                no_code_score         = ?,
                boundary_safety_score = ?,
                junior_entry_score    = ?,
                overall_fit_score     = ?,
                one_sentence_reasoning = ?
               WHERE id = ?""",
            (
                _clamp(scores.get("hands_on_maker_score")),
                _clamp(scores.get("hybrid_brain_score")),
                _clamp(scores.get("no_code_score")),
                _clamp(scores.get("boundary_safety_score")),
                _clamp(scores.get("junior_entry_score")),
                _clamp(scores.get("overall_fit_score")),
                str(scores.get("one_sentence_reasoning", ""))[:500],
                job_id,
            ),
        )
        conn.commit()

        overall = scores.get("overall_fit_score", "?")
        reason  = scores.get("one_sentence_reasoning", "")
        log.info("  ✅  Fit: %s/10 — %s", overall, reason[:90])

        success += 1
        time.sleep(DELAY_SECONDS)

    conn.close()
    log.info("")
    log.info("✅  Done. Scored: %d  |  Failed: %d", success, failed)


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score scraped jobs with Gemini AI")
    parser.add_argument(
        "--rescore",
        action="store_true",
        help="Re-score ALL jobs, overwriting existing scores",
    )
    args = parser.parse_args()
    run_scorer(rescore=args.rescore)
