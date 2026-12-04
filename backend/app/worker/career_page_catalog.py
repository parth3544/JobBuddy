"""
Career page catalog — companies with LIVE, SEARCHABLE job boards, organized into
selectable Career Page Packages.

ATS BOARDS ONLY
Every entry is an ATS board URL: boards.greenhouse.io/<slug>, jobs.lever.co/<slug>,
jobs.ashbyhq.com/<slug> or jobs.smartrecruiters.com/<slug>. The scanner reads
these through the vendor's public JSON API — every open role with title,
location and description — and filters them by the user's keywords, levels and
location (see ats_board_scrapers.try_fetch_ats_board_jobs).

Generic "careers" marketing pages were removed on 2026-12-04. In a live scan
they returned 0 jobs (roles render with JavaScript or sit behind a search box),
while costing minutes of Playwright time per scan. Do not add a generic page:
find the company's ATS board, or leave the company out.

VERIFIED
Each board was probed live on 2026-12-04. The comment on each line is the
number of open roles located in India at that time ("global" = few or none in
India, kept for remote / global users). Re-probe before adding entries.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CareerPageEntry:
    url: str
    company: str
    ats: str
    packages: tuple[str, ...]
    regions: list[str] | None = None
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    # For ats="search": the site's own verified search URL with a "{q}" placeholder.
    search_url: str | None = None

    @property
    def package(self) -> str:
        """Primary package (kept for older callers)."""
        return self.packages[0]


CAREER_PACKAGES: list[dict[str, str]] = [
    {
        "id": "india-high-pay",
        "label": "Top-Paying Tech in India",
        "description": "Tower Research, Graviton, Databricks, Stripe, Rubrik, MongoDB, Okta, Zscaler, OpenAI, Anthropic.",
        "region": "in",
    },
    {
        "id": "india-unicorns",
        "label": "India Unicorns & Consumer Tech",
        "description": "Swiggy, Meesho, InMobi, Glance, Unacademy, Cars24.",
        "region": "in",
    },
    {
        "id": "india-fintech",
        "label": "India FinTech & Payments",
        "description": "Razorpay, CRED, Groww, Zeta, Nium, FamPay, Lendingkart.",
        "region": "in",
    },
    {
        "id": "india-saas-tech",
        "label": "India SaaS & AI Startups",
        "description": "Sarvam AI, Tekion, Hevo Data, HighRadius, Freshworks, Mindtickle, Atlan, Level AI, HackerRank.",
        "region": "in",
    },
    {
        "id": "india-engineering-centers",
        "label": "India Engineering Centers & Consultancies",
        "description": "Konrad, GitLab, Elastic, Twilio, Toast, Agoda, Airbnb, Harness, Wise, Bosch & more.",
        "region": "in",
    },
    {
        "id": "global-ai-devtools",
        "label": "Global AI, Cloud & Remote Tech",
        "description": "Stripe, Figma, Linear, OpenAI, Anthropic, Perplexity, Databricks, Cloudflare, Notion, Ramp, Coinbase & more.",
        "region": "global",
    },
]

IN = ["in"]
GLOBAL = ["global"]
IN_AND_GLOBAL = ["in", "global"]

# (company, ats board url, ats, packages, regions)  # India roles on 2026-12-04
_RAW_ENTRIES: list[tuple[str, str, str, tuple[str, ...], list[str]]] = [
    # ── Top-Paying Tech in India ─────────────────────────────────────────────
    ("Tower Research Capital", "https://boards.greenhouse.io/towerresearchcapital", "greenhouse", ("india-high-pay",), IN),  # 11
    ("Graviton Research Capital", "https://boards.greenhouse.io/gravitonresearchcapital", "greenhouse", ("india-high-pay",), IN),  # 12
    ("Databricks", "https://boards.greenhouse.io/databricks", "greenhouse", ("india-high-pay", "global-ai-devtools"), IN_AND_GLOBAL),  # 62
    ("Stripe", "https://boards.greenhouse.io/stripe", "greenhouse", ("india-high-pay", "global-ai-devtools"), IN_AND_GLOBAL),  # 43
    ("Rubrik", "https://boards.greenhouse.io/rubrik", "greenhouse", ("india-high-pay",), IN),  # 38
    ("MongoDB", "https://boards.greenhouse.io/mongodb", "greenhouse", ("india-high-pay",), IN),  # 74
    ("Okta", "https://boards.greenhouse.io/okta", "greenhouse", ("india-high-pay",), IN),  # 105
    ("Zscaler", "https://boards.greenhouse.io/zscaler", "greenhouse", ("india-high-pay",), IN),  # 90
    ("Snowflake", "https://jobs.ashbyhq.com/snowflake", "ashby", ("india-high-pay", "global-ai-devtools"), IN_AND_GLOBAL),  # 13
    ("OpenAI", "https://jobs.ashbyhq.com/openai", "ashby", ("india-high-pay", "global-ai-devtools"), IN_AND_GLOBAL),  # 13
    ("Anthropic", "https://boards.greenhouse.io/anthropic", "greenhouse", ("india-high-pay", "global-ai-devtools"), IN_AND_GLOBAL),  # 7

    # ── India Unicorns & Consumer Tech ───────────────────────────────────────
    ("Swiggy", "https://jobs.smartrecruiters.com/swiggy", "smartrecruiters", ("india-unicorns",), IN),  # 100
    ("Meesho", "https://jobs.lever.co/meesho", "lever", ("india-unicorns",), IN),  # 60
    ("InMobi", "https://boards.greenhouse.io/inmobi", "greenhouse", ("india-unicorns",), IN),  # 36
    ("Glance", "https://boards.greenhouse.io/glance", "greenhouse", ("india-unicorns",), IN),  # 11
    ("Unacademy", "https://jobs.smartrecruiters.com/unacademy", "smartrecruiters", ("india-unicorns",), IN),  # 3
    ("Cars24", "https://jobs.smartrecruiters.com/cars24", "smartrecruiters", ("india-unicorns",), IN),  # 1

    # ── India FinTech & Payments ─────────────────────────────────────────────
    ("Razorpay", "https://boards.greenhouse.io/razorpaysoftwareprivatelimited", "greenhouse", ("india-fintech",), IN),  # 12
    ("CRED", "https://jobs.lever.co/cred", "lever", ("india-fintech",), IN),  # 11
    ("Groww", "https://boards.greenhouse.io/groww", "greenhouse", ("india-fintech",), IN),  # 9
    ("Zeta", "https://jobs.lever.co/zeta", "lever", ("india-fintech",), IN),  # 33
    ("Nium", "https://jobs.lever.co/nium", "lever", ("india-fintech",), IN),  # 15
    ("FamPay", "https://jobs.lever.co/fampay", "lever", ("india-fintech",), IN),  # 10
    ("Lendingkart", "https://jobs.smartrecruiters.com/lendingkart", "smartrecruiters", ("india-fintech",), IN),  # 1

    # ── India SaaS & AI Startups ─────────────────────────────────────────────
    ("Sarvam AI", "https://jobs.ashbyhq.com/sarvam", "ashby", ("india-saas-tech",), IN),  # 47
    ("Tekion", "https://jobs.ashbyhq.com/tekion", "ashby", ("india-saas-tech",), IN),  # 55
    ("Hevo Data", "https://jobs.lever.co/hevodata", "lever", ("india-saas-tech",), IN),  # 41
    ("HighRadius", "https://boards.greenhouse.io/highradius", "greenhouse", ("india-saas-tech",), IN),  # 39
    ("Sigmoid", "https://boards.greenhouse.io/sigmoid", "greenhouse", ("india-saas-tech",), IN),  # 39
    ("Freshworks", "https://jobs.smartrecruiters.com/freshworks", "smartrecruiters", ("india-saas-tech",), IN),  # 20
    ("HackerRank", "https://boards.greenhouse.io/hackerrank", "greenhouse", ("india-saas-tech",), IN),  # 18
    ("Mindtickle", "https://jobs.lever.co/mindtickle", "lever", ("india-saas-tech",), IN),  # 16
    ("Level AI", "https://jobs.lever.co/levelai", "lever", ("india-saas-tech",), IN),  # 16
    ("Ema", "https://jobs.ashbyhq.com/ema", "ashby", ("india-saas-tech",), IN),  # 13
    ("Atlan", "https://jobs.ashbyhq.com/atlan", "ashby", ("india-saas-tech",), IN),  # 5
    ("Observe.AI", "https://boards.greenhouse.io/observeai", "greenhouse", ("india-saas-tech",), IN),  # 5
    ("Turing", "https://boards.greenhouse.io/turing", "greenhouse", ("india-saas-tech",), IN),  # 5
    ("Druva", "https://boards.greenhouse.io/druva", "greenhouse", ("india-saas-tech",), IN),  # 4
    ("Composio", "https://jobs.ashbyhq.com/composio", "ashby", ("india-saas-tech",), IN),  # 4

    # ── India Engineering Centers & Consultancies ────────────────────────────
    ("Konrad", "https://boards.greenhouse.io/konradgroup", "greenhouse", ("india-engineering-centers",), IN),  # 27
    ("GitLab", "https://boards.greenhouse.io/gitlab", "greenhouse", ("india-engineering-centers", "global-ai-devtools"), IN_AND_GLOBAL),  # 26
    ("Fivetran", "https://boards.greenhouse.io/fivetran", "greenhouse", ("india-engineering-centers", "global-ai-devtools"), IN_AND_GLOBAL),  # 25
    ("Toast", "https://boards.greenhouse.io/toast", "greenhouse", ("india-engineering-centers",), IN),  # 17
    ("Elastic", "https://boards.greenhouse.io/elastic", "greenhouse", ("india-engineering-centers",), IN),  # 16
    ("Twilio", "https://boards.greenhouse.io/twilio", "greenhouse", ("india-engineering-centers",), IN),  # 15
    ("Agoda", "https://boards.greenhouse.io/agoda", "greenhouse", ("india-engineering-centers",), IN),  # 12
    ("Harness", "https://boards.greenhouse.io/harnessinc", "greenhouse", ("india-engineering-centers",), IN),  # 12
    ("Sumo Logic", "https://boards.greenhouse.io/sumologic", "greenhouse", ("india-engineering-centers",), IN),  # 12
    ("Airwallex", "https://jobs.ashbyhq.com/airwallex", "ashby", ("india-engineering-centers",), IN),  # 11
    ("Bosch", "https://jobs.smartrecruiters.com/BoschGroup", "smartrecruiters", ("india-engineering-centers",), IN),  # 11 (first 100)
    ("Airbnb", "https://boards.greenhouse.io/airbnb", "greenhouse", ("india-engineering-centers",), IN),  # 10
    ("Coinbase", "https://boards.greenhouse.io/coinbase", "greenhouse", ("india-engineering-centers", "global-ai-devtools"), IN_AND_GLOBAL),  # 10
    ("Wise", "https://jobs.smartrecruiters.com/wise", "smartrecruiters", ("india-engineering-centers",), IN),  # 10

    # ── Global AI, Cloud & Remote Tech ───────────────────────────────────────
    ("Figma", "https://boards.greenhouse.io/figma", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Linear", "https://jobs.ashbyhq.com/linear", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Perplexity", "https://jobs.ashbyhq.com/perplexity", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Scale AI", "https://boards.greenhouse.io/scaleai", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Airbyte", "https://jobs.ashbyhq.com/airbyte", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Cloudflare", "https://boards.greenhouse.io/cloudflare", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Grafana Labs", "https://boards.greenhouse.io/grafanalabs", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Tailscale", "https://boards.greenhouse.io/tailscale", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("PostHog", "https://jobs.ashbyhq.com/posthog", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Notion", "https://jobs.ashbyhq.com/notion", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Discord", "https://boards.greenhouse.io/discord", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Reddit", "https://boards.greenhouse.io/reddit", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Airtable", "https://boards.greenhouse.io/airtable", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Asana", "https://boards.greenhouse.io/asana", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Zapier", "https://jobs.ashbyhq.com/zapier", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Ramp", "https://jobs.ashbyhq.com/ramp", "ashby", ("global-ai-devtools",), GLOBAL),
    ("Brex", "https://boards.greenhouse.io/brex", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Mercury", "https://boards.greenhouse.io/mercury", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Gusto", "https://boards.greenhouse.io/gusto", "greenhouse", ("global-ai-devtools",), GLOBAL),
    ("Faire", "https://boards.greenhouse.io/faire", "greenhouse", ("global-ai-devtools",), GLOBAL),
]

CATALOG: list[CareerPageEntry] = [
    CareerPageEntry(url=url, company=company, ats=ats, packages=pkgs, regions=regions)
    for company, url, ats, pkgs, regions in _RAW_ENTRIES
]


def get_catalog_packages() -> list[dict]:
    """Return package metadata with live entry counts."""
    counts: dict[str, int] = {}
    for entry in CATALOG:
        for pkg in entry.packages:
            counts[pkg] = counts.get(pkg, 0) + 1
    return [{**pkg, "count": counts.get(pkg["id"], 0)} for pkg in CAREER_PACKAGES]


def get_catalog_urls(
    user_regions: list[str] | None = None,
    selected_packages: list[str] | None = None,
) -> list[str]:
    """
    Return catalog URLs matching selected_packages and user_regions.
    If selected_packages is None, defaults to all region-matching packages so
    every user automatically gets the predefined catalog out of the box.
    """
    pkg_set = set(selected_packages) if selected_packages is not None else None
    urls: list[str] = []
    seen: set[str] = set()
    for entry in CATALOG:
        if pkg_set is not None and not pkg_set.intersection(entry.packages):
            continue
        if user_regions is not None and entry.regions is not None:
            allow_global = pkg_set is not None or "global" in user_regions
            if "global" in entry.regions and not any(r in entry.regions for r in user_regions):
                if not allow_global:
                    continue
            elif not any(r in entry.regions for r in user_regions) and "global" not in entry.regions:
                continue
        if entry.url not in seen:
            seen.add(entry.url)
            urls.append(entry.url)
    return urls
