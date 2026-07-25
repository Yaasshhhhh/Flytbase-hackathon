"""
Fixes the 'Unknown' company name bug. No API calls - just relabels
existing results.json entries with their correct company name, based
on the order they were generated in (same order as SEED_CANDIDATES in main.py).

Run from the same folder as main.py:
  python fix_names.py
"""
import json
from main import render_markdown, render_html, SEED_CANDIDATES

with open("results.json", "r", encoding="utf-8") as f:
    accounts = json.load(f)

if len(accounts) != len(SEED_CANDIDATES):
    print(f"WARNING: results.json has {len(accounts)} entries but SEED_CANDIDATES has "
          f"{len(SEED_CANDIDATES)}. Order-based mapping may be wrong - check manually.")

for account, seed in zip(accounts, SEED_CANDIDATES):
    if account.get("company") in (None, "", "Unknown"):
        account["company"] = seed["name"]
        account["country"] = account.get("country") or seed["country"]
        account["commodity"] = account.get("commodity") or seed["commodity"]
        print(f"  Fixed: -> {seed['name']}")

with open("results.json", "w", encoding="utf-8") as f:
    json.dump(accounts, f, indent=2)

render_markdown(accounts)
render_html(accounts)
print("\n✅ Done — company names fixed, results.md and index.html regenerated.")
