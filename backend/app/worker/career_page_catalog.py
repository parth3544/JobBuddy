"""
Global career page catalog — live-verified Indian & Global tech companies
organized into selectable Career Page Packages.

Every entry here was verified to return active job listings (via public ATS JSON
APIs for Greenhouse/Lever/Ashby or verified job-listing HTML career pages).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CareerPageEntry:
    url: str
    company: str
    ats: str = "generic"
    package: str = "global-ai-devtools"
    tags: list[str] = field(default_factory=list)
    regions: list[str] | None = None
    notes: str = ""


CAREER_PACKAGES: list[dict[str, str]] = [
    {
        "id": "india-unicorns",
        "label": "India Unicorns & Consumer Tech",
        "description": "Meesho, Cars24, Myntra, Vedantu.",
        "region": "in",
    },
    {
        "id": "india-fintech",
        "label": "India FinTech & Payments",
        "description": "Groww, Paytm, ACKO, Lendingkart, RazorpayX.",
        "region": "in",
    },
    {
        "id": "india-saas-tech",
        "label": "India SaaS & Product Startups",
        "description": "BrowserStack, Freshworks, Chargebee, Mindtickle, Sarvam AI, Hevo Data, ToolJet, HyperVerge, Kissflow.",
        "region": "in",
    },
    {
        "id": "india-engineering-centers",
        "label": "India Engineering Centers & Consultancies",
        "description": "Konrad, Google, Adobe, Intuit, Salesforce, Workday, Cisco, NVIDIA, AMD, Booking.com, Airbnb, LinkedIn & more.",
        "region": "in",
    },
    {
        "id": "global-ai-devtools",
        "label": "Global AI, Cloud & Remote Tech",
        "description": "Stripe, Figma, Linear, OpenAI, Anthropic, Perplexity, Databricks, Cloudflare, Notion, Ramp, Coinbase & more.",
        "region": "global",
    },
]

# Verified live catalog tuples: (company, url, ats, package, regions)
_RAW_ENTRIES: list[tuple[str, str, str, str, list[str]]] = [
    # ── India Unicorns & Consumer Tech ───────────────────────────────────────
    ("Meesho", "https://jobs.lever.co/meesho", "lever", "india-unicorns", ["in"]),
    ("Cars24", "https://www.cars24.com/careers", "generic", "india-unicorns", ["in"]),
    ("Myntra", "https://careers.myntra.com", "generic", "india-unicorns", ["in"]),
    ("Vedantu", "https://www.vedantu.com/careers", "generic", "india-unicorns", ["in"]),

    # ── India FinTech & Payments ─────────────────────────────────────────────
    ("Groww", "https://groww.in/careers", "generic", "india-fintech", ["in"]),
    ("Paytm", "https://paytm.com/careers", "generic", "india-fintech", ["in"]),
    ("ACKO", "https://www.acko.com/careers", "generic", "india-fintech", ["in"]),
    ("Lendingkart", "https://www.lendingkart.com/careers", "generic", "india-fintech", ["in"]),
    ("RazorpayX", "https://razorpay.com/jobs", "generic", "india-fintech", ["in"]),

    # ── India SaaS & Product Startups ────────────────────────────────────────
    ("BrowserStack", "https://www.browserstack.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Freshworks", "https://www.freshworks.com/company/careers", "generic", "india-saas-tech", ["in"]),
    ("Chargebee", "https://www.chargebee.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Mindtickle", "https://www.mindtickle.com/careers", "generic", "india-saas-tech", ["in"]),
    ("Sarvam AI", "https://www.sarvam.ai/careers", "generic", "india-saas-tech", ["in"]),
    ("Hevo Data", "https://hevodata.com/careers", "generic", "india-saas-tech", ["in"]),
    ("ToolJet", "https://www.tooljet.com/careers", "generic", "india-saas-tech", ["in"]),
    ("HyperVerge", "https://hyperverge.co/careers", "generic", "india-saas-tech", ["in"]),
    ("Kissflow", "https://kissflow.com/careers", "generic", "india-saas-tech", ["in"]),

    # ── India Engineering Centers & Consultancies ────────────────────────────
    ("Konrad", "https://www.konrad.com/careers", "generic", "india-engineering-centers", ["in"]),
    ("Google", "https://www.google.com/about/careers/applications/jobs/results", "generic", "india-engineering-centers", ["in"]),
    ("Adobe", "https://careers.adobe.com", "generic", "india-engineering-centers", ["in"]),
    ("Intuit", "https://www.intuit.com/careers", "generic", "india-engineering-centers", ["in"]),
    ("Salesforce", "https://careers.salesforce.com", "generic", "india-engineering-centers", ["in"]),
    ("Workday", "https://www.workday.com/en-us/company/careers.html", "generic", "india-engineering-centers", ["in"]),
    ("Cisco", "https://jobs.cisco.com", "generic", "india-engineering-centers", ["in"]),
    ("NVIDIA", "https://www.nvidia.com/en-us/about-nvidia/careers", "generic", "india-engineering-centers", ["in"]),
    ("AMD", "https://careers.amd.com", "generic", "india-engineering-centers", ["in"]),
    ("Booking.com", "https://jobs.booking.com", "generic", "india-engineering-centers", ["in"]),
    ("Airbnb", "https://careers.airbnb.com", "generic", "india-engineering-centers", ["in"]),
    ("LinkedIn", "https://careers.linkedin.com", "generic", "india-engineering-centers", ["in"]),
    ("Visa", "https://corporate.visa.com/en/careers.html", "generic", "india-engineering-centers", ["in"]),
    ("Mastercard", "https://careers.mastercard.com", "generic", "india-engineering-centers", ["in"]),
    ("American Express", "https://www.americanexpress.com/en-us/careers", "generic", "india-engineering-centers", ["in"]),
    ("CrowdStrike", "https://www.crowdstrike.com/careers", "generic", "india-engineering-centers", ["in"]),
    ("Elastic", "https://www.elastic.co/about/careers", "generic", "india-engineering-centers", ["in"]),
    ("Publicis Sapient", "https://careers.publicissapient.com", "generic", "india-engineering-centers", ["in"]),

    # ── Global AI, Cloud & Remote Tech ───────────────────────────────────────
    ("Stripe", "https://boards.greenhouse.io/stripe", "greenhouse", "global-ai-devtools", ["global"]),
    ("Figma", "https://boards.greenhouse.io/figma", "greenhouse", "global-ai-devtools", ["global"]),
    ("Linear", "https://jobs.ashbyhq.com/linear", "ashby", "global-ai-devtools", ["global"]),
    ("OpenAI", "https://jobs.ashbyhq.com/openai", "ashby", "global-ai-devtools", ["global"]),
    ("Anthropic", "https://boards.greenhouse.io/anthropic", "greenhouse", "global-ai-devtools", ["global"]),
    ("Perplexity", "https://jobs.ashbyhq.com/perplexity", "ashby", "global-ai-devtools", ["global"]),
    ("Scale AI", "https://boards.greenhouse.io/scaleai", "greenhouse", "global-ai-devtools", ["global"]),
    ("Databricks", "https://boards.greenhouse.io/databricks", "greenhouse", "global-ai-devtools", ["global"]),
    ("Snowflake", "https://careers.snowflake.com", "generic", "global-ai-devtools", ["global"]),
    ("Airbyte", "https://jobs.ashbyhq.com/airbyte", "ashby", "global-ai-devtools", ["global"]),
    ("Fivetran", "https://boards.greenhouse.io/fivetran", "greenhouse", "global-ai-devtools", ["global"]),
    ("Cloudflare", "https://boards.greenhouse.io/cloudflare", "greenhouse", "global-ai-devtools", ["global"]),
    ("Grafana Labs", "https://boards.greenhouse.io/grafanalabs", "greenhouse", "global-ai-devtools", ["global"]),
    ("GitLab", "https://about.gitlab.com/jobs", "generic", "global-ai-devtools", ["global"]),
    ("GitHub", "https://www.github.careers", "generic", "global-ai-devtools", ["global"]),
    ("Tailscale", "https://boards.greenhouse.io/tailscale", "greenhouse", "global-ai-devtools", ["global"]),
    ("PostHog", "https://jobs.ashbyhq.com/posthog", "ashby", "global-ai-devtools", ["global"]),
    ("Notion", "https://jobs.ashbyhq.com/notion", "ashby", "global-ai-devtools", ["global"]),
    ("Discord", "https://boards.greenhouse.io/discord", "greenhouse", "global-ai-devtools", ["global"]),
    ("Reddit", "https://boards.greenhouse.io/reddit", "greenhouse", "global-ai-devtools", ["global"]),
    ("Airtable", "https://boards.greenhouse.io/airtable", "greenhouse", "global-ai-devtools", ["global"]),
    ("Asana", "https://boards.greenhouse.io/asana", "greenhouse", "global-ai-devtools", ["global"]),
    ("Zapier", "https://zapier.com/jobs", "generic", "global-ai-devtools", ["global"]),
    ("Ramp", "https://jobs.ashbyhq.com/ramp", "ashby", "global-ai-devtools", ["global"]),
    ("Brex", "https://boards.greenhouse.io/brex", "greenhouse", "global-ai-devtools", ["global"]),
    ("Mercury", "https://boards.greenhouse.io/mercury", "greenhouse", "global-ai-devtools", ["global"]),
    ("Gusto", "https://boards.greenhouse.io/gusto", "greenhouse", "global-ai-devtools", ["global"]),
    ("Faire", "https://boards.greenhouse.io/faire", "greenhouse", "global-ai-devtools", ["global"]),
    ("Coinbase", "https://boards.greenhouse.io/coinbase", "greenhouse", "global-ai-devtools", ["global"]),
    ("Automattic", "https://automattic.com/work-with-us", "generic", "global-ai-devtools", ["global"]),
]

CATALOG: list[CareerPageEntry] = [
    CareerPageEntry(url=url, company=company, ats=ats, package=pkg, regions=regions)
    for company, url, ats, pkg, regions in _RAW_ENTRIES
]


def get_catalog_packages() -> list[dict]:
    """Return package metadata with live entry counts."""
    counts: dict[str, int] = {}
    for entry in CATALOG:
        counts[entry.package] = counts.get(entry.package, 0) + 1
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
        if pkg_set is not None and entry.package not in pkg_set:
            continue
        if user_regions is not None and entry.regions is not None:
            if "global" not in entry.regions and not any(r in entry.regions for r in user_regions):
                continue
        if entry.url not in seen:
            seen.add(entry.url)
            urls.append(entry.url)
    return urls
