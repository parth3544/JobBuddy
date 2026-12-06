"""Tests for jobs-query performance fixes (no Nominatim on read path, single Redis mget, no bulk description load)."""
import json
import unittest
from unittest.mock import MagicMock, patch

from app.services import cache as cache_mod
from app.worker import location_matcher


class TestLocationMatcherOfflineSafety(unittest.TestCase):
    def test_remote_segment_respects_allow_network_false_for_cfg_location(self):
        location_matcher._memo.clear()
        with (
            patch.object(location_matcher, "_cache_get", return_value=location_matcher._UNKNOWN),
            patch.object(location_matcher, "_country_code_network", side_effect=AssertionError("Must not call Nominatim when allow_network=False")),
        ):
            ok, _ = location_matcher.location_matches_config(
                "Remote - India",
                "Dehradun, Uttarakhand",
                remote_only=False,
                allow_network=False,
            )
        self.assertTrue(ok)


class TestUserCacheSingleRoundTrip(unittest.TestCase):
    def test_cache_get_uses_single_mget_and_respects_version_invalidation(self):
        cache_mod._L1.clear()
        cache_mod._L1_VER.clear()

        store: dict[str, str] = {}

        class FakeRedis:
            def __init__(self):
                self.mget_calls = 0
                self.get_calls = 0

            def get(self, k):
                self.get_calls += 1
                return store.get(k)

            def mget(self, keys):
                self.mget_calls += 1
                return [store.get(k) for k in keys]

            def set(self, k, v, ex=None):
                store[k] = v

            def incr(self, k):
                cur = int(store.get(k, "0")) + 1
                store[k] = str(cur)
                return cur

        fake_r = FakeRedis()
        with patch.object(cache_mod, "redis_client", return_value=fake_r):
            cache_mod._cache_set_sync("u1", "queue_page", {"items": [1, 2]}, ttl_sec=60, subkey="s1")
            cache_mod._L1.clear()  # force Redis read
            fake_r.get_calls = 0

            hit = cache_mod._cache_get_sync("u1", "queue_page", subkey="s1")
            self.assertEqual(hit, {"items": [1, 2]})
            # Must read via a single mget rather than two sequential gets
            self.assertEqual(fake_r.mget_calls, 1)
            self.assertEqual(fake_r.get_calls, 0)

            # Invalidate bumps version -> stale payload ignored
            cache_mod.invalidate_user_cache_sync("u1")
            miss = cache_mod._cache_get_sync("u1", "queue_page", subkey="s1")
            self.assertIsNone(miss)


if __name__ == "__main__":
    unittest.main()
