"""
FlytBase BDR Hackathon - Outbound Track
Pipeline: Account ID -> Contact Discovery -> Account Research -> Personalized Emails

Setup:
  export GROQ_API_KEY="your_key"     (Mac/Linux)
  $env:GROQ_API_KEY="your_key"       (Windows PowerShell)
  pip install groq ddgs pandas

Run:
  python main.py
"""

import os
import json
import time
import re
from ddgs import DDGS
from groq import Groq

# ---------- SETUP ----------
API_KEY = os.environ.get("GROQ_API_KEY")
if not API_KEY:
    raise RuntimeError("GROQ_API_KEY not set. Run: export GROQ_API_KEY='your_key'")

client = Groq(api_key=API_KEY)
MODEL_NAME = "llama-3.3-70b-versatile"


def llm(prompt, retries=4):
    """Call Groq with basic retry on rate-limit/transient errors."""
    for i in range(retries):
        try:
            resp = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.7,
            )
            text = (resp.choices[0].message.content or "").strip()
            if text:
                return text
            print(f"  [Empty response, retry {i+1}/{retries}]")
        except Exception as e:
            print(f"  [LLM error, retry {i+1}/{retries}]: {e}")
        time.sleep(4 * (i + 1))
    return ""


def search(query, max_results=6):
    """Free, no-key web search via DuckDuckGo."""
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
        return results
    except Exception as e:
        print(f"  [Search error]: {e}")
        return []


def extract_json(text):
    """Pull JSON out of an LLM response, tolerant of markdown fences or extra prose."""
    cleaned = re.sub(r"^```(json)?", "", text.strip())
    cleaned = re.sub(r"```$", "", cleaned.strip())
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except Exception:
            return None
    return None


# ---------- REFERENCE ACCOUNT (SQM) ----------
SQM_PROFILE = {
    "company": "Sociedad Quimica y Minera de Chile (SQM)",
    "country": "Chile",
    "commodities": ["Lithium (Atacama brine)", "Iodine", "Specialty plant nutrition", "Industrial chemicals"],
    "scale": "One of the world's largest lithium producers; multi-billion USD revenue; operations across remote Atacama Desert sites",
    "operational_profile": "Large-scale, remote, hazardous 24/7 extraction and processing sites, historically reliant on contracted inspection/maintenance crews",
}

SEED_CANDIDATES = [
    {"name": "Codelco", "country": "Chile", "commodity": "Copper"},
    {"name": "Antofagasta plc", "country": "Chile", "commodity": "Copper"},
    {"name": "Southern Copper Corporation", "country": "Peru/Mexico", "commodity": "Copper"},
    {"name": "Vale S.A.", "country": "Brazil", "commodity": "Iron Ore"},
    {"name": "Albemarle Corporation (Chile operations)", "country": "Chile", "commodity": "Lithium"},
]

TARGET_ROLES = ["Head of Operations", "VP of HSE", "Site Director"]


# ---------- STAGE 1: ACCOUNT IDENTIFICATION ----------
def stage1_account_identification():
    print("\n=== STAGE 1: Account Identification ===")
    accounts = []
    for cand in SEED_CANDIDATES:
        query = f"{cand['name']} mining operations Latin America 2025 2026 scale sites"
        results = search(query, max_results=4)
        snippets = "\n".join(f"- {r.get('title','')}: {r.get('body','')}" for r in results)

        prompt = f"""You are a B2B sales research analyst.
Reference account (ICP anchor): {json.dumps(SQM_PROFILE, indent=2)}

Candidate company: {cand['name']} ({cand['country']}, {cand['commodity']})

Recent search snippets about this candidate:
{snippets if snippets else "No search results found."}

Task: Assess whether this candidate fits the ICP modeled on SQM (large-scale, remote, hazardous
24/7 extraction sites in Latin America, similar operational scale).
Respond ONLY with raw JSON, no markdown fences, no extra text, in this exact format:
{{"company": "{cand['name']}", "country": "{cand['country']}", "commodity": "{cand['commodity']}", "fits_icp": true, "reasoning": "2-3 sentences citing specific, real signals from the snippets above (or state if evidence is thin)"}}
"""
        raw = llm(prompt)
        parsed = extract_json(raw)
        if parsed:
            parsed.setdefault("company", cand["name"])
            parsed.setdefault("country", cand["country"])
            parsed.setdefault("commodity", cand["commodity"])
            accounts.append(parsed)
        else:
            accounts.append({
                "company": cand["name"],
                "country": cand["country"],
                "commodity": cand["commodity"],
                "fits_icp": None,
                "reasoning": "LLM output could not be parsed as JSON - see raw_output",
                "raw_output": raw,
            })
        print(f"  Processed: {cand['name']}")
        time.sleep(1)
    return accounts


# ---------- STAGE 2: CONTACT DISCOVERY ----------
def stage2_contact_discovery(accounts):
    print("\n=== STAGE 2: Contact Discovery ===")
    for account in accounts:
        company = account.get("company", "")
        # simplify e.g. "Albemarle Corporation (Chile operations)" -> "Albemarle"
        company_key = re.split(r"[,(]", company)[0].strip()
        first_word = company_key.split()[0] if company_key else company_key

        contacts = []
        for role in TARGET_ROLES:
            query = f'site:linkedin.com/in "{role}" "{company_key}"'
            results = search(query, max_results=5)
            for r in results:
                url = r.get("href", "")
                title = r.get("title", "")
                body = r.get("body", "")
                if "linkedin.com/in" not in url:
                    continue
                # Only keep if the company name genuinely appears in the result -
                # otherwise it's a generic role match, not a verified contact at this company.
                haystack = (title + " " + body).lower()
                if first_word.lower() not in haystack:
                    continue
                contacts.append({
                    "role_searched": role,
                    "linkedin_title": title,
                    "linkedin_url": url,
                })
            time.sleep(1)
        account["contacts_found"] = contacts
        if not contacts:
            account["contact_discovery_note"] = (
                f"No LinkedIn contacts could be verified as belonging to {company} via free search. "
                f"Free-tier search doesn't reliably surface named individuals per company - "
                f"a paid enrichment tool (Apollo, Clay) would be needed for reliable coverage here."
            )
        print(f"  {company}: {len(contacts)} verified contact(s) found")
    return accounts


# ---------- STAGE 3: ACCOUNT RESEARCH ----------
def stage3_account_research(accounts):
    print("\n=== STAGE 3: Account Research ===")
    for account in accounts:
        company = account.get("company", "")
        query = f"{company} news 2025 2026 expansion safety technology investment mining"
        results = search(query, max_results=5)
        snippets = "\n".join(f"- {r.get('title','')}: {r.get('body','')}" for r in results)

        prompt = f"""You are a B2B research analyst writing an account brief for a sales rep.

Company: {company}
Recent search snippets:
{snippets if snippets else "No recent snippets found."}

FlytBase's angle: Autonomous drone inspection technology that replaces contracted human crews
for inspection at hazardous, 24/7 mining/extraction sites (reduces safety risk, cost, downtime).

Task: Write a research brief (4-6 sentences) that:
1. Summarizes real, verifiable recent news/operational context for this company (only use info
   from snippets above - do not invent facts)
2. Identifies any explicit or implicit signal of technology investment, safety initiatives, or expansion
3. Connects this back to FlytBase's angle - why autonomous drone inspection would matter to THIS
   specific company right now
If the snippets are too thin to support a claim, say so explicitly rather than fabricating.

Respond with plain text only (no JSON, no markdown headers).
"""
        brief = llm(prompt)
        account["research_brief"] = brief
        account["research_sources"] = [r.get("href", "") for r in results]
        print(f"  Researched: {company}")
        time.sleep(1)
    return accounts


# ---------- STAGE 4: PERSONALIZED EMAIL GENERATION ----------
def stage4_generate_emails(accounts):
    print("\n=== STAGE 4: Personalized Email Generation ===")
    for account in accounts:
        company = account.get("company", "")
        brief = account.get("research_brief", "")
        contacts = account.get("contacts_found", [])
        target_contacts = contacts if contacts else [
            {"role_searched": r, "linkedin_title": "(no verified contact found)", "linkedin_url": ""}
            for r in TARGET_ROLES[:1]
        ]

        emails = []
        for contact in target_contacts[:2]:
            role = contact.get("role_searched", "Operations Leader")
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
            email_text = llm(prompt)
            emails.append({
                "role": role,
                "contact_linkedin": contact.get("linkedin_url", ""),
                "email": email_text,
            })
            time.sleep(1)
        account["generated_emails"] = emails
        print(f"  Emails generated for: {company}")
    return accounts


# ---------- RENDER OUTPUT ----------
def render_markdown(accounts, path="results.md"):
    lines = ["# FlytBase Outbound Agent - Results\n"]
    lines.append(f"**Reference Account (ICP anchor):** {SQM_PROFILE['company']}\n")
    for a in accounts:
        lines.append(f"\n## {a.get('company','Unknown')}")
        lines.append(f"- **Country/Commodity:** {a.get('country','?')} / {a.get('commodity','?')}")
        lines.append(f"- **Fits ICP:** {a.get('fits_icp')}")
        lines.append(f"- **Reasoning:** {a.get('reasoning','')}")
        lines.append(f"\n**Research Brief:**\n{a.get('research_brief','')}")
        lines.append("\n**Contacts Found:**")
        if a.get("contacts_found"):
            for c in a.get("contacts_found", []):
                lines.append(f"- {c.get('role_searched')}: [{c.get('linkedin_title')}]({c.get('linkedin_url')})")
        else:
            lines.append(f"- _{a.get('contact_discovery_note', 'None found.')}_")
        lines.append("\n**Generated Emails:**")
        for e in a.get("generated_emails", []):
            body = e.get("email", "").replace("\n", "\n> ")
            lines.append(f"\n> **To:** {e.get('role')} ({e.get('contact_linkedin') or 'no verified contact'})\n>\n> {body}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"\nWrote {path}")


def render_html(accounts, path="index.html"):
    html = [
        "<html><head><meta charset='utf-8'><title>FlytBase Outbound Agent</title>",
        "<style>body{font-family:sans-serif;max-width:900px;margin:40px auto;padding:0 20px;"
        "background:#0d1117;color:#e6edf3}",
        "h1{color:#58a6ff} h2{color:#79c0ff;border-bottom:1px solid #30363d;padding-bottom:6px;margin-top:40px}",
        "blockquote{background:#161b22;border-left:3px solid #58a6ff;padding:12px;margin:10px 0;"
        "white-space:pre-wrap}",
        "a{color:#58a6ff} .meta{color:#8b949e;font-size:14px} .note{color:#d29922;font-style:italic}"
        "</style></head><body>",
    ]
    html.append(f"<h1>FlytBase Outbound Agent — Results</h1><p class='meta'>ICP anchor: {SQM_PROFILE['company']}</p>")
    for a in accounts:
        html.append(f"<h2>{a.get('company','Unknown')}</h2>")
        html.append(f"<p class='meta'>{a.get('country','?')} · {a.get('commodity','?')} · Fits ICP: {a.get('fits_icp')}</p>")
        html.append(f"<p>{a.get('reasoning','')}</p>")
        html.append(f"<p><b>Research Brief:</b> {a.get('research_brief','')}</p>")
        html.append("<p><b>Contacts:</b></p>")
        if a.get("contacts_found"):
            html.append("<ul>")
            for c in a.get("contacts_found", []):
                html.append(f"<li>{c.get('role_searched')}: <a href='{c.get('linkedin_url')}' target='_blank'>{c.get('linkedin_title')}</a></li>")
            html.append("</ul>")
        else:
            html.append(f"<p class='note'>{a.get('contact_discovery_note','None found.')}</p>")
        for e in a.get("generated_emails", []):
            html.append(f"<blockquote><b>To:</b> {e.get('role')} ({e.get('contact_linkedin') or 'no verified contact'})\n\n{e.get('email','')}</blockquote>")
    html.append("</body></html>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html))
    print(f"Wrote {path}")


# ---------- MAIN ----------
if __name__ == "__main__":
    accounts = stage1_account_identification()
    accounts = stage2_contact_discovery(accounts)
    accounts = stage3_account_research(accounts)
    accounts = stage4_generate_emails(accounts)

    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(accounts, f, indent=2)
    print("\nWrote results.json")

    render_markdown(accounts)
    render_html(accounts)

    print("\n✅ Pipeline complete. Check results.json, results.md, index.html")
