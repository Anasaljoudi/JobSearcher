import json
import os
import re
from pathlib import Path
from profile import PROFILE

import google.generativeai as genai
from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import sync_playwright


# ─────────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────────

BASE_DIR = Path(__file__).parent
TEMPLATE_DIR = BASE_DIR / "templates"

GEMINI_MODEL = "gemini-2.5-flash"


# ─────────────────────────────────────────────────────────────
# GEMINI PROMPT
# ─────────────────────────────────────────────────────────────

CV_PROMPT = """
You are an expert UX and interaction design resume strategist.

Your task is NOT to invent a new resume.

Your task is to intelligently tailor and optimize an EXISTING resume for a specific job description.

CRITICAL RULES:

- NEVER invent companies
- NEVER invent education
- NEVER invent projects
- NEVER invent years
- NEVER invent technologies
- NEVER change the candidate identity
- NEVER translate into Swedish
- NEVER fabricate experience
- NEVER output markdown

You may ONLY:
- rewrite bullet points
- reorder emphasis
- inject relevant ATS keywords naturally
- improve phrasing
- strengthen alignment with the role

The final result must still remain truthful to the original resume.

Return ONLY raw JSON.
Do not wrap the response in markdown.
Do not explain anything.
Do not use code blocks.

RESUME DATA:
{resume_data}

JOB TITLE:
{job_title}

COMPANY:
{company_name}

JOB DESCRIPTION:
{job_description}

Return this exact structure:

{
  "professional_profile": "string",

  "education": [
    {
      "degree": "string",
      "institution": "string",
      "dates": "string",
      "focus": "string"
    }
  ],

  "experiences": [
    {
      "title": "string",
      "company": "string",
      "dates": "string",
      "bullets": [
        "string"
      ]
    }
  ],

  "projects": [
    {
      "title": "string",
      "year": "string",
      "subtitle": "string",
      "bullets": [
        "string"
      ]
    }
  ],

  "design_skills": "string",

  "tech_skills": "string",

  "languages": "string"
}
"""


# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────

def extract_json(text: str) -> dict:

    # Remove markdown fences
    text = text.replace("```json", "")
    text = text.replace("```", "")
    text = text.strip()

    # Find JSON block
    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end == -1:
        raise ValueError("No JSON object found.")

    json_text = text[start:end + 1]

    # DEBUG
    print("\n========== CLEANED JSON ==========\n")
    print(json_text)
    print("\n==================================\n")

    try:
        return json.loads(json_text)

    except json.JSONDecodeError as e:

        print("\nJSON ERROR:\n", e)

        # Try fixing common Gemini formatting issues
        fixed = json_text

        # Remove trailing commas
        fixed = re.sub(r",\s*}", "}", fixed)
        fixed = re.sub(r",\s*]", "]", fixed)

        # Replace smart quotes
        fixed = fixed.replace("“", '"').replace("”", '"')

        return json.loads(fixed)


# ─────────────────────────────────────────────────────────────
# MAIN GENERATOR
# ─────────────────────────────────────────────────────────────
def generate_cv_pdf(job_title, company, description, output_path):

    api_key = os.environ.get("GEMINI_API_KEY")

    if not api_key:
        print("❌ GEMINI_API_KEY missing.")
        return False

    genai.configure(api_key=api_key)

    model = genai.GenerativeModel(GEMINI_MODEL)

    prompt = CV_PROMPT.format(
        resume_data=str(PROFILE["resume_data"]),
        job_title=job_title,
        company_name=company,
        job_description=description[:6000]
    )

    try:

        response = model.generate_content(prompt)

        print("\n========== FULL GEMINI RESPONSE ==========\n")
        print(response)
        print("\n==========================================\n")

        raw_text = response.text

        print("\n========== RAW TEXT ==========\n")
        print(raw_text)
        print("\n==============================\n")

        data = extract_json(raw_text)

    except Exception as e:
        print(f"❌ Gemini failed: {e}")
        return False

    # PERSONAL INFO

    data["name"] = PROFILE["name"]
    data["title"] = PROFILE["title"]
    data["location"] = PROFILE["location"]
    data["email"] = PROFILE["email"]
    data["portfolio"] = PROFILE["portfolio"]
    data["linkedin"] = PROFILE["linkedin"]

    # HTML RENDER

    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR)
    )

    template = env.get_template("resume_template.html")

    rendered_html = template.render(**data)

    temp_html = BASE_DIR / "temp_resume.html"

    with open(temp_html, "w", encoding="utf-8") as f:
        f.write(rendered_html)

    # PDF EXPORT

    try:

        with sync_playwright() as p:

            browser = p.chromium.launch()

            page = browser.new_page()

            page.goto(f"file://{temp_html.absolute()}")

            page.pdf(
                path=output_path,
                format="A4",
                print_background=True,
                margin={
                    "top": "20px",
                    "bottom": "20px",
                    "left": "20px",
                    "right": "20px"
                }
            )

            browser.close()

        print(f"✅ Resume generated: {output_path}")

        return True

    except Exception as e:
        print(f"❌ PDF generation failed: {e}")
        return False

# ─────────────────────────────────────────────────────────────
# TEST
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":

    generate_cv_pdf(
        job_title="UX Designer",
        company="Spotify",
        description="Design intuitive digital experiences.",
        output_path="test_resume.pdf"
    )