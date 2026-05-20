"""
app.py — Streamlit dashboard for browsing and AI-scoring scraped jobs.
Run with:  streamlit run app.py
"""

import io
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import google.generativeai as genai
import pandas as pd
import plotly.express as px
import streamlit as st


# ─── Page config ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Job Radar · Anas",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── Custom CSS ───────────────────────────────────────────────────────────────

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

    /* ── Background ─────────────────────────────────── */
    .stApp { background: #000000 !important; color: #FFFFFF; }
    [data-testid="stAppViewContainer"] { background: #000000 !important; }
    [data-testid="stHeader"] { background: #000000 !important; }

    /* ── Sidebar ────────────────────────────────────── */
    [data-testid="stSidebar"] {
        background: #121212 !important;
        border-right: 1px solid #1DB954;
    }
    [data-testid="stSidebar"] * { color: #FFFFFF !important; }

    /* ── Metric cards ───────────────────────────────── */
    [data-testid="stMetric"] {
        background: #121212;
        border: 1px solid #1DB954;
        border-radius: 12px;
        padding: 18px 22px;
    }
    [data-testid="stMetricLabel"] { color: #B3B3B3 !important; font-size: 0.78rem !important; }
    [data-testid="stMetricValue"] { color: #FFFFFF !important; font-size: 1.9rem !important; font-weight: 700 !important; }

    /* ── Typography ─────────────────────────────────── */
    h1, h2, h3, h4, h5 { color: #FFFFFF !important; font-weight: 700 !important; }
    p, li, label, .stMarkdown { color: #B3B3B3 !important; }

    /* ── Buttons ────────────────────────────────────── */
    .stButton > button {
        background: #1DB954;
        color: #000000;
        border: none;
        border-radius: 8px;
        font-weight: 700;
        padding: 8px 20px;
        transition: background 0.2s;
    }
    .stButton > button:hover { background: #169C46; color: #000000; }

    /* ── Download buttons ───────────────────────────── */
    .stDownloadButton > button {
        background: transparent;
        border: 1px solid #1DB954;
        color: #1DB954;
        border-radius: 8px;
        font-weight: 600;
        transition: all 0.2s;
    }
    .stDownloadButton > button:hover { background: #1DB954; color: #000000; }

    /* ── Dataframe ──────────────────────────────────── */
    [data-testid="stDataFrame"] {
        border: 1px solid #1DB954;
        border-radius: 10px;
        overflow: hidden;
    }

    /* ── Sliders ────────────────────────────────────── */
    [data-testid="stSlider"] .stSlider [role="slider"] { background: #1DB954; }

    /* ── Expanders ──────────────────────────────────── */
    [data-testid="stExpander"] {
        background: #121212;
        border: 1px solid rgba(29,185,84,0.3);
        border-radius: 10px;
    }

    hr { border-color: rgba(29,185,84,0.25) !important; }

    /* ── Filter badges ──────────────────────────────── */
    .filter-badge {
        display: inline-block;
        background: rgba(29,185,84,0.15);
        border: 1px solid rgba(29,185,84,0.40);
        color: #1DB954; border-radius: 999px;
        padding: 2px 10px; font-size: 0.70rem; font-weight: 600;
        margin-right: 4px; vertical-align: middle;
    }

    /* ── Score colours ──────────────────────────────── */
    .score-high { color: #1DB954; font-weight: 700; }
    .score-mid  { color: #ecc94b; font-weight: 700; }
    .score-low  { color: #fc8181; font-weight: 700; }

    /* ── AI reasoning callout ───────────────────────── */
    .ai-reason {
        background: rgba(29,185,84,0.08);
        border-left: 3px solid #1DB954;
        border-radius: 0 8px 8px 0;
        padding: 8px 14px;
        font-size: 0.85rem;
        color: #B3B3B3;
        margin-top: 8px;
        font-style: italic;
    }

    /* ── Click-hint text ────────────────────────────── */
    .click-hint {
        font-size: 0.78rem;
        color: #1DB954;
        opacity: 0.75;
        margin-bottom: 4px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ─── Filter constants (mirrors scraper.py) ────────────────────────────────────

SENIORITY_TITLE_WORDS = [
    r"\bsenior\b", r"\bsr\b", r"\blead\b", r"\bprincipal\b",
    r"\bhead of\b", r"\bdirector\b", r"\bvp\b", r"\bvice president\b",
    r"\bchief\b", r"\bstaff\b", r"\bmanager\b",
]
LANGUAGE_DESC_PHRASES = [
    "fluent in danish","fluency in danish","danish is a requirement",
    "danish is required","must speak danish","speak danish",
    "written danish","professional danish","danish language",
    "communicate in danish","fluent in swedish","fluency in swedish",
    "swedish is a requirement","swedish is required","must speak swedish",
    "speak swedish","written swedish","professional swedish",
    "swedish language","communicate in swedish",
    "på dansk","danskkundskaber","danskkyndig","dansktalende",
    "på svenska","svenska kunskaper","svensktalande",
]
FOREIGN_TITLE_WORDS = [
    "udvikler","ingeniør","ansvarlig","leder","konsulent","rådgiver",
    "koordinator","projektleder","teamleder","seniorkonsulent","softwareudvikler",
    "utvecklare","ingenjör","ansvarig","ledare","konsult","rådgivare",
    "projektledare","teamledare","seniorkonsult",
]

# ─── DB helpers ───────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "jobs.db"
SCORER  = Path(__file__).parent / "scorer.py"


@st.cache_data(ttl=60)
def load_jobs() -> pd.DataFrame:
    if not DB_PATH.exists():
        return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM jobs ORDER BY scraped_at DESC", conn)
    conn.close()
    df["scraped_at"]  = pd.to_datetime(df["scraped_at"],  utc=True, errors="coerce")
    df["date_posted"] = pd.to_datetime(df["date_posted"],           errors="coerce")
    # Ensure score columns exist even if scorer hasn't run yet
    for col in ["hands_on_maker_score","hybrid_brain_score","no_code_score",
                "boundary_safety_score","junior_entry_score","overall_fit_score","one_sentence_reasoning"]:
        if col not in df.columns:
            df[col] = None
    return df


# ─── API key helper ───────────────────────────────────────────────────────────

def update_job_field(job_id, field, value):

    conn = sqlite3.connect(DB_PATH)

    conn.execute(
        f"UPDATE jobs SET {field} = ? WHERE id = ?",
        (value, job_id)
    )

    conn.commit()
    conn.close()

def get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        try:
            key = st.secrets.get("GEMINI_API_KEY", "")
        except Exception:
            pass
    return key


# ─── DB score update ──────────────────────────────────────────────────────────

def update_job_scores_in_db(job_url: str, scores: dict) -> bool:
    if not DB_PATH.exists():
        return False
    conn = sqlite3.connect(DB_PATH)
    set_clauses = ", ".join(f"{k} = ?" for k in scores)
    values = list(scores.values()) + [job_url]
    conn.execute(f"UPDATE jobs SET {set_clauses} WHERE job_url = ?", values)
    conn.commit()
    conn.close()
    return True


# ─── Cover letter generation ──────────────────────────────────────────────────

_CL_PROMPT = """You are an expert career strategist and persuasive copywriter. Your task is to write a highly tailored cover letter for Anas Aljoudi based on a specific job description.

CRITICAL FORMATTING RULE:
You are strictly forbidden to use the hyphen character in the output. Do not use it for punctuation, bullet points, compound words, or date ranges.

ABOUT ANAS ALJOUDI:

• Education: Bachelor level studies in Interaction Design with a strong interdisciplinary focus on Human Computer Interaction, UX Design, interface systems, prototyping, and digital experiences.

• Core Identity: Anas operates at the intersection of design, technology, and human behavior. His work combines user centered thinking with technical implementation and creative experimentation.

• Professional Interests: UX Design, Interaction Design, Design Engineering, Frontend Development, UX Research, Human AI Interaction, prototyping, and emerging technology experiences.

• Technical Skills: Figma, Adobe Creative Suite, HTML, CSS, JavaScript, frontend implementation, AI assisted workflows, UX prototyping, design systems, user research, interaction design, accessibility thinking, and digital product development.

• Working Style: Curious, systems oriented, highly adaptable, visually driven, and focused on creating intuitive experiences that people genuinely enjoy using.

• Philosophy: Good digital experiences are not only functional. They should feel intuitive, human, accessible, and emotionally clear. Anas values thoughtful execution over unnecessary complexity.

• Career Goals: Looking for internships, junior roles, remote opportunities, product companies, startups, agencies, and interdisciplinary teams where design and technology intersect.

• Portfolio: anasaljoudi.com
• LinkedIn: linkedin.com/in/anasaljoudi
• Languages: Fluent English and Arabic.

WRITING STYLE EXAMPLES:

Example A:
"I am interested in the space where technology stops feeling technical and starts feeling human. That is usually where the best design decisions happen."

Example B:
"My work is driven by curiosity and experimentation. I enjoy understanding how people think, interact, and respond to digital systems."

Example C:
"I care about building experiences that are visually clear, technically functional, and genuinely useful for the people interacting with them."

TONE OF VOICE GUIDELINES:

• Confident but grounded
• Intelligent and highly readable
• Human and conversational
• No exaggerated corporate language
• No generic AI sounding phrases
• Avoid empty buzzwords
• Focus on practical contribution and curiosity

BANNED PHRASES:
Do not use phrases such as:
"I am thrilled to apply"
"fast paced environment"
"cutting edge"
"proven track record"
"delve"
"plethora"
"synergy"
"passionate professional"

THE JOB TO APPLY FOR:

Job Title: {title}
Company: {company}
Job Description: {description}

INSTRUCTIONS:

Paragraph 1:
Open directly with a thoughtful observation about the company, product, design philosophy, or technical direction mentioned in the job description. Avoid generic introductions.

Paragraph 2:
Connect the role requirements to Anas background in interaction design, UX thinking, frontend implementation, prototyping, or research. Demonstrate understanding of the actual problems the role is trying to solve.

Paragraph 3:
Show personality and cultural fit. Emphasize curiosity, collaboration, experimentation, systems thinking, and the ability to bridge design with implementation.

Paragraph 4:
Close confidently and naturally. Express interest in contributing to the team and continuing the conversation.

FINAL CONSTRAINTS:

1. Do not invent fake companies, experience, or degrees.
2. Keep the letter between 250 and 320 words.
3. Return ONLY the cover letter text.
4. Start directly with "Dear {company} Team,"
5. End exactly with:

Kind Regards,
Anas Aljoudi
"""


def generate_cover_letter_text(job_title: str, company: str, description: str, api_key: str) -> str:
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-2.5-flash")
    prompt = _CL_PROMPT.format(
        title=job_title, company=company, description=description[:6000]
    )
    return model.generate_content(prompt).text


def make_cover_letter_pdf_bytes(text: str) -> bytes:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=11)
    clean = (text
             .replace("\u201c", '"').replace("\u201d", '"')
             .replace("\u2018", "'").replace("\u2019", "'")
             .replace("\u2013", "-").replace("\u2014", "-"))
    clean = clean.encode("latin-1", "replace").decode("latin-1")
    pdf.multi_cell(0, 6, clean)
    return bytes(pdf.output())


# ─── Smart display filters ────────────────────────────────────────────────────

def apply_seniority_filter(df: pd.DataFrame) -> pd.DataFrame:
    pattern = "|".join(SENIORITY_TITLE_WORDS)
    mask = df["title"].fillna("").str.lower().str.contains(pattern, regex=True)
    return df[~mask].reset_index(drop=True)


def apply_language_filter(df: pd.DataFrame) -> pd.DataFrame:
    def _ok(row) -> bool:
        desc  = str(row.get("description","") or "").lower()
        title = str(row.get("title","") or "").lower()
        if any(p in desc for p in LANGUAGE_DESC_PHRASES):
            return False
        if any(w in title for w in FOREIGN_TITLE_WORDS):
            return False
        return True
    return df[df.apply(_ok, axis=1)].reset_index(drop=True)


def score_color(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "—"
    v = float(val)
    cls = "score-high" if v >= 7 else ("score-mid" if v >= 5 else "score-low")
    return f'<span class="{cls}">{v:.0f}/10</span>'


# ─── Sidebar ──────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("## 🎯 Job Radar")
    st.markdown("*AI powered UX and interaction design job radar*")
    st.markdown("---")

    df_all = load_jobs()

    if df_all.empty:
        st.warning("No jobs in database yet.\nRun `python scraper.py` first.")
        st.stop()

    scored_count   = int(df_all["overall_fit_score"].notna().sum())
    unscored_count = len(df_all) - scored_count

    # ── AI Scoring ────────────────────────────────────────────────────────────
    st.markdown("### 🤖 AI Scoring")
    st.caption(f"Scored: **{scored_count}** · Unscored: **{unscored_count}**")

    col_btn1, col_btn2 = st.columns(2)
    with col_btn1:
        score_new = st.button("⚡ Score new", help="Score only unscored jobs", use_container_width=True)
    with col_btn2:
        score_all_btn = st.button("🔄 Re-score all", help="Overwrite all existing scores", use_container_width=True)

    if score_new or score_all_btn:
        flag = ["--rescore"] if score_all_btn else []
        cmd  = [sys.executable, str(SCORER)] + flag
        n_to_score = len(df_all) if score_all_btn else unscored_count
        with st.spinner(f"Scoring {n_to_score} jobs with Gemini… (~{n_to_score * 1.5:.0f}s)"):
            result = subprocess.run(cmd, capture_output=True, text=True,
                                    cwd=str(DB_PATH.parent))
        if result.returncode == 0:
            st.success("✅ Scoring complete!")
            st.cache_data.clear()
            st.rerun()
        else:
            st.error("Scorer failed — check terminal for details.")
            st.code(result.stderr[-800:])

    st.markdown("---")

    # ── AI Fit filter ─────────────────────────────────────────────────────────
    st.markdown("### 🎯 AI Fit Filter")
    min_fit = st.slider("Min Overall Fit Score", 0, 10, 0, 1,
                        help="Only show jobs where Gemini scored ≥ this value")
    scored_only = st.toggle("Only show AI-scored jobs", value=False)

    sort_by_score = st.toggle("Sort by Fit Score ↓", value=scored_count > 0)

    # ── Smart filters ─────────────────────────────────────────────────────────
    # ── Smart filters ─────────────────────────────────────────────────────────
    st.markdown("### 🧠 Smart Filters")

    hide_senior = st.toggle(
        "Hide senior / lead / manager",
        value=True
    )

    hide_language = st.toggle(
        "Hide Danish / Swedish language",
        value=True
    )

    # ── Saved / Favorite filters ─────────────────────────────────────────────

    show_saved_only = st.checkbox(
        "💾 Saved Jobs Only"
    )

    show_favorites_only = st.checkbox(
        "⭐ Favorites Only"
    )

    # ── Location / Term / Source ──────────────────────────────────────────────
    st.markdown("### 📍 Location")
    locations = sorted(df_all["location"].dropna().unique().tolist())
    sel_locations = st.multiselect("Filter by location", options=locations,
                                   default=[], placeholder="All locations")

    st.markdown("### 🔍 Search Term")
    terms = sorted(df_all["search_term"].dropna().unique().tolist())
    sel_terms = st.multiselect("Filter by search term", options=terms,
                               default=[], placeholder="All terms")

    st.markdown("### 🌐 Source")
    sites = sorted(df_all["site"].dropna().unique().tolist())
    sel_sites = st.multiselect("Filter by source", options=sites,
                               default=[], placeholder="All sources")

    st.markdown("### ⏱ Time window")
    hours_window = st.slider("Jobs scraped in last N hours", 1, 168, 168, 1)

    st.markdown("---")
    if st.button("🔄 Refresh Data"):
        st.cache_data.clear()
        st.rerun()

    st.caption(f"DB: `{DB_PATH.name}` · {len(df_all)} total records")

# ─── Apply filters ────────────────────────────────────────────────────────────

cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_window)
df = df_all[df_all["scraped_at"] >= cutoff].copy()

# Smart filters
if hide_senior:
    df = apply_seniority_filter(df)
if hide_language:
    df = apply_language_filter(df)

# Sidebar selectors
if sel_locations:
    df = df[df["location"].isin(sel_locations)]
if sel_terms:
    df = df[df["search_term"].isin(sel_terms)]
if sel_sites:
    df = df[df["site"].isin(sel_sites)]

    # Saved / Favorite filters

if show_saved_only:
    df = df[df["saved"] == 1]

if show_favorites_only:
    df = df[df["favorite"] == 1]

# AI filters
if scored_only:
    df = df[df["overall_fit_score"].notna()]
if min_fit > 0:
    df = df[df["overall_fit_score"].fillna(-1) >= min_fit]

# Sort
if sort_by_score and "overall_fit_score" in df.columns:
    df = df.sort_values("overall_fit_score", ascending=False, na_position="last")

# ─── Active filter badges ─────────────────────────────────────────────────────

badges = []
if hide_senior:   badges.append("No senior/lead")
if hide_language: badges.append("English only")
if min_fit > 0:   badges.append(f"Fit ≥ {min_fit}/10")
if scored_only:   badges.append("Scored only")
badge_html = " ".join(f'<span class="filter-badge">{b}</span>' for b in badges)

# ─── Header ───────────────────────────────────────────────────────────────────

st.markdown("# 🎯 Job Radar")
st.markdown(
    f"Showing **{len(df)}** jobs · last **{hours_window}h** · "
    f"*{datetime.now().strftime('%d %b %Y, %H:%M')}*  {badge_html}",
    unsafe_allow_html=True,
)
st.markdown("---")

# ─── Metrics ──────────────────────────────────────────────────────────────────

c1, c2, c3, c4, c5 = st.columns(5)
with c1:
    st.metric("🗂 Matching", len(df))
with c2:
    new_24h = int(df["scraped_at"].ge(datetime.now(timezone.utc) - timedelta(hours=24)).sum())
    st.metric("✨ New (24h)", new_24h)
with c3:
    st.metric("🌐 Sources", df["site"].nunique())
with c4:
    top_term = df["search_term"].value_counts().idxmax() if not df.empty else "—"
    st.metric("🏆 Top Term", top_term)
with c5:
    scored_shown = int(df["overall_fit_score"].notna().sum())
    avg_fit = df["overall_fit_score"].mean()
    avg_str = f"{avg_fit:.1f}/10" if not pd.isna(avg_fit) else "—"
    st.metric("🤖 Avg AI Fit", avg_str, delta=f"{scored_shown} scored")

st.markdown("---")

# ─── Charts ───────────────────────────────────────────────────────────────────

if not df.empty:
    has_scores = df["overall_fit_score"].notna().any()
    ca, cb = st.columns(2)

    with ca:
        if has_scores:
            st.markdown("#### AI Fit Score Distribution")
            score_df = df["overall_fit_score"].dropna()
            fig1 = px.histogram(
                score_df, nbins=10, range_x=[0,10],
                color_discrete_sequence=["#667eea"],
                labels={"value": "Overall Fit Score", "count": "# Jobs"},
            )
            fig1.update_layout(
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="#e2e8f0", showlegend=False,
                margin=dict(l=0, r=0, t=10, b=0), height=240,
            )
            fig1.update_xaxes(gridcolor="rgba(255,255,255,0.06)", dtick=1)
            fig1.update_yaxes(gridcolor="rgba(255,255,255,0.06)")
            st.plotly_chart(fig1, width="stretch")
        else:
            st.markdown("#### Jobs by Search Term")
            fig1 = px.bar(
                df["search_term"].value_counts().reset_index(),
                x="count", y="search_term", orientation="h",
                color="count", color_continuous_scale=["#667eea","#764ba2"],
                labels={"search_term":"","count":"# Jobs"},
            )
            fig1.update_layout(
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="#e2e8f0", showlegend=False, coloraxis_showscale=False,
                margin=dict(l=0, r=0, t=10, b=0), height=240,
            )
            fig1.update_xaxes(gridcolor="rgba(255,255,255,0.06)")
            st.plotly_chart(fig1, width="stretch")

    with cb:
        if has_scores:
            st.markdown("#### Score Breakdown (top jobs)")
            top10 = df.nlargest(10, "overall_fit_score")[
                ["title","hands_on_maker_score","hybrid_brain_score",
                 "no_code_score","boundary_safety_score","overall_fit_score"]
            ].set_index("title")
            fig2 = px.imshow(
                top10,
                color_continuous_scale=["#1a1a2e","#667eea","#48bb78"],
                zmin=0, zmax=10,
                labels=dict(color="Score"),
                aspect="auto",
            )
            fig2.update_layout(
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="#e2e8f0", margin=dict(l=0, r=0, t=10, b=0), height=240,
            )
            st.plotly_chart(fig2, width="stretch")
        else:
            st.markdown("#### Jobs by Location")
            fig2 = px.pie(df, names="location", hole=0.55,
                          color_discrete_sequence=px.colors.sequential.Purp)
            fig2.update_layout(
                paper_bgcolor="rgba(0,0,0,0)", font_color="#e2e8f0",
                showlegend=True, legend=dict(orientation="v", x=1.0, y=0.5),
                margin=dict(l=0, r=0, t=10, b=0), height=240,
            )
            st.plotly_chart(fig2, width="stretch")

    st.markdown("---")

# ─── Job table ────────────────────────────────────────────────────────

st.markdown("#### 📋 Job Listings")
st.markdown('<p class="click-hint">▶ Click any row to open the job detail below.</p>',
            unsafe_allow_html=True)

table_event = None

if df.empty:
    st.info("No jobs match your current filters.")
else:
    # 6-column simplified table
    display_cols = {
        "title":                  "Title",
        "company":                "Company",
        "location":               "Location",
        "job_url":                "Apply Link",
        "overall_fit_score":      "⭐ Job Fit (AI)",
        "one_sentence_reasoning": "💬 AI Reasoning",
        "site": "Source",
        "search_term": "Matched Search",
        
    }
    avail = [c for c in display_cols if c in df.columns]
    df_display = df[avail].copy()
    df_display.columns = [display_cols[c] for c in avail]

    if "⭐ Job Fit (AI)" in df_display.columns:
        df_display["⭐ Job Fit (AI)"] = pd.to_numeric(
            df_display["⭐ Job Fit (AI)"], errors="coerce"
        ).round(1)

    col_config = {
        "Apply Link": st.column_config.LinkColumn(
            "Apply Link", display_text="Open ↗",
            help="Click to open the job posting"),
        "Title":   st.column_config.TextColumn("Title",   width="large"),
        "Company": st.column_config.TextColumn("Company", width="medium"),
        "💬 AI Reasoning": st.column_config.TextColumn("💬 AI Reasoning", width="large"),
    }
    if "⭐ Job Fit (AI)" in df_display.columns:
        col_config["⭐ Job Fit (AI)"] = st.column_config.ProgressColumn(
            "⭐ Fit", min_value=0, max_value=10, format="%.1f",
        )

    table_event = st.dataframe(
        df_display,
        use_container_width=True,
        height=480,
        column_config=col_config,
        hide_index=True,
        selection_mode="single-row",
        on_select="rerun",
    )

    st.markdown("---")
    csv = df_display.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="⬇️  Export to CSV",
        data=csv,
        file_name=f"jobs_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
        mime="text/csv",
    )

# ─── Job detail card (click-to-open) ──────────────────────────────────────

# ─── Job detail card (click-to-open) ──────────────────────────────────────

if not df.empty and table_event is not None and table_event.selection.rows:

    row = df.iloc[table_event.selection.rows[0]]

    job_url = str(row.get("job_url") or "")

    gen_key = f"gen_{job_url}"

    st.markdown("---")

    st.markdown(
        f"#### 🔎 {row['title']} @ {row['company']}"
    )

    # ── Save / Favorite / Status ─────────────────────────────

    save_col, fav_col, status_col = st.columns(3)

    with save_col:

        saved = st.checkbox(
            "💾 Save Job",
            value=bool(row.get("saved", 0)),
            key=f"save_{row['id']}"
        )

        if saved != bool(row.get("saved", 0)):

            update_job_field(
                row["id"],
                "saved",
                int(saved)
            )

    with fav_col:

        favorite = st.checkbox(
            "⭐ Favorite",
            value=bool(row.get("favorite", 0)),
            key=f"fav_{row['id']}"
        )

        if favorite != bool(row.get("favorite", 0)):

            update_job_field(
                row["id"],
                "favorite",
                int(favorite)
            )

    with status_col:

        statuses = [
            "Not Applied",
            "Applied",
            "Interview",
            "Rejected",
            "Offer",
            "Ghosted"
        ]

        current_status = row.get(
            "application_status",
            "Not Applied"
        )

        if current_status not in statuses:
            current_status = "Not Applied"

        status = st.selectbox(
            "📌 Status",
            statuses,
            index=statuses.index(current_status),
            key=f"status_{row['id']}"
        )

        if status != current_status:

            update_job_field(
                row["id"],
                "application_status",
                status
            )

    # ── Expandable detail card ──────────────────────────────

    with st.expander(
        f"📄 {row['title']} @ {row['company']}",
        expanded=True
    ):

        # ── Score cards ─────────────────────────────────────

        if pd.notna(row.get("overall_fit_score")):

            s1, s2, s3, s4, s5 = st.columns(5)

            s1.metric(
                "⭐ Overall Fit",
                f"{row['overall_fit_score']:.0f}/10"
            )

            s2.metric(
                "🛠 Maker",
                f"{row['hands_on_maker_score']:.0f}/10"
            )

            s3.metric(
                "🧠 Hybrid",
                f"{row['hybrid_brain_score']:.0f}/10"
            )

            s4.metric(
                "🌱 Junior Entry",
                f"{row.get('junior_entry_score') or 0:.0f}/10"
            )

            s5.metric(
                "🛡 Boundary Safety",
                f"{row['boundary_safety_score']:.0f}/10"
            )

            if row.get("one_sentence_reasoning"):

                st.markdown(
                    f'<div class="ai-reason">🤖 {row["one_sentence_reasoning"]}</div>',
                    unsafe_allow_html=True,
                )

            st.markdown("---")

        # ── Job metadata ───────────────────────────────────

        d1, d2 = st.columns(2)

        with d1:

            st.markdown(
                f"**Company:** {row['company']}"
            )

            st.markdown(
                f"**Location:** {row['location']}"
            )

        with d2:

            st.markdown(
                f"**Source:** {str(row['site']).title()}"
            )

            st.markdown(
                f"**Posted:** {str(row['date_posted'])[:10]}"
            )

        if row.get("job_url"):

            st.markdown(
                f"[🔗 Apply Now]({row['job_url']})"
            )

        with st.expander(
            "📄 Full Job Description"
        ):

            st.markdown(
                row.get(
                    "description",
                    "No description available."
                )
            )

        # ── Generate CV + Cover Letter ────────────────────────────────────
        st.markdown("---")
        st.markdown("#### 📄 Generate Application Documents")

        api_key = get_api_key()
        if not api_key:
            st.warning("⚠️ GEMINI_API_KEY not found. Add it to Streamlit secrets or env vars.")
        else:
            gen_col, _ = st.columns([1, 3])
            with gen_col:
                gen_btn = st.button(
                    "🚀 Generate CV + Cover Letter",
                    key=f"genbtn_{job_url}",
                    use_container_width=True,
                )

            if gen_btn:
                st.session_state[gen_key] = None
                cv_path = None
                with st.spinner("Generating tailored documents with Gemini… (~30s)"):
                    try:
                        # Lazy import so a missing system lib doesn't crash app startup
                        from cv_generator import generate_cv_pdf  # noqa: PLC0415

                        # Set API key for cv_generator
                        os.environ["GEMINI_API_KEY"] = api_key

                        # CV PDF
                        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                            cv_path = tmp.name
                        cv_ok = generate_cv_pdf(
                            job_title=str(row["title"]),
                            company=str(row["company"]),
                            description=str(row.get("description") or "")[:6000],
                            output_path=cv_path,
                        )
                        cv_bytes = open(cv_path, "rb").read() if cv_ok else None

                        # Cover Letter PDF
                        cl_text = generate_cover_letter_text(
                            job_title=str(row["title"]),
                            company=str(row["company"]),
                            description=str(row.get("description") or "")[:6000],
                            api_key=api_key,
                        )
                        cl_bytes = make_cover_letter_pdf_bytes(cl_text)

                        st.session_state[gen_key] = {
                            "cv_bytes": cv_bytes,
                            "cl_bytes": cl_bytes,
                            "cl_text":  cl_text,
                            "company":  str(row["company"]),
                        }
                    except Exception as exc:
                        st.error(f"❌ Generation failed: {exc}")
                    finally:
                        if cv_path and os.path.exists(cv_path):
                            os.unlink(cv_path)

            if st.session_state.get(gen_key):
                result   = st.session_state[gen_key]
                safe_co  = "".join(c for c in result["company"] if c.isalnum() or c == " ").replace(" ", "_")
                dl1, dl2 = st.columns(2)
                with dl1:
                    if result["cv_bytes"]:
                        st.download_button(
                            "⬇️ Download Resume (PDF)",
                            data=result["cv_bytes"],
                            file_name=f"Resume_AnasAljoudi_{safe_co}.pdf",
                            mime="application/pdf",
                            use_container_width=True,
                        )
                with dl2:
                    if result["cl_bytes"]:
                        st.download_button(
                            "⬇️ Download Cover Letter (PDF)",
                            data=result["cl_bytes"],
                            file_name=f"CoverLetter_AnasAljoudi_{safe_co}.pdf",
                            mime="application/pdf",
                            use_container_width=True,
                        )
                if result.get("cl_text"):
                    with st.expander("👁 Preview Cover Letter", expanded=False):
                        st.markdown(result["cl_text"])
