from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from .alignment import SourceCache, SourceInterval, fully_covers, valid_cached


class AlignmentTests(SimpleTestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 18, 16, tzinfo=timezone.utc)
        self.record = SourceInterval("cwa", "台中市南區", "forecast", self.start, self.start + timedelta(hours=12), self.start, self.start)

    def test_cross_day_and_partial_overlap(self):
        self.assertTrue(fully_covers(self.record, source="cwa", location="台中市南區", start=self.start + timedelta(hours=7), end=self.start + timedelta(hours=11)))
        self.assertFalse(fully_covers(self.record, source="cwa", location="台中市南區", start=self.start + timedelta(hours=11), end=self.start + timedelta(hours=13)))
        self.assertFalse(fully_covers(self.record, source="cwa", location="彰化市", start=self.start, end=self.start + timedelta(hours=1)))

    def test_cache_age_and_unknown_freshness(self):
        def check(max_age):
            return valid_cached(self.record, source="cwa", location="台中市南區", start=self.start, end=self.start + timedelta(hours=1), now=self.start + timedelta(hours=2), max_age=max_age)

        self.assertTrue(check(timedelta(hours=3)))
        self.assertFalse(check(timedelta(hours=1)))
        self.assertFalse(check(None))

    def test_cache_isolates_source_location_kind_and_ignores_failed_results(self):
        cache = SourceCache()
        cache.put(self.record, {"temperature": 20})
        cache.put(self.record, None)
        def get(source="cwa", location="台中市南區", kind="forecast", age=timedelta(hours=3)):
            return cache.get(source=source, location=location, data_kind=kind, start=self.start,
                             end=self.start + timedelta(hours=1), now=self.start + timedelta(hours=2), max_age=age)

        self.assertEqual(get(), {"temperature": 20})
        self.assertIsNone(get(source="moenv"))
        self.assertIsNone(get(location="彰化市"))
        self.assertIsNone(get(kind="observation"))
        self.assertIsNone(get(age=None))
        self.assertIsNone(get(age=timedelta(hours=1)))
