"""
Tests for scraper resilience fixes and ATS HTML form-field extraction.
"""
from unittest.mock import MagicMock, patch

from app.services.scraper import extract_form_fields
from app.worker import (
    indeed_scraper,
    internshala_scraper,
    linkedin_scraper,
    naukri_scraper,
    post_sources_scraper,
)


def test_extract_form_fields_fieldset_radio_and_aria_widgets():
    html = """
    <form>
      <fieldset>
        <legend>Work authorization</legend>
        <label><input type="radio" name="auth" value="1" aria-required="true" /> Yes</label>
        <label><input type="radio" name="auth" value="0" /> No</label>
      </fieldset>
      <div role="radiogroup" aria-label="Relocate?" aria-required="true">
        <div role="radio" data-value="Yes">Yes</div>
        <div role="radio" data-value="No">No</div>
      </div>
      <div role="listbox" aria-label="Notice period">
        <div role="option" data-value="Choose">Choose</div>
        <div role="option" data-value="Immediate">Immediate</div>
        <div role="option" data-value="30 days">30 days</div>
      </div>
    </form>
    """
    fields = extract_form_fields(html)
    by_label = {f["label"]: f for f in fields}

    assert by_label["Work authorization"]["options"] == ["Yes", "No"]
    assert by_label["Work authorization"]["required"] is True
    assert by_label["Relocate?"]["type"] == "radio"
    assert by_label["Relocate?"]["options"] == ["Yes", "No"]
    assert by_label["Notice period"]["type"] == "dropdown"
    assert by_label["Notice period"]["options"] == ["Immediate", "30 days"]


def test_indeed_detect_domain_routes_regions():
    assert indeed_scraper._detect_domain("New York, NY") == "https://www.indeed.com"
    assert indeed_scraper._detect_domain("San Francisco") == "https://www.indeed.com"
    assert indeed_scraper._detect_domain("London, UK") == "https://uk.indeed.com"
    assert indeed_scraper._detect_domain("Toronto, Canada") == "https://ca.indeed.com"
    assert indeed_scraper._detect_domain("Sydney, Australia") == "https://au.indeed.com"
    assert indeed_scraper._detect_domain("Bengaluru") == "https://in.indeed.com"


def test_indeed_extract_mosaic_handles_semicolon_brace_inside_json():
    html = (
        '<script>window.mosaic.providerData["mosaic-provider-jobcards"]='
        '{"metaData":{"mosaicProviderJobCardsModel":{"results":['
        '{"jobkey":"abc123","title":"Python Dev","company":"Acme",'
        '"formattedLocation":"Remote","snippet":"Code like }; works"}'
        ']}}};</script>'
    )
    jobs = indeed_scraper._extract_mosaic(html, "https://www.indeed.com")
    assert len(jobs) == 1
    assert jobs[0]["url"] == "https://www.indeed.com/viewjob?jk=abc123"
    assert jobs[0]["title"] == "Python Dev"


def test_naukri_extract_cards_supports_modern_srp_wrapper():
    html = """
    <div class="srp-jobtuple-wrapper">
      <a class="title" href="/job-listings-backend-123">Backend Engineer</a>
      <a class="comp-name">TechCorp</a>
      <span class="locWdth">Pune</span>
      <span class="expwdth">2-4 Yrs</span>
      <span class="sal-wrap">₹12-18 LPA</span>
    </div>
    """
    jobs = naukri_scraper._extract_cards(html)
    assert len(jobs) == 1
    assert jobs[0]["title"] == "Backend Engineer"
    assert jobs[0]["company"] == "TechCorp"
    assert jobs[0]["location"] == "Pune"
    assert jobs[0]["experience"] == "2-4 Yrs"
    assert "12-18 LPA" in jobs[0]["salary"]


def test_linkedin_parse_cards_supports_relative_urls_and_div_cards():
    html = """
    <div class="base-card">
      <a class="base-card__full-link" href="/jobs/view/987654321?trk=public"></a>
      <h3 class="base-search-card__title">Platform Engineer</h3>
      <h4 class="base-search-card__subtitle"><a>CloudCo</a></h4>
      <span class="job-search-card__location">Remote</span>
    </div>
    """
    jobs = linkedin_scraper._parse_cards(html)
    assert len(jobs) == 1
    assert jobs[0]["url"] == "https://www.linkedin.com/jobs/view/987654321"
    assert jobs[0]["title"] == "Platform Engineer"
    assert jobs[0]["company"] == "CloudCo"


def test_internshala_slug_and_individual_jobs_cards():
    assert internshala_scraper._slug("C++ Developer") == "cpp-developer"
    assert internshala_scraper._slug("C# .NET") == "c-sharp-dotnet"

    html = """
    <div class="individual_jobs" data-href="/job/detail/sde-1">
      <a class="job-title-href" href="/job/detail/sde-1">SDE 1</a>
      <p class="company-name">StartupX\nActively hiring</p>
      <p class="locations"><span><a>Bengaluru</a></span></p>
    </div>
    """
    jobs = internshala_scraper._parse_cards(html)
    assert len(jobs) == 1
    assert jobs[0]["url"] == "https://internshala.com/job/detail/sde-1"
    assert jobs[0]["company"] == "StartupX"


def test_post_sources_strips_trailing_punctuation_and_handles_429():
    text = "Apply here (https://docs.google.com/forms/d/e/1FAIpQLTest/viewform). Or https://jobs.lever.co/acme/1234,"
    urls = post_sources_scraper._extract_job_urls_from_text(text)
    assert urls == [
        "https://docs.google.com/forms/d/e/1FAIpQLTest/viewform",
        "https://jobs.lever.co/acme/1234",
    ]

    resp_429 = MagicMock(status_code=429, text="rate limited")
    with patch("app.worker.post_sources_scraper.httpx.get", return_value=resp_429):
        assert post_sources_scraper._is_form_open("https://docs.google.com/forms/d/e/x/viewform") is True

    resp_404 = MagicMock(status_code=404, text="not found")
    with patch("app.worker.post_sources_scraper.httpx.get", return_value=resp_404):
        assert post_sources_scraper._is_form_open("https://docs.google.com/forms/d/e/x/viewform") is False


def test_job_enricher_linkedin_guest_parsing():
    from app.worker import job_enricher

    assert (
        job_enricher._linkedin_guest_url(
            "https://in.linkedin.com/jobs/view/back-end-developer-at-decipher-financials-4495022513"
        )
        == "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/4495022513"
    )

    html = """
    <div class="show-more-less-html__markup">
      Looking for a Python &amp; FastAPI backend developer with 1-3 years experience.
    </div>
    <ul>
      <li class="description__job-criteria-item">
        <h3 class="description__job-criteria-subheader">Seniority level</h3>
        <span class="description__job-criteria-text">Entry level</span>
      </li>
      <li class="description__job-criteria-item">
        <h3 class="description__job-criteria-subheader">Employment type</h3>
        <span class="description__job-criteria-text">Full-time</span>
      </li>
    </ul>
    """
    res = job_enricher.enrich_job(
        "https://in.linkedin.com/jobs/view/back-end-developer-at-decipher-financials-4495022513",
        "linkedin",
        pre_fetched_html=html,
    )
    assert "Python" in (res["description"] or "")
    assert "python" in [s.lower() for s in res["skills"]]
    assert res["experience"] == "0-2 years"
    assert res["job_type"] == "full-time"


def test_job_enricher_internshala_cleans_salary_and_infers_fresher():
    from app.worker import job_enricher

    html = """
    <nav>Work from Home Internship in Bangalore Internship in Delhi</nav>
    <div class="salary">₹ 3,00,000 - 4,00,000₹ 3,00,000 - 4,00,000 /yearWork from Home</div>
    <div id="about-the-job">Build APIs using Node.js, Python, and PostgreSQL.</div>
    """
    res = job_enricher.enrich_job(
        "https://internshala.com/job/detail/fresher-software-developer-job-in-gurgaon-at-vutto1793966171",
        "internshala",
        pre_fetched_html=html,
    )
    assert res["salary"] == "₹ 3,00,000 - 4,00,000 /year"
    assert "Work from Home Internship in Bangalore" not in (res["description"] or "")
    assert res["experience"] == "Fresher"
    assert res["job_type"] == "full-time"


def test_classify_apply_mode_and_text_to_pdf():
    from app.worker.queue_utils import classify_apply_mode
    from app.worker.tasks import _text_to_pdf_bytes

    assert classify_apply_mode("https://boards.greenhouse.io/acme/jobs/123", "career_page") == "cloud"
    assert classify_apply_mode("https://jobs.lever.co/acme/123", "google_jobs") == "cloud"
    assert classify_apply_mode("https://docs.google.com/forms/d/e/123/viewform", "post_sources") == "cloud"
    assert classify_apply_mode("https://www.linkedin.com/jobs/view/123", "linkedin") == "copilot"
    assert classify_apply_mode("https://internshala.com/job/detail/sde-1", "internshala") == "copilot"
    assert classify_apply_mode("https://acme.wd5.myworkday.com/jobs/123", "career_page") == "copilot"

    pdf_bytes = _text_to_pdf_bytes("John Doe\nSoftware Engineer\nPython, FastAPI, React")
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes


def test_full_description_experience_rejects_4_plus_years_for_junior():
    from types import SimpleNamespace
    from app.worker.job_enricher import _extract_experience
    from app.worker.job_filters import passes_enriched_filters

    jd = (
        "Founded 2 years ago, we offer a 1 year sabbatical after 5 years. "
        "About the role: Software Engineer. "
        "Requirements: 4+ years of software engineering experience with React and TypeScript."
    )
    assert _extract_experience(jd) == "4+ years"
    assert _extract_experience("Must have 4 years of software engineering experience.") == "4+ years"

    cfg = SimpleNamespace(
        experience_levels=["internship", "entry"],
        job_types=[],
        keywords=["software engineer"],
        location="Remote",
        remote_only=False,
        salary_min=None,
    )
    # Even when enriched["experience"] is missing, passes_enriched_filters reads full description
    ok, reason = passes_enriched_filters(
        {"description": jd, "experience": None},
        cfg,
        job_title="Software Engineer",
        job_location="Remote",
    )
    assert ok is False
    assert "4+ years" in reason


def test_location_matcher_handles_aliases_and_hybrid_prefixes():
    from app.worker.location_matcher import location_matches_config

    assert location_matches_config("Gurgaon", "Gurugram")[0] is True
    assert location_matches_config("Hybrid - Gurugram(Sector 34)", "Gurugram")[0] is True
    assert location_matches_config("Bengaluru, Karnataka", "Bangalore")[0] is True
    assert location_matches_config("New York, NY", "Gurugram")[0] is False
