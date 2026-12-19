from datetime import timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .geography import Township
from .models import Itinerary
from .official_sources import SourceError


class Phase4EndToEndTests(TestCase):
    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships", return_value=(Township("臺中市", "南區", "1"), Township("臺中市", "北區", "2")))
    @patch("weather_data.views.fetch_configured_dataset", return_value={})
    @patch("weather_data.views.parse_cwa_forecast", return_value=[])
    @patch("weather_data.views.parse_aqi", return_value=[])
    @patch("weather_data.views.fetch_configured_latest_forecast")
    def test_register_to_multistop_results_with_unverified_forecast(self, parse_air, parse_aqi, parse_weather, fetch, towns, boundaries):
        now = timezone.now()
        local_day = (now + timedelta(days=2)).astimezone(ZoneInfo("Asia/Taipei")).date()
        parse_air.return_value = [{"area": "中部", "forecast_date": local_day, "timeperiod": "全日", "published_at": now - timedelta(hours=1), "aqi": 55, "majorpollutant": "PM2.5"}]
        response = self.client.post(reverse("register"), {"username": "flow", "password1": "Strong-flow-pass-482!", "password2": "Strong-flow-pass-482!"})
        self.assertEqual(response.status_code, 302)
        preferences = {"rain_tolerance": "normal", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"}
        self.assertEqual(self.client.post(reverse("preferences"), preferences).status_code, 302)
        data = {"name": "測試行程", "form-TOTAL_FORMS": "2", "form-INITIAL_FORMS": "0", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20"}
        for i, town in enumerate(("南區", "北區")):
            values = {"place_name": town, "county": "臺中市", "township": town, "start_time": f"{local_day}T10:00", "end_time": f"{local_day}T11:00", "activity_type": "散步", "outdoor_exposure": "outdoor"}
            data.update({f"form-{i}-{key}": value for key, value in values.items()})
        response = self.client.post(reverse("itinerary-create"), data)
        trip = Itinerary.objects.get(name="測試行程")
        url = reverse("itinerary-results", args=[trip.pk])
        self.assertRedirects(response, url, fetch_redirect_response=False)
        self.assertEqual(self.client.post(url).status_code, 302)
        requested = {call.args[0] for call in fetch.call_args_list}
        self.assertIn("moenv_aqi", requested)
        self.assertEqual(parse_air.call_count, 2)
        response = self.client.get(url)
        self.assertContains(response, "南區")
        self.assertContains(response, "北區")
        self.assertContains(response, "空品區預報無法代表個別地點")
        for segment in trip.segments.all():
            snapshot = segment.snapshots.get()
            self.assertEqual(snapshot.published_at, now - timedelta(hours=1))
            self.assertEqual(snapshot.quality["air"], "spatially-coarse")
            self.assertEqual(segment.decisions.count(), 4)
            self.assertTrue(all(d.evidence["result"]["status"] != "available" for d in segment.decisions.all()))
        old = trip.segments.first().snapshots.get()
        old.pk = None
        old.published_at -= timedelta(days=3)
        old.values = {"aqi": 12345}
        old.save()
        self.assertNotContains(self.client.get(url), "12345")
        self.assertContains(self.client.get(url + "?history=1"), "12345")
        decision = trip.segments.first().decisions.get(rule_id="uv-protection")
        decision.evidence["result"] = {"status": "available", "aspect": "uv", "code": "uv-protection", "priority": "protection"}
        decision.save(update_fields=["evidence"])
        self.assertContains(self.client.get(url), "紫外線指數達到防曬建議範圍")
        parse_air.side_effect = SourceError("來源失敗")
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertContains(self.client.get(url), "空品來源或空品區不可用")
        self.assertEqual(trip.segments.count(), 2)
        self.assertEqual(sum(segment.decisions.count() for segment in trip.segments.all()), 16)
