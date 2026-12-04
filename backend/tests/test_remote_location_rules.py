"""Remote postings must be open worldwide or limited to the user's country/region/city.

Regression: "US - Remote" and "Remote - Estonia" jobs reached a Bengaluru user.
The geocoder is stubbed out, so these tests need no network.
"""
import pytest

import app.worker.location_matcher as lm


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(lm, "_geocode", lambda q: None)
    monkeypatch.setattr(lm, "_country_code_network", lambda q: None)
    monkeypatch.setattr(lm, "_cache_get", lambda kind, q: lm._UNKNOWN)
    monkeypatch.setattr(lm, "_cache_set", lambda kind, q, val: None)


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


def test_offline_read_path_keeps_unjudgeable_places_and_never_geocodes(monkeypatch):
    """API read path: an unknown job place is kept, and no network call is made."""
    calls = []
    monkeypatch.setattr(lm, "_geocode", lambda q: calls.append(q) or None)
    assert lm.location_matches_config("Electronic City", "Bengaluru", allow_network=False)[0]
    assert calls == ["Bengaluru"]  # only the user's own city may be looked up
    assert not lm.location_matches_config("US - Remote", "Bengaluru", allow_network=False)[0]


def test_cached_geocode_is_used_without_network(monkeypatch):
    store = {("geo", "Bengaluru"): (12.97, 77.59, (12.8, 13.1, 77.4, 77.8), "city"),
             ("geo", "Whitefield"): (12.97, 77.75, (12.9, 13.0, 77.7, 77.8), "suburb"),
             ("geo", "Pune"): (18.52, 73.86, (18.4, 18.6, 73.7, 74.0), "city")}
    monkeypatch.setattr(lm, "_cache_get", lambda kind, q: store.get((kind, q), lm._UNKNOWN))
    monkeypatch.setattr(lm, "_geocode", lambda q: (_ for _ in ()).throw(AssertionError("network")))
    assert lm.location_matches_config("Whitefield", "Bengaluru", allow_network=False)[0]
    assert not lm.location_matches_config("Pune", "Bengaluru", allow_network=False)[0]
