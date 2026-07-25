"""
Quick fix: regenerate ONLY Stage 4 (emails) using the existing results.json,
without re-running the whole pipeline. Use this if emails came back empty
due to rate limiting.

Run from the SAME folder as main.py:
  python fix_emails.py
"""
import os
import json
import time
import google.generativeai as genai
from main import render_markdown, render_html  # reuse existing render functions

API_KEY = os.environ.get("GEMINI_API_KEY")
if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY not set. Re-export it in this terminal.")

genai.configure(api_key=API_KEY)
MODEL = genai.GenerativeModel("gemini-2.0-flash")


def llm(prompt, retries=5):
    for i in range(retries):
        try:
            resp = MODEL.generate_content(prompt)
            text = (resp.text or "").strip()
            if text:
                return text
            print(f"    [Empty response, retry {i+1}/{retries}]")
        except Exception as e:
            print(f"    [LLM error, retry {i+1}/{retries}]: {e}")
        time.sleep(6 * (i + 1))  # longer backoff: 6s, 12s, 18s, 24s, 30s
    return ""


with open("results.json", "r", encoding="utf-8") as f:
    accounts = json.load(f)

for account in accounts:
    company = account.get("company", "")
    brief = account.get("research_brief", "")
    for e in account.get("generated_emails", []):
        if e.get("email", "").strip():
            continue  # already has content, skip

        role = e.get("role", "Operations Leader")
        prompt = f"""You are an outbound BDR at FlytBase, the category leader in Physical AI for
industrial sites (customers include Shell, CSX, UK Police, Airbus, Anglo American, Dole, Statnett).

Write a short, specific cold outbound email to a {role} at {company}.

Company research brief (use this - do not write generic mining industry content):
{brief}

Rules:
- No {{placeholder}} style templating - write as if you know this company specifically
- Reference the specific research brief content, not generic industry trends
- Only mention Shell/Anglo American/CSX if it genuinely strengthens credibility here - don't force it
- Sound like a human who did their homework, not an AI that ran a prompt
- Keep it under 130 words
- End with a soft call-to-action for a discovery call
- Output ONLY the email (with a Subject line), no preamble
"""
        text = llm(prompt)
        e["email"] = text
        print(f"  {company} / {role}: {'OK' if text else 'STILL EMPTY - see errors above'}")
        time.sleep(4)  # gap between calls to stay under rate limit

with open("results.json", "w", encoding="utf-8") as f:
    json.dump(accounts, f, indent=2)

render_markdown(accounts)
render_html(accounts)
print("\n✅ Done — results.md and index.html regenerated with emails.")
