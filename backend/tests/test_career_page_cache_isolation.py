"""
Tests for per-user / per-filter isolation of _career_page_cache in worker/tasks.py.
"""
from dataclasses import dataclass, field
from unittest.mock import MagicMock, patch

import app.worker.tasks as worker_tasks


@dataclass
class FakeJobSearchConfig:
    user_id: str
    keywords: list[str] = field(default_factory=list)
    location: str = ""
    experience_levels: list[str] = field(default_factory=list)


def test_career_page_cache_is_isolated_per_user_and_filters():
    worker_tasks._career_page_cache.clear()
    html = "<html><body><h1>Careers</h1><a href='/jobs/1'>Engineer</a></body></html>"
    base_url = "https://example.com/careers"

    cfg_a = FakeJobSearchConfig(
        user_id="user-a-uuid",
        keywords=["python", "backend"],
        location="Remote",
    )
    cfg_b = FakeJobSearchConfig(
        user_id="user-b-uuid",
        keywords=["react", "frontend"],
        location="New York",
    )

    fake_llm_cfg = MagicMock()
    fake_llm_cfg.encrypted_api_key = b"encrypted"

    mock_session = MagicMock()
    mock_session.__enter__.return_value.execute.return_value.scalar_one_or_none.return_value = fake_llm_cfg

    calls: list[str] = []

    def fake_llm_extract(html_arg, url_arg, kw_arg, llm_cfg_arg, cfg_arg):
        calls.append(cfg_arg.user_id)
        if cfg_arg.user_id == "user-a-uuid":
            return [{"title": "Backend Python Engineer", "url": "https://example.com/jobs/1", "location": "Remote", "description": "Python"}]
        return [{"title": "Frontend React Engineer", "url": "https://example.com/jobs/2", "location": "New York", "description": "React"}]

    with patch.object(worker_tasks, "_ats_extract_jobs", return_value=None), \
         patch.object(worker_tasks, "_sync_session", return_value=mock_session), \
         patch.object(worker_tasks, "_llm_extract_jobs", side_effect=fake_llm_extract):
        jobs_a = worker_tasks._extract_jobs_from_html(html, base_url, ["python", "backend"], cfg_a)
        jobs_b = worker_tasks._extract_jobs_from_html(html, base_url, ["react", "frontend"], cfg_b)

    assert len(jobs_a) == 1
    assert jobs_a[0]["title"] == "Backend Python Engineer"
    assert len(jobs_b) == 1
    assert jobs_b[0]["title"] == "Frontend React Engineer"
    assert calls == ["user-a-uuid", "user-b-uuid"]
