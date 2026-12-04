"""Career-page search resolver (app/worker/career_search.py). No network: fixtures + a fake fetcher."""
from urllib.parse import parse_qs, urlparse

import pytest

import app.worker.career_search as cs


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(cs, "_cached_plan", lambda url: None)
    monkeypatch.setattr(cs, "_store_plan", lambda plan: None)


def links_extractor(html, url):
    """Toy extractor: every <a class=job> is a job."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    return [{"title": a.get_text(strip=True), "url": a["href"]} for a in soup.select("a.job")]


def jobs_page(titles):
    return "<html><body>" + "".join(f'<a class="job" href="/jobs/{i}">{t}</a>' for i, t in enumerate(titles)) + "</body></html>"


# ── detection ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("html,kind,board", [
    ('<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>', "ats", "https://boards.greenhouse.io/acme"),
    ('<iframe src="https://job-boards.greenhouse.io/acme-inc/jobs"></iframe>', "ats", "https://boards.greenhouse.io/acme-inc"),
    ('<a href="https://jobs.lever.co/acme">Jobs</a>', "ats", "https://jobs.lever.co/acme"),
    ('<a href="https://jobs.ashbyhq.com/acme">Jobs</a>', "ats", "https://jobs.ashbyhq.com/acme"),
    ('<a href="https://careers.smartrecruiters.com/Acme1">Jobs</a>', "ats", "https://jobs.smartrecruiters.com/Acme1"),
    ('<iframe src="https://acme.wd5.myworkdayjobs.com/en-US/External"></iframe>', "workday", "https://acme.wd5.myworkdayjobs.com/External"),
])
def test_detects_embedded_ats(html, kind, board):
    plan = cs.detect_ats_in_html(html)
    assert plan and plan.kind == kind and plan.board_url == board


def test_ignores_greenhouse_embed_path_as_slug():
    assert cs.detect_ats_in_html('<a href="https://boards.greenhouse.io/embed">x</a>') is None


def test_search_form_template_keeps_hidden_fields_and_action():
    html = """
      <form action="/careers/search" method="get" role="search">
        <input type="hidden" name="lang" value="en">
        <input type="text" name="keywords" placeholder="Search jobs">
        <button>Search</button>
      </form>"""
    t = cs.find_search_form_template(html, "https://acme.com/careers")
    assert t.startswith("https://acme.com/careers/search?")
    q = parse_qs(urlparse(cs.fill_template(t, "data engineer")).query)
    assert q == {"lang": ["en"], "keywords": ["data engineer"]}


def test_post_forms_and_newsletter_forms_are_ignored():
    html = """
      <form method="post" action="/apply"><input name="q"></form>
      <form method="get" action="/subscribe"><input type="email" name="email"></form>"""
    assert cs.find_search_form_template(html, "https://acme.com/careers") is None


def test_jobs_link_found_by_text():
    html = '<a href="https://jobs.acme.com/search">View open roles</a><a href="/about">About</a>'
    assert cs.find_jobs_link(html, "https://acme.com/careers") == "https://jobs.acme.com/search"


# ── discovery ────────────────────────────────────────────────────────────────

def test_param_probe_keeps_the_parameter_the_site_honors():
    """The site filters on ?keyword= only. ?q= and ?search= return the full list."""
    all_jobs = ["Data Engineer", "Sales Manager", "Recruiter"]

    def fetch(url):
        qs = parse_qs(urlparse(url).query)
        kw = (qs.get("keyword") or [""])[0].lower()
        if kw:
            return True, jobs_page([t for t in all_jobs if kw in t.lower()])
        return True, jobs_page(all_jobs)

    plan = cs.resolve_plan("https://acme.com/careers", "data engineer", links_extractor, fetch)
    assert plan.kind == "param"
    assert "keyword={q}" in plan.template


def test_probe_gives_up_when_the_site_refuses():
    calls = []

    def fetch(url):
        calls.append(url)
        return (True, "<html><body>no jobs here</body></html>") if len(calls) == 1 else (False, "")

    plan = cs.resolve_plan("https://acme.com/careers", "data engineer", links_extractor, fetch)
    assert plan.kind == "page"
    assert len(calls) <= 3  # landing page + 2 failed probes, then stop


def test_ats_board_url_needs_no_fetch():
    plan = cs.resolve_plan("https://jobs.lever.co/acme", "x", links_extractor, fetch=lambda u: pytest.fail("fetched"))
    assert plan.kind == "ats"


def test_catalog_template_skips_discovery():
    plan = cs.resolve_plan("https://acme.com/careers", "x", links_extractor,
                           fetch=lambda u: pytest.fail("fetched"),
                           catalog_template="https://acme.com/jobs?k={q}")
    assert plan.kind == "form" and plan.template == "https://acme.com/jobs?k={q}"


def test_search_runs_every_keyword_and_dedupes():
    def fetch(url):
        kw = (parse_qs(urlparse(url).query).get("k") or [""])[0].lower()
        titles = {"backend engineer": ["Backend Engineer", "Platform Engineer"],
                  "platform engineer": ["Platform Engineer"]}.get(kw, [])
        return True, "".join(f'<a class="job" href="/j/{t}">{t}</a>' for t in titles)

    plan, jobs = cs.search_career_page(
        "https://acme.com/careers", ["backend engineer", "platform engineer"],
        links_extractor, fetch, catalog_template="https://acme.com/jobs?k={q}",
    )
    assert [j["title"] for j in jobs] == ["Backend Engineer", "Platform Engineer"]


# ── ATS adapter helpers ──────────────────────────────────────────────────────

def test_workday_posted_on_parsing():
    from datetime import datetime, timezone
    from app.worker.ats_board_scrapers import _workday_posted

    now = datetime.now(timezone.utc)
    assert abs((now - datetime.fromisoformat(_workday_posted("Posted Today"))).total_seconds()) < 60
    age = (now - datetime.fromisoformat(_workday_posted("Posted 30+ Days Ago"))).total_seconds() / 86400
    assert 29.9 < age < 30.1
    assert _workday_posted("") is None


def test_catalog_company_name_is_used_for_known_boards():
    from app.worker.ats_board_scrapers import _company_name
    assert _company_name("https://jobs.lever.co/hevodata", "hevodata") == "Hevo Data"
    assert _company_name("https://jobs.lever.co/someco", "someco") == "Someco"
