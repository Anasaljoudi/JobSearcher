"""
thehub_scraper.py — Standalone script to scrape all jobs from TheHub.io API for Copenhagen, Malmö, and Lund.
"""

import logging
import sqlite3
import time

import pandas as pd
import requests

from scraper import filter_jobs, init_db, save_jobs, DB_PATH

# ─── Configuration ────────────────────────────────────────────────────────────

CITIES = [
    {
        "name": "Copenhagen",
        "url": "https://thehub.io/api/v2/jobsandfeatured?includeSuggestions=false&sorting=mostPopular&countryCode=DK&location=Copenhagen,+Denmark"
    },
    {
        "name": "Malmö",
        "url": "https://thehub.io/api/v2/jobsandfeatured?includeSuggestions=false&sorting=mostPopular&countryCode=SE&location=Malm%C3%B6,+Sweden"
    },
    {
        "name": "Lund",
        "url": "https://thehub.io/api/v2/jobsandfeatured?includeSuggestions=false&sorting=mostPopular&countryCode=SE&location=Lund,+Sweden"
    }
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


def scrape_thehub(conn: sqlite3.Connection) -> int:
    log.info("=" * 60)
    log.info("🚀  SOURCE: TheHub API")
    log.info("=" * 60)

    seen_ids = set()
    all_rows = []

    for city in CITIES:
        city_name = city["name"]
        base_url = city["url"]
        
        page = 1
        total_pages = 1
        
        while page <= total_pages:
            url = f"{base_url}&page={page}"
            try:
                resp = requests.get(url, timeout=15)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                log.warning("  ⚠  Failed to fetch %s page %d: %s", city_name, page, e)
                break
                
            jobs_data = data.get("jobs", {})
            total_pages = jobs_data.get("pages", 1)
            docs = jobs_data.get("docs", [])
            
            log.info("  →  %s page %d/%d — %d jobs", city_name, page, total_pages, len(docs))
            
            for job in docs:
                job_id = job.get("id")
                if not job_id or job_id in seen_ids:
                    continue
                    
                seen_ids.add(job_id)
                
                key = job.get("key", "")
                job_url = f"https://thehub.io/jobs/{key}" if key else ""
                
                title = job.get("title", "")
                company = job.get("company", {}).get("name", "")
                location = job.get("location", {}).get("address", "")
                is_remote = job.get("isRemote", False)
                is_featured = job.get("isFeatured", False)
                
                all_rows.append({
                    "id": job_id,
                    "title": title,
                    "company": company,
                    "location": location,
                    "job_url": job_url,
                    "description": "",  # TheHub list API doesn't provide full description
                    "date_posted": "",  
                    "site": "thehub",
                    "search_term": "TheHub All",
                    "is_remote": int(is_remote),
                    "is_featured": int(is_featured),
                    "job_type": "",
                    "salary_min": None,
                    "salary_max": None,
                    "salary_currency": "",
                    "source_city": city_name
                })
                
            time.sleep(0.3)
            page += 1

    if not all_rows:
        log.info("  →  No results across any city.")
        return 0

    log.info("  →  %d unique jobs collected across all cities", len(all_rows))
    
    df = pd.DataFrame(all_rows)
    df = filter_jobs(df)
    n = save_jobs(conn, df, "TheHub All")
    log.info("  💾  %d new saved.", n)
    
    return n


def main():
    db_conn = init_db(DB_PATH)
    grand_total = scrape_thehub(db_conn)
    db_conn.close()
    
    log.info("")
    log.info("✅  All done. Total new jobs saved from TheHub: %d", grand_total)


if __name__ == "__main__":
    main()
