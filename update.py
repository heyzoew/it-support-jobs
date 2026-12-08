"""Rebuild README.md and listings.json from the public IT support job list.

Standard library only, so the GitHub Action needs no install step.
Run: python3 update.py            (uses LIST_ID below)
     python3 update.py <list-id>  (any other public list, for local testing)
"""

from __future__ import annotations

import json
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

LIST_ID = "207e0c73-a405-4ad1-9537-d486224ca450"
API = "https://api.simplify.jobs/v2/job-list/:id/{list_id}/job-posting/active?size=500&page={page}"
APPLY = "https://simplify.jobs/p/{id}?utm_source=itsupportjob_gh"
README_DAYS = 30  # GitHub stops rendering very long READMEs, so the table keeps recent roles only
MAX_README_ROWS = 2500  # keeps README.md well under GitHub's ~512 KB render limit
MIN_ROLES = 50  # refuse to publish a near-empty list (API hiccup, list not filled yet)

HERE = Path(__file__).parent
SECTIONS = [  # (job.type, heading, anchor)
    (2, "Full-Time Roles", "full-time-roles"),
    (1, "Internships", "internships"),
    (3, "Part-Time Roles", "part-time-roles"),
    (4, "Contract Roles", "contract-roles"),
]
PERIOD = {1: "/hr", 2: "/wk", 3: "/mo", 4: "/yr", 5: "/2wk"}


def fetch(list_id: str) -> list[dict]:
    items, page = [], 0  # the API's pages are 0-indexed
    while True:
        req = urllib.request.Request(API.format(list_id=list_id, page=page), headers={"User-Agent": "it-support-jobs"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.load(resp)
        items += data["items"]
        if page + 1 >= data["pages"]:
            return items
        page += 1


def money(value: float, period: int | None) -> str:
    if period == 1 or value < 1000:
        return f"${value:,.0f}" if value >= 10 else f"${value:,.2f}"
    return f"${value / 1000:,.0f}k"


def salary(p: dict) -> str:
    lo, hi, period = p.get("min_salary"), p.get("max_salary"), p.get("salary_period")
    if not lo and not hi:
        return ""
    lo, hi = lo or hi, hi or lo
    text = money(lo, period) if lo == hi else f"{money(lo, period)}-{money(hi, period)}"
    return text + PERIOD.get(period, "")


def location(p: dict) -> str:
    values = [loc["value"].removesuffix(", USA") for loc in p.get("locations") or []]
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    return f"{values[0]} + {len(values) - 1} more"


def to_row(p: dict, now: datetime, seen: dict[str, str]) -> dict:
    posted = datetime.fromisoformat(p["start_date"]).replace(tzinfo=timezone.utc)
    # first_seen: when this list first picked the role up. Roles already listed before tracking
    # started fall back to their posting date, so the first run doesn't count everything as new.
    first_seen = seen.get(p["id"]) or (now.isoformat(timespec="minutes") if seen else posted.isoformat(timespec="minutes"))
    return {
        "id": p["id"],
        "company": p["job"]["company"]["name"],
        "title": p["title"].strip(),
        "type": p["job"]["type"],
        "locations": [loc["value"] for loc in p.get("locations") or []],
        "location": location(p),
        "salary": salary(p),
        "posted": posted.date().isoformat(),
        "age_days": max(0, (now - posted).days),
        "first_seen": first_seen,
        "apply": APPLY.format(id=p["id"]),
    }


def table(rows: list[dict]) -> str:
    head = "| Company | Role | Location | Pay | Age | Apply |\n|---|---|---|---|---|---|\n"
    cell = lambda s: escape(s).replace("|", "&#124;")  # noqa: E731
    return head + "".join(
        f"| **{cell(r['company'])}** | {cell(r['title'])} | {cell(r['location'])} | {r['salary']} "
        f"| {r['age_days']}d | [Apply]({r['apply']}) |\n"
        for r in rows
    )


def readme(rows: list[dict], now: datetime) -> str:
    recent = [r for r in rows if r["age_days"] <= README_DAYS][:MAX_README_ROWS]
    by_type = {t: [r for r in recent if r["type"] == t] for t, _, _ in SECTIONS}
    companies = len({r["company"] for r in rows})
    day_ago = (now - timedelta(hours=24)).isoformat(timespec="minutes")
    added = sum(r["first_seen"] >= day_ago for r in rows)
    lines = [
        "# IT Support Jobs",
        "",
        f"**{added:,} roles added in the last 24 hours.** {len(rows):,} open IT support roles at {companies:,} "
        "US employers, checked every hour.",
        "Help desk, service desk, desktop support and end-user support jobs, from entry level up.",
        "",
        f"Last checked: {now:%B %-d, %Y, %H:%M} UTC. The tables below show the {len(recent):,} roles posted in the last "
        f"{README_DAYS} days, newest first. Every open role is in [`listings.json`](listings.json).",
        "",
        "| Section | Roles |",
        "|---|---|",
        *(f"| [{name}](#{anchor}) | {len(by_type[t]):,} |" for t, name, anchor in SECTIONS if by_type[t]),
        "",
    ]
    for t, name, _ in SECTIONS:
        if by_type[t]:
            lines += [f"## {name}", "", table(by_type[t])]
    lines += [
        "## About this list",
        "",
        "The roles come from [Simplify](https://simplify.jobs)'s public job data, filtered to IT service desk "
        "and end-user support jobs located in the US or remote in the US. A GitHub Action rebuilds this page "
        "every hour and drops roles that have closed. Apply links open the posting on Simplify, which links "
        "to the employer's own application.",
        "",
        "Spotted a closed role or a job that is not IT support? [Open an issue](../../issues/new).",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    list_id = sys.argv[1] if len(sys.argv) > 1 else LIST_ID
    now = datetime.now(timezone.utc)
    old = HERE / "listings.json"
    seen = {r["id"]: r.get("first_seen", "") for r in json.loads(old.read_text())} if old.exists() else {}
    raw = [p for p in fetch(list_id) if p.get("active") and p["title"].strip().lower() != "job not found"]
    rows = sorted((to_row(p, now, seen) for p in raw), key=lambda r: (r["age_days"], r["company"].lower()))
    if len(rows) < MIN_ROLES:
        message = f"Only {len(rows)} roles came back; keeping the current files."
        if not old.exists():  # the list is still filling for the first time: nothing to protect yet
            print(message)
            return
        sys.exit(message)
    (HERE / "listings.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    (HERE / "README.md").write_text(readme(rows, now))
    counts = Counter(r["type"] for r in rows)
    print(f"{len(rows)} roles written; by type {dict(counts)}")


if __name__ == "__main__":
    main()
