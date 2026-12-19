from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .language_drafts import parse_draft
from .llm_client import LanguageServiceError
from .models import Itinerary
from .geography import Township


class DraftTests(TestCase):
    @patch("weather_data.language_drafts.timezone.localdate", return_value=date(2026, 12, 19))
    @patch("weather_data.language_drafts.request_json")
    def test_relative_time_is_derived_from_original_evidence(self, ask, today):
        ask.return_value = {"segments": [{"place_name": "臺中車站", "outdoor_exposure": "戶外", "start_time": "2026-12-21T15:00", "end_time": "", "time_evidence": {"start_time": "明天下午三點", "end_time": "明天下午五點"}}]}
        rows = parse_draft("明天下午三點到明天下午五點在臺中車站戶外散步")
        self.assertEqual(rows[0]["start_time"], "2026-12-20T15:00")
        self.assertEqual(rows[0]["end_time"], "2026-12-20T17:00")
        self.assertEqual(rows[0]["outdoor_exposure"], "outdoor")
        ask.return_value["segments"][0]["time_evidence"]["start_time"] = "後天下午三點"
        self.assertEqual(parse_draft("明天下午三點在臺中車站")[0]["start_time"], "")
        ask.return_value = {"segments": [{"place_name": "臺中車站"}], "time_evidence": {"start_time": "明天下午三點"}}
        self.assertEqual(parse_draft("明天下午三點在臺中車站")[0]["start_time"], "2026-12-20T15:00")

    @patch("weather_data.language_drafts.request_json")
    def test_untrusted_fields_not_in_input_are_blank(self, request_json):
        request_json.return_value = {"segments": [{"place_name": "台中車站", "county": "臺北市", "start_time": "2027-01-01T10:00"}]}
        rows = parse_draft("我要到台中車站")
        self.assertEqual(rows[0]["place_name"], "台中車站")
        self.assertEqual(rows[0]["county"], "")
        self.assertEqual(rows[0]["start_time"], "")
        request_json.return_value = {"segments": ["invalid"]}
        with self.assertRaises(LanguageServiceError):
            parse_draft("測試")
        with self.assertRaises(LanguageServiceError):
            parse_draft("測" * 3000)

    @patch("weather_data.language_drafts.timezone.localdate", return_value=date(2026, 12, 19))
    @patch("weather_data.language_drafts.request_json")
    def test_guest_can_suggest_district_and_understand_separate_time_reply(self, request_json, today):
        request_json.return_value = {"segments": [{"place_name": "台北火車站", "county": "臺北市", "township": "中正區"}]}
        result = parse_draft("我明天想要去台北火車站\n下午兩點", suggest_locations=True)[0]
        self.assertEqual(result["county"], "臺北市")
        self.assertEqual(result["township"], "中正區")
        self.assertEqual(result["start_time"], "2026-12-20T14:00")
        self.assertEqual(parse_draft("我明天想要去台北火車站")[0]["county"], "")

    @patch("weather_data.language_drafts.timezone.localdate", return_value=date(2026, 12, 19))
    @patch("weather_data.language_drafts.request_json")
    def test_multiple_stops_keep_explicit_times_and_leave_unspecified_time_empty(self, request_json, today):
        places = ["台北火車站", "南港展覽館", "樹林公園", "台南白蓮"]
        request_json.return_value = {"segments": [{"place_name": place} for place in places]}
        text = "我明天早上9點想要去台北火車站，接著11點預計到達南港展覽館，下午3點前往樹林公園，晚上回到台南白蓮"
        rows = parse_draft(text, suggest_locations=True)
        self.assertEqual([row["start_time"] for row in rows], ["2026-12-20T09:00", "2026-12-20T11:00", "2026-12-20T15:00", ""])
        self.assertTrue(all(not row["end_time"] for row in rows))

    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships")
    @patch("weather_data.views.parse_draft", return_value=[{"place_name": "台中車站"}])
    def test_draft_requires_login_and_does_not_save_without_confirmation(self, parse, towns, boundaries):
        self.assertEqual(self.client.post(reverse("itinerary-draft"), {"text": "台中車站"}).status_code, 302)
        self.assertFalse(parse.called)
        user = get_user_model().objects.create_user(username="draft")
        self.client.force_login(user)
        self.assertEqual(self.client.post(reverse("itinerary-draft"), {"text": "台中車站"}).status_code, 302)
        self.assertFalse(Itinerary.objects.exists())
        response = self.client.get(reverse("itinerary-create"))
        self.assertContains(response, "待確認的模型草稿")
        self.assertContains(response, "台中車站")
        self.assertContains(response, "原始描述")

    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships", return_value=(Township("臺中市", "南區", "1"),))
    @patch("weather_data.views.parse_draft", return_value=[{"place_name": "南區"}])
    def test_confirmation_uses_existing_validation(self, parse, towns, boundaries):
        user = get_user_model().objects.create_user(username="confirm")
        self.client.force_login(user)
        self.client.post(reverse("itinerary-draft"), {"text": "南區"})
        data = {"name": "行程", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20", "form-0-place_name": "南區", "form-0-county": "臺中市", "form-0-township": "南區", "form-0-start_time": "2027-01-01T10:00", "form-0-end_time": "2027-01-01T09:00", "form-0-activity_type": "散步", "form-0-outdoor_exposure": "outdoor"}
        response = self.client.post(reverse("itinerary-create"), data)
        self.assertContains(response, "結束時間必須晚於開始時間")
        self.assertFalse(Itinerary.objects.exists())
        data["form-0-end_time"] = "2027-01-01T11:00"
        self.assertEqual(self.client.post(reverse("itinerary-create"), data).status_code, 302)
        self.assertEqual(Itinerary.objects.get(user=user).segments.count(), 1)
