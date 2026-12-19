from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .decision_inputs import InputPolicy
from .decisions import decide_segment
from .language_explanations import explain_decisions
from .llm_client import LanguageServiceError
from .models import Itinerary, ItinerarySegment, PreferenceVersion


class ExplanationTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="owner")
        self.other = get_user_model().objects.create_user(username="other")
        self.trip = Itinerary.objects.create(user=self.owner, name="私人行程")
        now = timezone.now()
        self.segment = ItinerarySegment.objects.create(itinerary=self.trip, place_name="私人地點", start_time=now, end_time=now + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        pref = PreferenceVersion.objects.create(user=self.owner, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        self.decisions = decide_segment(self.segment, pref, [], at=now, policy=InputPolicy(None))

    @patch("weather_data.language_explanations.request_json")
    def test_rejects_fabrication_omission_and_invalid_ids(self, ask):
        valid = [d.pk for d in self.decisions]
        for output in ({"decision_ids": valid, "narrative": "捏造數值 999999999"}, {"decision_ids": valid[:-1], "narrative": "摘要"}, {"decision_ids": [999], "narrative": "摘要"}, {"decision_ids": [True], "narrative": "摘要"}):
            ask.return_value = output
            with self.assertRaises(LanguageServiceError):
                explain_decisions(self.decisions, "摘要", summary=True)
        ask.return_value = {"decision_ids": valid, "narrative": "請參考各站資料限制"}
        self.assertIn("限制", explain_decisions(self.decisions, "摘要", summary=True)["narrative"])
        with self.assertRaises(LanguageServiceError):
            explain_decisions([], "紫外線")

    @patch("weather_data.language_explanations.request_json", side_effect=LanguageServiceError("服務無法使用"))
    def test_denies_cross_user_and_falls_back_on_failure(self, ask):
        url = reverse("itinerary-explanation", args=[self.trip.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, {"action": "summary"}).status_code, 404)
        self.assertFalse(ask.called)
        self.client.force_login(self.owner)
        response = self.client.post(url, {"action": "summary"})
        self.assertContains(response, "服務無法使用")
        self.assertContains(response, "私人地點")
        self.assertEqual(self.segment.decisions.count(), 4)

    @patch("weather_data.language_explanations.request_json")
    def test_history_and_multiple_stops_use_only_owned_evidence(self, ask):
        now = timezone.now()
        second = ItinerarySegment.objects.create(itinerary=self.trip, place_name="舊站", is_current=False, start_time=now, end_time=now + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        pref = self.decisions[0].preference
        old = decide_segment(second, pref, [], at=now, policy=InputPolicy(None))
        ask.return_value = {"decision_ids": [d.pk for d in self.decisions + old], "narrative": "請參考各站資料限制"}
        self.client.force_login(self.owner)
        response = self.client.post(reverse("itinerary-explanation", args=[self.trip.pk]), {"action": "summary", "history": "1"})
        self.assertContains(response, "私人地點")
        self.assertContains(response, "舊站")
        supplied = ask.call_args.args[1]["decisions"]
        self.assertEqual({item["id"] for item in supplied}, {d.pk for d in self.decisions + old})
        self.assertTrue(all(set(item) == {"id", "subject", "result", "snapshot", "limitations"} for item in supplied))

    @patch("weather_data.language_explanations.request_json")
    def test_followup_uses_bounded_context_and_keeps_original_results(self, ask):
        self.client.force_login(self.owner)
        url = reverse("itinerary-explanation", args=[self.trip.pk])
        ask.return_value = {"decision_ids": [d.pk for d in self.decisions], "narrative": "目前資料不足，請參考原始限制"}
        response = self.client.post(url, {"action": "summary"})
        self.assertContains(response, "AI 主播輔助說明")
        self.assertContains(response, "原始建議與限制")
        uv = next(d for d in self.decisions if d.evidence["result"]["aspect"] == "uv")
        ask.return_value = {"decision_ids": [uv.pk], "narrative": "這部分目前缺少可用資料"}
        response = self.client.post(url, {"action": "question", "question": "那防曬呢？"})
        self.assertContains(response, "這部分目前缺少可用資料")
        self.assertEqual(len(ask.call_args.args[1]["history"]), 1)
