"""
Unit tests for startup_scrapers.py (RemoteOK, Himalayas, Y Combinator).
"""
from unittest.mock import MagicMock, patch

from app.worker.startup_scrapers import search_remoteok, search_himalayas, search_ycombinator


def test_search_remoteok_filters_by_keywords_and_builds_listing():
    payload = [
        {"legal": "metadata"},
        {
            "position": "Backend Python Developer",
            "company": "AcmeStartup",
            "location": "Remote",
            "tags": ["python", "fastapi"],
            "description": "<p>Build APIs</p>",
            "url": "/remote-jobs/backend-python-1",
            "salary_min": 80000,
            "salary_max": 120000,
        },
        {
            "position": "Sales Executive",
            "company": "OtherCo",
            "location": "Remote",
            "tags": ["sales"],
            "description": "<p>Cold calling</p>",
            "url": "/remote-jobs/sales-2",
        },
    ]
    mock_resp = MagicMock()
    mock_resp.json.return_value = payload
    mock_resp.raise_for_status.return_value = None

    with patch("app.worker.startup_scrapers.httpx.get", return_value=mock_resp):
        res = search_remoteok(["Python Developer"], remote_only=True)

    assert len(res) == 1
    assert res[0].title == "Backend Python Developer"
    assert res[0].company == "AcmeStartup"
    assert res[0].url == "https://remoteok.com/remote-jobs/backend-python-1"
    assert res[0].salary == "$80,000-$120,000"


def test_search_himalayas_filters_and_parses_salary():
    payload = {
        "jobs": [
            {
                "title": "Software Developer",
                "companyName": "CloudCo",
                "locationRestrictions": ["India", "Remote"],
                "categories": ["Engineering"],
                "excerpt": "Python and React role",
                "applicationLink": "https://himalayas.app/jobs/123",
                "minSalary": 50000,
                "maxSalary": 90000,
                "currency": "USD",
            }
        ]
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = payload
    mock_resp.raise_for_status.return_value = None

    with patch("app.worker.startup_scrapers.httpx.get", return_value=mock_resp):
        res = search_himalayas(["Software Developer"], location="Gurugram")

    assert len(res) == 1
    assert res[0].company == "CloudCo"
    assert res[0].salary == "USD 50,000-90,000"


def test_search_ycombinator_parses_job_links():
    html = """
    <html><body>
      <div class="job-card">
        <strong>YC Startup</strong>
        <a href="/jobs/42">Full Stack Software Developer</a>
        <span>Remote / India</span>
      </div>
      <div class="job-card">
        <strong>Other</strong>
        <a href="/jobs/99">Accountant</a>
      </div>
    </body></html>
    """
    mock_resp = MagicMock()
    mock_resp.text = html
    mock_resp.raise_for_status.return_value = None

    with patch("app.worker.startup_scrapers.httpx.get", return_value=mock_resp):
        res = search_ycombinator(["Software Developer"], location="Gurugram")

    assert len(res) == 1
    assert res[0].url == "https://www.workatastartup.com/jobs/42"
    assert res[0].title == "Full Stack Software Developer"
