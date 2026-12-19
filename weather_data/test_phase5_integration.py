from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .decision_inputs import InputPolicy
from .decisions import decide_segment
from .geography import Township
from .models import Itinerary
from .preferences import save_current_preference


class Phase5IntegrationTests(TestCase):
    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships", return_value=(Township("臺中市", "南區", "1"),))
    @patch("weather_data.language_drafts.request_json", return_value={"segments": [{"place_name": "南區"}]})
    @patch("weather_data.language_explanations.request_json")
    def test_registration_draft_confirmation_and_grounded_explanation(self, explain, draft, towns, boundaries):
        response = self.client.post(reverse("register"), {"username": "flow5", "password1": "Strong-flow-pass-482!", "password2": "Strong-flow-pass-482!"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.post(reverse("itinerary-draft"), {"text": "到南區"}).status_code, 302)
        self.assertFalse(Itinerary.objects.exists())
        self.assertContains(self.client.get(reverse("itinerary-create")), "到南區")
        data = {"name": "行程", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20", "form-0-place_name": "南區", "form-0-county": "臺中市", "form-0-township": "南區", "form-0-start_time": "2027-01-01T10:00", "form-0-end_time": "2027-01-01T11:00", "form-0-activity_type": "散步", "form-0-outdoor_exposure": "outdoor"}
        self.assertEqual(self.client.post(reverse("itinerary-create"), data).status_code, 302)
        trip = Itinerary.objects.get(name="行程")
        preference = save_current_preference(trip.user, {"rain_tolerance": "normal", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"}, None)
        decisions = decide_segment(trip.segments.get(), preference, [], at=timezone.now(), policy=InputPolicy(None))
        explain.return_value = {"decision_ids": [d.pk for d in decisions], "narrative": "目前資料有限，請查看各項限制"}
        url = reverse("itinerary-explanation", args=[trip.pk])
        self.assertContains(self.client.post(url, {"action": "summary"}), "南區")
        uv = next(d for d in decisions if d.evidence["result"]["aspect"] == "uv")
        explain.return_value = {"decision_ids": [uv.pk], "narrative": "目前沒有足夠資料判斷防曬需求"}
        self.assertContains(self.client.post(url, {"action": "question", "question": "紫外線為什麼不可判斷"}), "uv")
