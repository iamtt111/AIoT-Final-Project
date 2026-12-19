from unittest.mock import patch
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .geography import Township
from .models import Itinerary, EnvironmentalSnapshot
from .preferences import save_current_preference
from .test_phase4_preferences import VALUES
from .forecast_service import ForecastResult


TOWNS = (Township("臺中市", "南區", "1"), Township("臺中市", "北區", "2"))


@patch("weather_data.views.load_boundaries", return_value=())
@patch("weather_data.views.load_townships", return_value=TOWNS)
class ItineraryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="owner", password="password")
        self.other = get_user_model().objects.create_user(username="other", password="password")
        self.client.force_login(self.user)

    def data(self):
        result = {"name": "跨日", "form-TOTAL_FORMS": "2", "form-INITIAL_FORMS": "0", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20"}
        for index, town in enumerate(("南區", "北區")):
            values = {"place_name": town, "county": "臺中市", "township": town, "start_time": "2026-12-19T23:00", "end_time": "2026-12-20T01:00", "activity_type": "散步", "outdoor_exposure": "outdoor"}
            result.update({f"form-{index}-{key}": value for key, value in values.items()})
        return result

    def test_create_edit_preserves_previous_segments_and_isolation(self, towns, boundaries):
        response = self.client.post(reverse("itinerary-create"), self.data())
        self.assertEqual(response.status_code, 302)
        trip = Itinerary.objects.get(user=self.user)
        self.assertEqual(trip.segments.filter(is_current=True).count(), 2)
        listing = self.client.get(reverse("itinerary-list"))
        self.assertContains(listing, "南區")
        self.assertContains(listing, "北區")
        old = list(trip.segments.all())
        self.assertEqual(old[0].end_time - old[0].start_time, timedelta(hours=2))
        self.assertIsNotNone(old[0].start_time.utcoffset())
        data = self.data()
        data["form-INITIAL_FORMS"] = "2"
        data["form-0-place_name"] = "更新"
        self.assertEqual(self.client.post(reverse("itinerary-edit", args=[trip.pk]), data).status_code, 302)
        self.assertEqual(trip.segments.count(), 4)
        self.assertEqual(trip.segments.get(pk=old[0].pk).place_name, "南區")
        self.assertEqual(trip.segments.filter(is_current=True).count(), 2)
        listing = self.client.get(reverse("itinerary-list"))
        self.assertContains(listing, "更新")
        self.assertNotContains(listing, ">南區（")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("itinerary-edit", args=[trip.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("itinerary-edit", args=[trip.pk]), data).status_code, 404)

    def test_invalid_times_and_location_preserve_input(self, towns, boundaries):
        data = self.data()
        data["form-0-place_name"] = ""
        self.assertEqual(self.client.post(reverse("itinerary-create"), data).status_code, 200)
        self.assertFalse(Itinerary.objects.exists())
        data = self.data()
        data["form-0-end_time"] = "2026-12-19T22:00"
        response = self.client.post(reverse("itinerary-create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "結束時間必須晚於開始時間")
        self.assertContains(response, "跨日")
        self.assertFalse(Itinerary.objects.exists())
        data = self.data()
        data.update({"form-0-latitude": "24.1", "form-0-longitude": "120.6", "form-0-accuracy": "20"})
        self.assertContains(self.client.post(reverse("itinerary-create"), data), "目前位置與行政區不一致")
        data["form-0-accuracy"] = ""
        self.assertContains(self.client.post(reverse("itinerary-create"), data), "定位精度不可用")
        data["form-0-accuracy"] = "20"
        with patch("weather_data.forms.validate_position", return_value="valid"):
            self.assertEqual(self.client.post(reverse("itinerary-create"), data).status_code, 302)
        saved = Itinerary.objects.get(user=self.user).segments.first()
        self.assertEqual(saved.position_accuracy_m, 20)

    def test_documented_controls_appear_in_form(self, towns, boundaries):
        response = self.client.get(reverse("itinerary-create"))
        for label in ("新增站點", "使用目前位置", "改用行政區代表點", "臺北時區"):
            self.assertContains(response, label)

    @patch("weather_data.forms.validate_position", return_value="unknown")
    def test_ambiguous_boundary_rejected(self, validate, towns, boundaries):
        data = self.data()
        data.update({"form-0-latitude": "24.1", "form-0-longitude": "120.6", "form-0-accuracy": "20"})
        self.assertContains(self.client.post(reverse("itinerary-create"), data), "定位範圍無法確認")
        self.assertFalse(Itinerary.objects.exists())

    @patch("weather_data.views.refresh_forecasts")
    def test_results_require_current_preference_and_are_isolated(self, refresh, towns, boundaries):
        refresh.return_value = ForecastResult([], {"rain": "unavailable", "uv": "unavailable", "air": "unavailable", "thermal": "unavailable"}, ("來源不可用",))
        self.client.post(reverse("itinerary-create"), self.data())
        trip = Itinerary.objects.get(user=self.user)
        url = reverse("itinerary-results", args=[trip.pk])
        self.assertRedirects(self.client.post(url), reverse("preferences"), fetch_redirect_response=False)
        save_current_preference(self.user, VALUES, None)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(refresh.call_count, 2)
        self.assertEqual(sum(s.decisions.count() for s in trip.segments.all()), 8)
        self.assertContains(self.client.get(url + "?history=1"), "偏好版本：1")
        old_segment = trip.segments.order_by("id").first()
        old_decision = old_segment.decisions.first()
        before = old_decision.evidence.copy()
        snapshot = EnvironmentalSnapshot.objects.create(segment=old_segment, source_name="測試來源", source_type="fixture", data_kind="forecast", published_at=old_segment.start_time, fetched_at=old_segment.start_time, valid_from=old_segment.start_time, valid_until=old_segment.end_time, spatial_reference="測試", values={"aqi": 55}, quality={"rain": "missing", "uv": "missing", "air": "unavailable", "thermal": "missing"})
        old_decision.snapshots.add(snapshot)
        response = self.client.get(url)
        self.assertContains(response, "來源不可用")
        self.assertContains(response, "南區")
        self.assertContains(response, "北區")
        self.assertEqual(self.client.post(reverse("preference-deactivate"), {"version": "1"}).status_code, 302)
        self.assertRedirects(self.client.post(url), reverse("preferences"), fetch_redirect_response=False)
        self.assertEqual(sum(s.decisions.count() for s in trip.segments.all()), 8)
        data = self.data()
        data["form-INITIAL_FORMS"] = "2"
        self.client.post(reverse("itinerary-edit", args=[trip.pk]), data)
        old_decision.refresh_from_db()
        self.assertEqual(old_decision.evidence, before)
        self.assertEqual(old_decision.snapshots.get().published_at, snapshot.published_at)
        history = self.client.get(url + "?history=1")
        self.assertContains(history, "來源不可用")
        self.assertContains(history, "偏好版本：1")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.logout()
        for protected in (reverse("itinerary-list"), reverse("itinerary-create"), reverse("itinerary-edit", args=[trip.pk]), url):
            self.assertEqual(self.client.get(protected).status_code, 302)
