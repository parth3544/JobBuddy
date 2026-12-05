"""Tests for get_blocked_fields count consistency and resolve_blocked_field."""
import uuid
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api.routes.jobs import get_blocked_fields, resolve_blocked_field, ResolveBlockedFieldBody


@dataclass
class FakeUser:
    id: uuid.UUID
    email: str = "test@test.com"


@dataclass
class FakeJob:
    id: uuid.UUID
    user_id: uuid.UUID
    status: str
    blocked_fields: list | None
    error_message: str | None = None


def _mock_db_with_results(*scalar_lists):
    db = AsyncMock()
    returns = []
    for item in scalar_lists:
        res = MagicMock()
        if isinstance(item, list):
            res.scalars.return_value.all.return_value = item
        else:
            res.scalar_one_or_none.return_value = item
        returns.append(res)
    db.execute.side_effect = returns
    return db


@pytest.mark.asyncio
async def test_paused_job_count_is_zero_when_all_blocked_fields_are_non_questions_or_answered():
    uid = uuid.uuid4()
    user = FakeUser(id=uid)
    paused_jobs = [
        FakeJob(id=uuid.uuid4(), user_id=uid, status="paused", blocked_fields=["Could not load application page"]),
        FakeJob(id=uuid.uuid4(), user_id=uid, status="paused", blocked_fields=["Email"]),  # answered by profile
    ]
    prof = MagicMock(id=uuid.uuid4(), full_name="Test", phone="123", location="NY", linkedin_url=None, github_url=None)
    db = _mock_db_with_results(paused_jobs, prof, [])

    with patch("app.services.cache.user_cache_get", new=AsyncMock(return_value=None)), \
         patch("app.services.cache.user_cache_set", new=AsyncMock()):
        res = await get_blocked_fields(current_user=user, db=db)

    assert res["blocked_questions"] == []
    assert res["paused_job_count"] == 0


@pytest.mark.asyncio
async def test_paused_job_count_matches_jobs_with_unresolved_questions():
    uid = uuid.uuid4()
    user = FakeUser(id=uid)
    paused_jobs = [
        FakeJob(id=uuid.uuid4(), user_id=uid, status="paused", blocked_fields=["Could not load application page"]),
        FakeJob(id=uuid.uuid4(), user_id=uid, status="paused", blocked_fields=["Why do you want to join Acme?"]),
    ]
    prof = MagicMock(id=uuid.uuid4(), full_name="Test", phone="123", location="NY", linkedin_url=None, github_url=None)
    db = _mock_db_with_results(paused_jobs, prof, [])

    with patch("app.services.cache.user_cache_get", new=AsyncMock(return_value=None)), \
         patch("app.services.cache.user_cache_set", new=AsyncMock()):
        res = await get_blocked_fields(current_user=user, db=db)

    assert len(res["blocked_questions"]) == 1
    assert res["paused_job_count"] == 1


@pytest.mark.asyncio
async def test_resolve_blocked_field_ignores_cached_get_and_unblocks_job():
    uid = uuid.uuid4()
    user = FakeUser(id=uid)
    job = FakeJob(id=uuid.uuid4(), user_id=uid, status="paused", blocked_fields=["Why Acme?"])
    db = _mock_db_with_results([job])

    with patch("app.services.cache.invalidate_user_cache", new=AsyncMock()) as mock_inv:
        res = await resolve_blocked_field(
            ResolveBlockedFieldBody(question="Why Acme?"),
            current_user=user,
            db=db,
        )

    assert res["resolved_jobs"] == 1
    assert res["unblocked_jobs"] == 1
    assert job.status == "queued"
    assert job.blocked_fields is None
    mock_inv.assert_awaited_once_with(str(uid))
