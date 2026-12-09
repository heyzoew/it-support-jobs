"""Rebuild the READMEs and .github/scripts/listings.json from the public IT support job list.

README.md is the front page and holds full-time roles. Each other job type gets its own README
so no file grows past what GitHub renders.

Standard library only, so the GitHub Action needs no install step.
Run: python3 update.py            (uses LIST_ID below)
     python3 update.py <list-id>  (any other public list, for local testing)
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

LIST_ID = "207e0c73-a405-4ad1-9537-d486224ca450"
API = "https://api.simplify.jobs/v2/job-list/:id/{list_id}/job-posting/active?size=500&page={page}"
APPLY = "https://simplify.jobs/p/{id}?utm_source=itsupportjob_gh"
SITE = "https://itsupportjob.org"
APPLY_BADGE = "https://img.shields.io/badge/Apply-2f5d50?style=for-the-badge"
TABLE_DAYS = 30  # tables show roles posted in the last 30 days
MAX_ROWS = 1000  # per README; keeps each file well under GitHub's render limit
MIN_ROLES = 50  # refuse to publish a near-empty list (API hiccup, list not filled yet)

HERE = Path(__file__).parent
LISTINGS = HERE / ".github" / "scripts" / "listings.json"
PERIOD = {1: "/hr", 2: "/wk", 3: "/mo", 4: "/yr", 5: "/2wk"}
CITIZEN = re.compile(r"\b(U\.?S\.? citizen(ship)?|United States citizen(ship)?)\b", re.I)

# (emoji, label, file, job types). The first is the front page.
KINDS = [
    ("💼", "Full-Time IT Support Roles", "README.md", {2}),
    ("🎓", "IT Support Internships", "README-Internships.md", {1}),
    ("🕐", "Part-Time & Contract IT Support Roles", "README-Part-Time-Contract.md", {3, 4}),
]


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


def to_row(p: dict, now: datetime, seen: dict[str, str]) -> dict:
    posted = datetime.fromisoformat(p["start_date"]).replace(tzinfo=timezone.utc)
    # first_seen: when this list first picked the role up. Roles already listed before tracking
    # started fall back to their posting date, so the first run doesn't count everything as new.
    first_seen = seen.get(p["id"]) or (now if seen else posted).isoformat(timespec="minutes")
    requirements = " ".join(p.get("requirements") or [])
    return {
        "id": p["id"],
        "company": p["job"]["company"]["name"].strip(),
        "title": p["title"].strip(),
        "type": p["job"]["type"],
        "locations": [loc["value"].removesuffix(", USA") for loc in p.get("locations") or []],
        "salary": salary(p),
        "no_sponsorship": p.get("sponsors_h1b") is False,
        "us_citizen": bool(CITIZEN.search(requirements)),
        "posted": posted.date().isoformat(),
        "age_days": max(0, (now - posted).days),
        "first_seen": first_seen,
        "apply": APPLY.format(id=p["id"]),
    }


WEEKLY_FILE = "README-Entry-Level.md"
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
ENTRY_TITLE = re.compile(r"\b(entry[- ]level|junior|jr|(?:tier|level)\s*[- ]?\s*(?:1|i)|(?:technician|analyst|specialist) i)\b", re.I)
SENIOR_TITLE = re.compile(r"\b(senior|sr|lead|manager|director|principal|supervisor)\b", re.I)
SUPPORT_TITLE = re.compile(r"help\s*desk|service desk|desktop|end[- ]user|technical support|computer support|\bIT\b.*(?:support|technician)|information technology.*support", re.I)


def us_location(location: str) -> bool:
    return (location.rsplit(", ", 1)[-1] in STATES
            or bool(re.search(r"(?:^|[, (])(?:USA|US|United States)\)?$", location, re.I)))


def weekly_roles(rows: list[dict], now: datetime) -> list[dict]:
    cutoff = now - timedelta(days=7)
    matches = []
    for row in rows:
        added = datetime.fromisoformat(row["first_seen"])
        title = row["title"]
        if not (cutoff <= added <= now and SUPPORT_TITLE.search(title)
                and ENTRY_TITLE.search(title) and not SENIOR_TITLE.search(title)):
            continue
        locations = [loc for loc in row["locations"] if us_location(loc)]
        if locations:
            matches.append((added, dict(row, locations=locations)))
    matches.sort(key=lambda match: (-match[0].timestamp(), match[1]["company"], match[1]["id"]))
    return [row for _, row in matches]


def annual_pay_floor(row: dict) -> float:
    pay = row["salary"]
    amount = re.match(r"^\$([\d,.]+)(k?)", pay)
    if not amount:
        return 0
    period = pay.partition("/")[2]
    factors = {"yr": 1, "mo": 12, "2wk": 26, "wk": 52, "hr": 2080}
    factor = factors.get(period, 1 if not period and amount[2] else 0)
    return float(amount[1].replace(",", "")) * (1000 if amount[2] else 1) * factor


def weekly_table(rows: list[dict]) -> str:
    return table(rows) if rows else "No matching roles this week. Check back after the next refresh."


def anchor(heading: str) -> str:
    """GitHub's anchor for "## <emoji> <heading>": the emoji leaves a leading hyphen."""
    return "-" + re.sub(r"[^a-z0-9 -]", "", heading.lower()).replace(" ", "-")


def age(days: int) -> str:
    return f"{days}d" if days < 30 else f"{days // 30}mo"


def location_cell(locations: list[str]) -> str:
    if len(locations) <= 1:
        return escape(locations[0]) if locations else ""
    return f"<details><summary><strong>{len(locations)} locations</strong></summary>{'<br>'.join(map(escape, locations))}</details>"


def table(rows: list[dict]) -> str:
    out = ["<table>", "<thead>", "<tr>", *(f"<th>{h}</th>" for h in ("Company", "Role", "Location", "Pay", "Application", "Age")), "</tr>", "</thead>", "<tbody>"]
    previous = None
    for r in rows:
        flags = (" 🛂" if r["no_sponsorship"] else "") + (" 🇺🇸" if r["us_citizen"] else "")
        company = "↳" if r["company"] == previous else f"<strong>{escape(r['company'])}</strong>"
        previous = r["company"]
        apply = f'<div align="center"><a href="{r["apply"]}"><img src="{APPLY_BADGE}" width="70" alt="Apply"></a></div>'
        out += ["<tr>", f"<td>{company}</td>", f"<td>{escape(r['title'])}{flags}</td>", f"<td>{location_cell(r['locations'])}</td>",
                f"<td>{r['salary']}</td>", f"<td>{apply}</td>", f"<td>{age(r['age_days'])}</td>", "</tr>"]
    return "\n".join(out + ["</tbody>", "</table>"])


def page(kind: tuple, rows: list[dict], all_rows: list[dict], now: datetime, weekly: list[dict]) -> str:
    emoji, label, file, types = kind
    mine = [r for r in rows if r["type"] in types]
    shown = [r for r in mine if r["age_days"] <= TABLE_DAYS][:MAX_ROWS]
    day_ago = (now - timedelta(hours=24)).isoformat(timespec="minutes")
    added = sum(r["first_seen"] >= day_ago for r in all_rows)
    companies = len({r["company"] for r in mine})
    nav = "\n\n".join(
        f"{e} **[{lbl}]({f}#{anchor(lbl)})** ({sum(r['type'] in t for r in all_rows):,})" for e, lbl, f, t in KINDS
    )
    spotlight = ""
    if file == "README.md":
        picks = []
        seen = set()
        for role in sorted(weekly, key=annual_pay_floor, reverse=True):
            if not annual_pay_floor(role):
                break
            key = (role["company"], role["title"], tuple(sorted(role["locations"])))
            if key not in seen:
                seen.add(key)
                picks.append(role)
            if len(picks) == 5:
                break
        spotlight = f"""### Entry-level IT support jobs added this week

Openings with published pay, highest starting rate first. Hourly rates are compared at 40 hours a week for 52 weeks.

{table(picks) if picks else "No openings with comparable pay listed this week."}

**[Browse all US entry-level IT support jobs added in the last 7 days →]({WEEKLY_FILE})**

⭐ Star this repo to find it again the next time you apply. The list updates hourly.

"""
    return f"""# IT Support Jobs

Use this repo to find and keep track of **IT support jobs in the US**: help desk, service desk, desktop support and end-user support roles, from internships and entry level up. The list is checked **every hour**, and closed roles drop off on their own.

**{added:,} roles added in the last 24 hours.** Last checked {now:%B %-d, %Y, %H:%M} UTC.

{spotlight}🌐 Search and filter every role by state, type and remote on **[itsupportjob.org]({SITE})**.

---

### Browse {len(all_rows):,} IT Support Roles by Type

{nav}

---

## Legend

- 🛂 Does NOT offer sponsorship
- 🇺🇸 Requires U.S. Citizenship
- ↳ Another role at the company above

> **Looking for something else?**
>
> The tables show roles posted in the last {TABLE_DAYS} days, newest first. Every open role, with all its locations, is in [`listings.json`](.github/scripts/listings.json).

---

## FAQs

<details>
<summary><strong>What jobs are listed here and where do they come from?</strong></summary>

IT service desk and end-user support jobs located in the US or remote in the US: help desk analyst, service desk technician, desktop support, IT support specialist and similar roles. The roles come from [Simplify](https://simplify.jobs)'s public job data. A GitHub Action rebuilds these pages every hour and drops roles that have closed.
</details>

<details>
<summary><strong>Do I need experience to apply?</strong></summary>

Not for many of them. Look in the [internships]({KINDS[1][2]}) page, and search this page (Ctrl+F or Cmd+F) for words like "entry", "junior", "Tier 1", "Level 1" or "technician". Many entry-level postings ask for a CompTIA A+ or similar certificate instead of years of experience, so read the requirements on the posting.
</details>

<details>
<summary><strong>A role is closed or isn't IT support. How do I report it?</strong></summary>

[Open an issue](../../issues/new/choose) with the link. See [CONTRIBUTING.md](CONTRIBUTING.md).
</details>

---

## {emoji} {label}

[Back to top](#it-support-jobs)

{len(mine):,} open roles at {companies:,} employers. Showing the {len(shown):,} posted in the last {TABLE_DAYS} days.

{table(shown) if shown else "_No roles of this type right now. Check back soon._"}
"""


def weekly_page(rows: list[dict]) -> str:
    return f"""# US entry-level IT support jobs added in the last 7 days

[Back to all IT support jobs](README.md)

{len(rows)} open roles, newest additions first. Titles indicate junior, entry-level, or first-tier work. Check each posting for experience requirements.

{weekly_table(rows)}
"""


def main() -> None:
    list_id = sys.argv[1] if len(sys.argv) > 1 else LIST_ID
    now = datetime.now(timezone.utc)
    seen = {r["id"]: r.get("first_seen", "") for r in json.loads(LISTINGS.read_text())} if LISTINGS.exists() else {}
    raw = [p for p in fetch(list_id) if p.get("active") and p["title"].strip().lower() != "job not found"]
    rows = sorted((to_row(p, now, seen) for p in raw), key=lambda r: (r["age_days"], r["company"].lower()))
    if len(rows) < MIN_ROLES:
        message = f"Only {len(rows)} roles came back; keeping the current files."
        if not LISTINGS.exists():  # the list is still filling for the first time: nothing to protect yet
            print(message)
            return
        sys.exit(message)
    LISTINGS.parent.mkdir(parents=True, exist_ok=True)
    LISTINGS.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    weekly = weekly_roles(rows, now)
    (HERE / WEEKLY_FILE).write_text(weekly_page(weekly))
    for kind in KINDS:
        (HERE / kind[2]).write_text(page(kind, rows, rows, now, weekly))
    print(f"{len(rows)} roles written to {', '.join(k[2] for k in KINDS)}")


if __name__ == "__main__":
    main()
