"""Remote postings must be open worldwide or limited to the user's country/region/city.

Regression: "US - Remote" and "Remote - Estonia" jobs reached a Bengaluru user.
The geocoder is stubbed out, so these tests need no network.
"""
import pytest

import app.worker.location_matcher as lm


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(lm, "_geocode", lambda q: None)
    real_cc = lm._country_code.__wrapped__

    def offline_cc(q):
        # Same alias logic, but never call Nominatim.
        monkeypatch.setattr(lm.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
        return real_cc(q)

    monkeypatch.setattr(lm, "_country_code", offline_cc)


@pytest.mark.parametrize("loc", [
    "US - Remote", "Remote, US", "Remote - Estonia", "Remote - EMEA", "Remote (United Kingdom)",
])
def test_foreign_remote_is_rejected_for_bengaluru(loc):
    ok, reason = lm.location_matches_config(loc, "Bengaluru")
    assert not ok, loc
    assert "remote job limited" in reason


@pytest.mark.parametrize("loc", [
    "Remote", "Remote - India", "Remote - APAC", "Remote (Worldwide)", "Remote - Bengaluru",
    "London, UK • Remote - India", "Bangalore, IND",
])
def test_local_or_worldwide_remote_is_kept_for_bengaluru(loc):
    assert lm.location_matches_config(loc, "Bengaluru")[0], loc


def test_us_city_with_state_code_is_not_canada():
    assert lm._country_code("San Francisco, CA") == "us"
    assert lm.location_matches_config("US - Remote", "San Francisco, CA")[0]
    assert not lm.location_matches_config("Remote - India", "San Francisco, CA")[0]


def test_remote_only_still_requires_remote():
    assert not lm.location_matches_config("Bengaluru", "Bengaluru", remote_only=True)[0]
    assert lm.location_matches_config("Remote - India", "Bengaluru", remote_only=True)[0]
