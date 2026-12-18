from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from .models import EnvironmentalSnapshot, Itinerary, ItinerarySegment
from .snapshots import save_official_snapshot


class SnapshotPersistenceTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="snapshot-test")
        itinerary = Itinerary.objects.create(user=user, name="行程")
        self.start = timezone.now()
        self.segment = ItinerarySegment.objects.create(itinerary=itinerary, place_name="臺中市南區", start_time=self.start,
                                                       end_time=self.start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")

    def snapshot(self, **changes):
        values = dict(segment=self.segment, source_name="環境部", source_type="aqi", data_kind="observation",
                      published_at=self.start, fetched_at=self.start, valid_from=self.start,
                      valid_until=self.start + timedelta(hours=1), spatial_reference="測站",
                      reference_type="township", reference_source="氣象署鄉鎮代表點", station_id="1", station_name="測站",
                      station_distance_km=3.5, major_pollutant="PM2.5", limitations=["代表點"],
                      values={"aqi": 40}, quality={"rain": "unavailable", "uv": "unavailable", "air": "spatially-coarse", "thermal": "unavailable"}, synthetic=False)
        return EnvironmentalSnapshot(**(values | changes))

    def test_source_information_is_preserved_on_reload(self):
        snapshot = save_official_snapshot(self.snapshot())
        snapshot.refresh_from_db()
        self.assertFalse(snapshot.synthetic)
        self.assertEqual(snapshot.station_id, "1")
        self.assertEqual(snapshot.major_pollutant, "PM2.5")
        self.assertEqual(snapshot.reference_source, "氣象署鄉鎮代表點")
        self.assertEqual(snapshot.limitations, ["代表點"])
        self.assertEqual(snapshot.published_at, self.start)

    def test_save_rejects_invalid_or_synthetic_source(self):
        with self.assertRaises(ValidationError):
            save_official_snapshot(self.snapshot(synthetic=True))
        with self.assertRaises(ValidationError):
            save_official_snapshot(self.snapshot(station_distance_km=-1))
        self.assertFalse(EnvironmentalSnapshot.objects.exists())
