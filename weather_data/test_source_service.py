from django.test import SimpleTestCase
from datetime import datetime, timedelta, timezone

from .alignment import SourceCache, SourceInterval
from .official_sources import SourceError
from .source_service import collect_sources, fetch_with_cache


class SourceIsolationTests(SimpleTestCase):
    def test_cache_fallback_requires_matching_fresh_source_and_keeps_original_times(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        interval = SourceInterval("cwa", "臺中市南區", "forecast", now, now + timedelta(hours=3), now, now)
        cache = SourceCache()
        def run(fetch, location="臺中市南區", at=now, age=timedelta(hours=1)):
            return fetch_with_cache(fetch, cache, source="cwa", location=location, data_kind="forecast", start=now,
                                    end=now + timedelta(hours=1), now=at, max_age=age)

        first = run(lambda: (interval, {"temperature": 20}))
        self.assertEqual(first, (interval, {"temperature": 20}, False))

        def unavailable():
            raise SourceError("unavailable")

        cached = run(unavailable)
        self.assertEqual(cached, (interval, {"temperature": 20}, True))
        self.assertIsNone(run(unavailable, location="臺中市北區"))
        self.assertIsNone(run(unavailable, age=None))
        self.assertIsNone(run(unavailable, at=now + timedelta(hours=2)))

    def test_air_failure_preserves_weather_and_never_exposes_source_error(self):
        def air():
            raise SourceError("dummy-secret")

        results = collect_sources({"weather": lambda: [{"temperature": 20}], "air": air})
        self.assertTrue(results["weather"].available)
        self.assertEqual(results["weather"].records, [{"temperature": 20}])
        self.assertFalse(results["air"].available)
        self.assertIsNone(results["air"].records)
        self.assertNotIn("dummy-secret", str(results))
