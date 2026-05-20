import os
import sqlite3
import smtplib

from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from datetime import datetime, timedelta, timezone
from pathlib import Path


DB_PATH = "jobs.db"


def send_email_report():

    # ─────────────────────────────────────────────────────
    # EMAIL CREDENTIALS
    # ─────────────────────────────────────────────────────

    try:
        import streamlit as st

        gmail_user = st.secrets["GMAIL_USER"]
        gmail_password = st.secrets["GMAIL_APP_PASSWORD"]

    except Exception:

        gmail_user = os.environ.get(
            "GMAIL_USER",
            "anas.aljoudi12@gmail.com"
        )

        gmail_password = os.environ.get(
            "GMAIL_APP_PASSWORD"
        )

    if gmail_user:
        gmail_user = gmail_user.strip()

    if gmail_password:
        gmail_password = gmail_password.strip()

    if not gmail_password:
        print("⚠️ GMAIL_APP_PASSWORD not set.")
        return

    # ─────────────────────────────────────────────────────
    # DATABASE CHECK
    # ─────────────────────────────────────────────────────

    if not Path(DB_PATH).exists():
        print("⚠️ jobs.db not found.")
        return

    conn = sqlite3.connect(DB_PATH)

    conn.row_factory = sqlite3.Row

    # ─────────────────────────────────────────────────────
    # LAST 24 HOURS
    # ─────────────────────────────────────────────────────

    cutoff = (
        datetime.now(timezone.utc)
        - timedelta(hours=24)
    ).isoformat()

    # ─────────────────────────────────────────────────────
    # TOP 10 RECENT JOBS
    # ─────────────────────────────────────────────────────

    query = """
        SELECT
            title,
            company,
            location,
            overall_fit_score,
            one_sentence_reasoning,
            job_url,
            scraped_at

        FROM jobs

        WHERE scraped_at >= ?
        AND overall_fit_score IS NOT NULL

        AND LOWER(title) NOT LIKE '%senior%'
        AND LOWER(title) NOT LIKE '%lead%'
        AND LOWER(title) NOT LIKE '%manager%'
        AND LOWER(title) NOT LIKE '%director%'
        AND LOWER(title) NOT LIKE '%head%'
        AND LOWER(title) NOT LIKE '%vp%'
        AND LOWER(title) NOT LIKE '%principal%'

        ORDER BY overall_fit_score DESC

        LIMIT 10
    """

    jobs = conn.execute(
        query,
        (cutoff,)
    ).fetchall()

    conn.close()

    if not jobs:
        print("ℹ️ No new jobs found in the last 24 hours.")
        return

    # ─────────────────────────────────────────────────────
    # HTML EMAIL
    # ─────────────────────────────────────────────────────

    html_content = f"""
    <html>
      <body style="
        font-family: Arial, sans-serif;
        background-color: #f9fafb;
        padding: 20px;
        color: #111827;
      ">

        <div style="
          max-width: 700px;
          margin: 0 auto;
          background: white;
          border-radius: 14px;
          padding: 30px;
          box-shadow: 0 4px 12px rgba(0,0,0,0.08);
        ">

          <h1 style="
            margin-top: 0;
            color: #4f46e5;
            font-size: 28px;
          ">
            🎯 Top 10 New AI Matched Jobs
          </h1>

          <p style="
            color: #6b7280;
            font-size: 15px;
            margin-bottom: 30px;
          ">
            Top matching jobs discovered during the past 24 hours.
          </p>
    """

    for job in jobs:

        score = job["overall_fit_score"]

        scraped = datetime.fromisoformat(
            job["scraped_at"]
        )

        hours_old = int(
            (
                datetime.now(timezone.utc)
                - scraped
            ).total_seconds() / 3600
        )

        score_color = (
            "#10b981"
            if score >= 7
            else "#f59e0b"
            if score >= 5
            else "#ef4444"
        )

        url = job["job_url"] or "#"

        html_content += f"""
            <div style="
              border: 1px solid #e5e7eb;
              border-radius: 12px;
              padding: 20px;
              margin-bottom: 22px;
              background: #ffffff;
            ">

              <h2 style="
                margin: 0 0 10px 0;
                font-size: 20px;
              ">
                <a href="{url}" style="
                  color: #2563eb;
                  text-decoration: none;
                ">
                  {job['title']}
                </a>
              </h2>

              <p style="
                margin: 0 0 14px 0;
                color: #6b7280;
                font-size: 14px;
              ">
                🏢 <strong>{job['company']}</strong>
                &nbsp; | &nbsp;
                📍 {job['location']}
              </p>

              <div style="
                display:inline-block;
                background:{score_color};
                color:white;
                padding:4px 10px;
                border-radius:99px;
                font-weight:bold;
                font-size:13px;
                margin-bottom:12px;
              ">
                ⭐ Fit Score: {score}/10
              </div>

              <div style="
                display:inline-block;
                background:#111827;
                color:#93c5fd;
                padding:4px 10px;
                border-radius:99px;
                font-weight:bold;
                font-size:12px;
                margin-left:8px;
              ">
                🕒 {hours_old}h ago
              </div>

              <p style="
                margin-top:16px;
                background:#f3f4f6;
                padding:14px;
                border-left:4px solid #4f46e5;
                border-radius:0 8px 8px 0;
                font-style:italic;
                color:#374151;
                line-height:1.5;
              ">
                {job['one_sentence_reasoning']}
              </p>

            </div>
        """

    html_content += """
          <p style="
            margin-top: 40px;
            font-size: 12px;
            color: #9ca3af;
            text-align: center;
          ">
            Generated automatically by Job Radar AI
          </p>

        </div>
      </body>
    </html>
    """

    # ─────────────────────────────────────────────────────
    # EMAIL MESSAGE
    # ─────────────────────────────────────────────────────

    msg = MIMEMultipart("alternative")

    msg["Subject"] = (
        f"🎯 Top 10 New AI Matched Jobs — "
        f"{datetime.now().strftime('%b %d')}"
    )

    msg["From"] = f"Job Radar <{gmail_user}>"

    msg["To"] = gmail_user

    msg.attach(
        MIMEText(html_content, "html")
    )

    # ─────────────────────────────────────────────────────
    # SEND EMAIL
    # ─────────────────────────────────────────────────────

    try:

        server = smtplib.SMTP_SSL(
            "smtp.gmail.com",
            465
        )

        server.login(
            gmail_user,
            gmail_password
        )

        server.sendmail(
            gmail_user,
            gmail_user,
            msg.as_string()
        )

        server.quit()

        print(
            f"✅ Email sent successfully to {gmail_user}"
        )

    except Exception as e:

        print(f"❌ Failed to send email: {e}")


if __name__ == "__main__":
    send_email_report()