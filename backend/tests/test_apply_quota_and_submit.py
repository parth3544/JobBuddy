"""
Tests for the shared apply quota (app/services/apply_quota.py), the submit
verifier (app/services/submit_verifier.py) and the per-user rate-limit key.

The concurrency test needs the Postgres container:
    docker compose exec -T api python -m pytest tests/test_apply_quota_and_submit.py -v
It is skipped when the database is not reachable.
"""
import threading
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services.apply_quota import (
    is_new_quota_day,
    mark_claimed,
    remaining_slots,
)
from app.services.submit_verifier import classify_submit_result


# ─── remaining_slots / is_new_quota_day ───────────────────────────────────────

NOW = datetime(2026, 12, 4, 12, 0, 0)


def test_new_day_when_reset_is_none_or_yesterday():
    assert is_new_quota_day(None, NOW)
    assert is_new_quota_day(NOW - timedelta(days=1), NOW)
    assert not is_new_quota_day(NOW.replace(hour=0, minute=5), NOW)


def test_remaining_slots_handles_none_reset_and_new_day():
    # Regression: the scheduler crashed on last_apply_reset=None.
    assert remaining_slots(4, None, 5, NOW) == 5
    assert remaining_slots(5, NOW - timedelta(days=1), 5, NOW) == 5


def test_remaining_slots_same_day_and_limits():
    assert remaining_slots(3, NOW, 5, NOW) == 2
    assert remaining_slots(9, NOW, 5, NOW) == 0
    assert remaining_slots(None, NOW, 5, NOW) == 5
    assert remaining_slots(0, NOW, 0, NOW) == 0
    assert remaining_slots(0, NOW, None, NOW) == 5  # default cap


def test_mark_claimed_stamps_processed_at():
    job = SimpleNamespace(status="queued", processed_at=None, error_message="old", celery_task_id=None)
    mark_claimed(job, now=NOW, task_id="t-1")
    assert job.status == "applying"
    assert job.processed_at == NOW
    assert job.error_message is None
    assert job.celery_task_id == "t-1"


# ─── reserve_slot_stmt against real Postgres ──────────────────────────────────

def _sync_engine_or_skip():
    try:
        from sqlalchemy import create_engine, text
        from app.config import settings
    except ModuleNotFoundError:
        pytest.skip("SQLAlchemy runtime not installed")
    url = settings.database_url.replace("+asyncpg", "+psycopg2")
    try:
        eng = create_engine(url, pool_size=12, max_overflow=0)
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres not reachable")
    return eng


def test_parallel_reserves_never_exceed_max_daily():
    """25 parallel tasks on a 3/day limit: exactly 3 get a slot (the bulk-apply bug)."""
    from sqlalchemy.orm import Session
    from app.models.user import User
    from app.services.apply_quota import release_slot_stmt, reserve_slot_stmt

    eng = _sync_engine_or_skip()
    uid = uuid.uuid4()
    with Session(eng) as db:
        db.add(User(
            id=uid, email=f"quota-{uid}@test.invalid", hashed_password="x",
            daily_apply_count=7, last_apply_reset=datetime.utcnow() - timedelta(days=1),
        ))
        db.commit()

    wins: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(25)

    def worker():
        with Session(eng) as db:
            barrier.wait()
            row = db.execute(reserve_slot_stmt(uid, 3)).first()
            db.commit()
            if row is not None:
                with lock:
                    wins.append(row[0])

    try:
        threads = [threading.Thread(target=worker) for _ in range(25)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert sorted(wins) == [1, 2, 3]  # yesterday's count of 7 was reset
        with Session(eng) as db:
            assert db.get(User, uid).daily_apply_count == 3
            db.execute(release_slot_stmt(uid))
            db.commit()
            db.expire_all()
            assert db.get(User, uid).daily_apply_count == 2
            # A freed slot can be reserved again; then the quota is full.
            assert db.execute(reserve_slot_stmt(uid, 3)).first() is not None
            assert db.execute(reserve_slot_stmt(uid, 3)).first() is None
            db.commit()
    finally:
        with Session(eng) as db:
            db.query(User).filter(User.id == uid).delete()
            db.commit()
        eng.dispose()


def test_reserve_zero_limit_and_same_day_count():
    from sqlalchemy.orm import Session
    from app.models.user import User
    from app.services.apply_quota import reserve_slot_stmt

    eng = _sync_engine_or_skip()
    uid = uuid.uuid4()
    with Session(eng) as db:
        db.add(User(
            id=uid, email=f"quota-{uid}@test.invalid", hashed_password="x",
            daily_apply_count=1, last_apply_reset=datetime.utcnow(),
        ))
        db.commit()
    try:
        with Session(eng) as db:
            assert db.execute(reserve_slot_stmt(uid, 0)).first() is None
            assert db.execute(reserve_slot_stmt(uid, 2)).first()[0] == 2
            assert db.execute(reserve_slot_stmt(uid, 2)).first() is None
            db.commit()
    finally:
        with Session(eng) as db:
            db.query(User).filter(User.id == uid).delete()
            db.commit()
        eng.dispose()


# ─── classify_submit_result ───────────────────────────────────────────────────

FORM = "https://boards.greenhouse.io/acme/jobs/123"


def test_confirmation_text_is_submitted():
    status, _ = classify_submit_result(FORM, FORM, "Thank you for applying to Acme! We'll be in touch.")
    assert status == "submitted"
    status, _ = classify_submit_result(FORM, FORM, "Your application has been submitted.")
    assert status == "submitted"


def test_confirmation_url_is_submitted():
    status, _ = classify_submit_result(FORM, FORM + "/confirmation", "Acme careers")
    assert status == "submitted"


def test_validation_errors_are_rejected():
    status, detail = classify_submit_result(
        FORM, FORM, "Apply for this job", error_texts=["Email is required"], submit_still_visible=True
    )
    assert status == "rejected"
    assert "Email is required" in detail


def test_error_words_in_body_only_count_when_form_is_still_there():
    body = "Please complete all required fields."
    assert classify_submit_result(FORM, FORM, body, submit_still_visible=True)[0] == "rejected"
    assert classify_submit_result(FORM, FORM, body, submit_still_visible=False)[0] == "unverified"


def test_no_signal_is_unverified_not_submitted():
    # Regression: this case used to be recorded as "submitted".
    status, detail = classify_submit_result(FORM, FORM, "Apply for this job", submit_still_visible=True)
    assert status == "unverified"
    assert "Check the employer portal" in detail


def test_success_beats_leftover_error_markup():
    status, _ = classify_submit_result(
        FORM, FORM, "Thanks for your application!", error_texts=["This field is required"]
    )
    assert status == "submitted"


# ─── rate-limit key ───────────────────────────────────────────────────────────

def _request(headers: dict):
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/apply/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("203.0.113.9", 1234),
    }
    return Request(scope)


def test_rate_limit_key_uses_user_id_from_jwt():
    try:
        from app.limiter import user_or_ip_key
        from app.services.auth import create_access_token
    except ModuleNotFoundError:
        pytest.skip("slowapi not installed")
    token = create_access_token("user-123")
    assert user_or_ip_key(_request({"Authorization": f"Bearer {token}"})) == "user:user-123"


def test_rate_limit_key_falls_back_to_ip():
    try:
        from app.limiter import user_or_ip_key
    except ModuleNotFoundError:
        pytest.skip("slowapi not installed")
    assert user_or_ip_key(_request({})) == "ip:203.0.113.9"
    assert user_or_ip_key(_request({"Authorization": "Bearer not-a-jwt"})) == "ip:203.0.113.9"


def test_apply_route_uses_the_shared_limiter():
    try:
        import app.api.routes.apply as apply_mod
        from app.limiter import limiter
    except ModuleNotFoundError:
        pytest.skip("runtime deps not installed")
    assert apply_mod.limiter is limiter


# ─── cloud-apply label matching ───────────────────────────────────────────────

def test_form_label_key_matches_the_page_script_norm():
    """Regression: 'Full Name *' never matched the page's 'full name', so cloud
    auto-apply filled 0 required fields and paused every job."""
    try:
        from app.worker.tasks import _norm_form_label
    except ModuleNotFoundError:
        pytest.skip("worker deps not installed")
    assert _norm_form_label("Full Name *") == "full name"
    assert _norm_form_label("  Phone   Number** ") == "phone number"
    assert _norm_form_label("Email") == "email"
    assert _norm_form_label(None) == ""


# ─── manual search cooldown ───────────────────────────────────────────────────

def test_search_cooldown_minutes_left():
    try:
        from app.api.routes.jobs import SEARCH_COOLDOWN_MIN, search_cooldown_minutes_left
    except ModuleNotFoundError:
        pytest.skip("api deps not installed")
    now = datetime(2026, 12, 4, 12, 0, 0)
    assert search_cooldown_minutes_left(None, now) == 0
    assert search_cooldown_minutes_left(now - timedelta(minutes=SEARCH_COOLDOWN_MIN + 1), now) == 0
    assert search_cooldown_minutes_left(now - timedelta(minutes=2), now) == SEARCH_COOLDOWN_MIN - 2
    assert search_cooldown_minutes_left(now - timedelta(seconds=30), now) == SEARCH_COOLDOWN_MIN


def test_career_scan_releases_the_searching_flag(monkeypatch):
    try:
        import app.worker.tasks as tasks
    except ModuleNotFoundError:
        pytest.skip("worker deps not installed")
    released: list[str] = []
    monkeypatch.setattr(tasks, "decrement_search_active", lambda uid: released.append(uid))
    monkeypatch.setattr(tasks, "_scan_career_pages", lambda self, uid, category=None: {"ok": True})
    assert tasks.scan_career_pages_task.run("u-1", track_active=True) == {"ok": True}
    assert released == ["u-1"]
    released.clear()
    tasks.scan_career_pages_task.run("u-1")
    assert released == []
