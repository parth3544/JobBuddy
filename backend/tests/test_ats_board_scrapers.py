"""
Unit tests for ats_board_scrapers.py (Greenhouse, Lever, Ashby public JSON APIs).
"""
from unittest.mock import MagicMock, patch

from app.worker.ats_board_scrapers import try_fetch_ats_board_jobs


def test_greenhouse_public_json_api():
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "jobs": [
            {
                "title": "Software Developer",
                "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                "location": {"name": "Gurugram, India"},
                "content": "<p>Python FastAPI</p>",
            },
            {
                "title": "Office Manager",
                "absolute_url": "https://boards.greenhouse.io/acme/jobs/2",
                "location": {"name": "New York"},
                "content": "<p>Admin</p>",
            },
        ]
    }
    with patch("app.worker.ats_board_scrapers.httpx.get", return_value=mock_resp):
        res = try_fetch_ats_board_jobs("https://boards.greenhouse.io/acme", ["Software Developer"])
    assert res is not None and len(res) == 1
    assert res[0]["title"] == "Software Developer"
    assert res[0]["from_ats"] is True


def test_lever_and_ashby_public_json_apis():
    lever_resp = MagicMock()
    lever_resp.raise_for_status.return_value = None
    lever_resp.json.return_value = [
        {"text": "Backend Python Developer", "hostedUrl": "https://jobs.lever.co/foo/1", "categories": {"location": "Remote"}, "descriptionPlain": "Python"}
    ]
    with patch("app.worker.ats_board_scrapers.httpx.get", return_value=lever_resp):
        res = try_fetch_ats_board_jobs("https://jobs.lever.co/foo", ["Python Developer"])
    assert res is not None and len(res) == 1

    ashby_resp = MagicMock()
    ashby_resp.raise_for_status.return_value = None
    ashby_resp.json.return_value = {
        "jobs": [{"title": "Full Stack Developer", "jobUrl": "https://jobs.ashbyhq.com/bar/1", "location": "Remote", "descriptionPlain": "React TypeScript"}]
    }
    with patch("app.worker.ats_board_scrapers.httpx.get", return_value=ashby_resp):
        res2 = try_fetch_ats_board_jobs("https://jobs.ashbyhq.com/bar", ["Developer"])
    assert res2 is not None and len(res2) == 1


def test_unknown_career_url_returns_none():
    assert try_fetch_ats_board_jobs("https://example.com/careers", ["Developer"]) is None


def test_extract_form_fields_lever_custom_question_labels():
    from app.services.scraper import extract_form_fields

    html = """
    <form>
      <ul>
        <li class="application-question custom-question">
          <div class="application-label">What is your notice period? <span class="required">✱</span></div>
          <div class="application-field">
            <input type="text" name="cards[d1c87fc5-e5a1-41cb-81ff-8c001ee7e6b9][field1]" required />
          </div>
        </li>
        <li class="application-question custom-question">
          <div class="application-label">Expected CTC (LPA)</div>
          <div class="application-field">
            <input type="text" name="cards[d1c87fc5-e5a1-41cb-81ff-8c001ee7e6b9][field2]" required />
          </div>
        </li>
      </ul>
    </form>
    """
    fields = extract_form_fields(html)
    labels = [f["label"] for f in fields]
    assert "What is your notice period?" in labels
    assert "Expected CTC (LPA)" in labels
    assert all("cards[" not in lbl for lbl in labels)
