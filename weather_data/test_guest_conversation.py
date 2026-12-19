from unittest.mock import patch
from datetime import timedelta
from uuid import uuid4

from django.test import Client, TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from .guest_views import SESSION_KEY, SESSION_SECONDS
from .geography import Township
from .llm_client import LanguageServiceError
from .official_sources import SourceError
from .guest_weather import guest_forecasts
from .models import AdviceFeedback, SavedGuestExperience


class GuestConversationTests(TestCase):
    def test_entry_is_anonymous_and_explains_temporary_storage(self):
        response = self.client.get(reverse("guest-conversation"))
        self.assertContains(response, "今天想去哪裡")
        self.assertNotContains(response, "資料如何使用？")
        self.assertEqual(response.content.decode().count("data-example="), 3)

    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    def test_guest_can_start_manually_when_model_is_unavailable(self, towns):
        response = self.client.post(reverse("guest-conversation"), {"action": "manual"}, follow=True)
        self.assertContains(response, "檢查或修改地點與時間")
        self.assertContains(response, 'class="stop-place"')
        self.assertContains(response, 'class="stop-time-start"')
        self.assertContains(response, 'class="stop-time-end"')
        self.assertNotIn("confirmed", self.client.session[SESSION_KEY])

    @patch("weather_data.guest_views.timezone.localdate")
    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺北市", "中正區", "1"),))
    @patch("weather_data.guest_views.parse_draft")
    def test_tomorrow_and_suggested_district_are_shown_for_confirmation(self, parse, towns, localdate):
        from datetime import date
        localdate.return_value = date(2026, 12, 19)
        parse.return_value = [{"place_name": "台北火車站", "county": "台北市", "township": "中正區", "start_time": "", "end_time": ""}]
        response = self.client.post(reverse("guest-conversation"), {"text": "我明天想要去台北火車站"}, follow=True)
        self.assertContains(response, "2026-12-20")
        self.assertContains(response, "建議行政區：臺北市中正區")
        self.assertContains(response, "大約出發時間")
        self.assertNotIn("confirmed", self.client.session[SESSION_KEY])

    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    @patch("weather_data.guest_views.parse_draft")
    def test_dialogue_is_session_isolated_and_can_restart(self, parse, townships):
        parse.return_value = [{"place_name": "美術館", "county": "臺中市", "township": "西區", "start_time": "", "end_time": ""}]
        other = Client()
        response = self.client.post(reverse("guest-conversation"), {"text": "明天去臺中西區美術館"}, follow=True)
        self.assertContains(response, "美術館")
        self.assertContains(response, "開始時間（臺北時間）")
        self.assertNotContains(other.get(reverse("guest-conversation")), "美術館 ·")
        self.assertEqual(self.client.session.get_expiry_age(), SESSION_SECONDS)
        self.client.post(reverse("guest-conversation"), {"text": "下午兩點"})
        self.assertEqual(parse.call_args.args[0], "明天去臺中西區美術館\n下午兩點")
        self.client.post(reverse("guest-conversation"), {"action": "restart"})
        self.assertNotIn(SESSION_KEY, self.client.session)

    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    @patch("weather_data.guest_views.parse_draft")
    def test_confirm_requires_valid_location_and_times(self, parse, townships):
        parse.return_value = [{"place_name": "美術館", "county": "臺中市", "township": "西區", "start_time": "", "end_time": ""}]
        self.client.post(reverse("guest-conversation"), {"text": "明天去臺中西區美術館"})
        data = {"action": "confirm", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20", "form-0-county": "臺中市", "form-0-township": "西區", "form-0-place_name": "美術館", "form-0-start_time": "2026-12-20T10:00", "form-0-end_time": "2026-12-20T09:00"}
        response = self.client.post(reverse("guest-conversation"), data)
        self.assertContains(response, "結束時間必須晚於開始時間")
        self.assertNotIn("confirmed", self.client.session[SESSION_KEY])
        data["form-0-end_time"] = "2026-12-20T11:00"
        self.client.post(reverse("guest-conversation"), data)
        self.assertEqual(self.client.session[SESSION_KEY]["confirmed"][0]["township"], "西區")

    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    def test_manual_empty_end_defaults_to_one_hour(self, townships):
        url = reverse("guest-conversation")
        self.client.post(url, {"action": "manual"})
        data = {"action": "confirm", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20", "form-0-county": "臺中市", "form-0-township": "西區", "form-0-start_time": "2026-12-20T23:30", "form-0-end_time": ""}
        self.client.post(url, data)
        stop = self.client.session[SESSION_KEY]["confirmed"][0]
        self.assertTrue(stop["end_time"].startswith("2026-12-21T00:30"))

    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    @patch("weather_data.guest_views.parse_draft")
    def test_provisional_end_time_is_visible_and_not_confirmed_automatically(self, parse, townships):
        parse.return_value = [{"place_name": "美術館", "county": "臺中市", "township": "西區", "start_time": "2026-12-20T10:00", "end_time": ""}]
        response = self.client.post(reverse("guest-conversation"), {"text": "2026-12-20T10:00 去美術館"}, follow=True)
        self.assertContains(response, "結束時間會暫設為一小時後")
        self.assertContains(response, "2026-12-20T11:00")
        self.assertNotIn("confirmed", self.client.session[SESSION_KEY])

    @patch("weather_data.guest_views.guest_forecasts")
    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    @patch("weather_data.guest_views.parse_draft")
    def test_fetch_requires_confirmation_and_is_stored_only_in_session(self, parse, townships, fetch):
        url = reverse("guest-conversation")
        self.client.post(url, {"action": "fetch"})
        fetch.assert_not_called()
        parse.return_value = [{"place_name": "美術館", "county": "臺中市", "township": "西區", "start_time": "", "end_time": ""}]
        self.client.post(url, {"text": "去臺中西區美術館"})
        data = {"action": "confirm", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20", "form-0-county": "臺中市", "form-0-township": "西區", "form-0-place_name": "美術館", "form-0-start_time": "2026-12-20T10:00", "form-0-end_time": "2026-12-20T11:00"}
        self.client.post(url, data)
        fetch.return_value = [{"stop": self.client.session[SESSION_KEY]["confirmed"][0], "values": [], "warnings": []}]
        response = self.client.post(url, {"action": "fetch", "preference": "怕曬"}, follow=True)
        self.assertContains(response, "目前沒有涵蓋此行程時段的預報")
        self.assertEqual(self.client.session[SESSION_KEY]["preference"], "怕曬")
        from .models import Itinerary
        self.assertEqual(Itinerary.objects.count(), 0)

    @patch("weather_data.guest_views.parse_draft", side_effect=LanguageServiceError("語言服務暫時不可用"))
    def test_failure_preserves_input_without_storing_draft(self, parse):
        response = self.client.post(reverse("guest-conversation"), {"text": "明天出門"})
        self.assertContains(response, "明天出門")
        self.assertContains(response, "語言服務暫時不可用")
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_post_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(reverse("guest-conversation"), {"text": "明天出門"}).status_code, 403)

    @patch("weather_data.guest_weather.air_region", return_value=None)
    @patch("weather_data.guest_weather.fetch_configured_dataset", return_value={})
    @patch("weather_data.guest_weather.parse_cwa_forecast")
    def test_guest_forecast_preserves_source_time_and_stale_warning(self, parse, fetch, region):
        now = timezone.now()
        parse.return_value = [{"county": "臺中市", "township": "西區", "element": "紫外線指數",
                               "published_at": now - timedelta(hours=9), "valid_from": now,
                               "valid_until": now + timedelta(hours=5), "time": {"ElementValue": [{"UVIndex": "3"}]}}]
        stop = {"county": "臺中市", "township": "西區", "start_time": (now + timedelta(hours=1)).isoformat(),
                "end_time": (now + timedelta(hours=2)).isoformat()}
        result = guest_forecasts([stop], ())[0]
        self.assertEqual(result["values"][0]["value"], 3)
        self.assertEqual(result["values"][0]["source"], "中央氣象署")
        self.assertIn("資料超過新鮮度門檻，僅供查閱", result["values"][0]["limitations"])
        self.assertIn("此行政區的空品預報範圍尚未確認", result["warnings"])

    @patch("weather_data.guest_weather.air_region", return_value=None)
    @patch("weather_data.guest_weather.fetch_configured_dataset", return_value={})
    @patch("weather_data.guest_weather.parse_aqi")
    @patch("weather_data.guest_weather.parse_cwa_forecast")
    def test_latest_observation_is_explicitly_not_a_forecast(self, parse_weather, parse_air, fetch, region):
        now = timezone.now()
        parse_weather.return_value = [{"county": "臺中市", "township": "西區", "latitude": 24.14, "longitude": 120.66}]
        parse_air.return_value = [{"siteid": "1", "sitename": "測試站", "latitude": 24.14, "longitude": 120.66,
                                   "published_at": now - timedelta(hours=3), "aqi": 55}]
        stop = {"county": "臺中市", "township": "西區", "start_time": (now + timedelta(hours=1)).isoformat(),
                "end_time": (now + timedelta(hours=2)).isoformat()}
        result = guest_forecasts([stop], ())[0]
        self.assertEqual(result["values"], [])
        self.assertEqual(result["observation"]["data_kind"], "observation")
        self.assertIn("目前測站觀測不是行程時段預報", result["observation"]["limitations"])
        self.assertIn("觀測超過專案測試新鮮度上限，僅供查閱", result["observation"]["limitations"])

    @patch("weather_data.guest_weather.air_forecast_snapshots")
    @patch("weather_data.guest_weather.fetch_configured_latest_forecast", return_value=[])
    @patch("weather_data.guest_weather.air_region", return_value="中部")
    @patch("weather_data.guest_weather.fetch_configured_dataset", return_value={})
    @patch("weather_data.guest_weather.parse_aqi")
    @patch("weather_data.guest_weather.parse_cwa_forecast")
    def test_station_is_available_alongside_air_forecast(self, parse_weather, parse_air, fetch, region, latest, snapshots):
        from types import SimpleNamespace

        now = timezone.now()
        parse_weather.return_value = [{"county": "臺中市", "township": "西區", "latitude": 24.14, "longitude": 120.66}]
        parse_air.return_value = [{"siteid": "1", "sitename": "測試站", "latitude": 24.14, "longitude": 120.66,
                                   "published_at": now, "aqi": 55}]
        snapshots.return_value = [SimpleNamespace(values={"aqi": 60}, valid_from=now, valid_until=now + timedelta(hours=3),
            published_at=now, source_name="環境部", spatial_reference="中部", limitations=[])]
        stop = {"county": "臺中市", "township": "西區", "start_time": (now + timedelta(hours=1)).isoformat(),
                "end_time": (now + timedelta(hours=2)).isoformat()}
        result = guest_forecasts([stop], ())[0]
        self.assertEqual(result["values"][0]["data_kind"], "forecast")
        self.assertEqual(result["observation"]["location"], "測試站")

    @patch("weather_data.guest_weather.air_region", return_value=None)
    @patch("weather_data.guest_weather.fetch_configured_dataset", side_effect=SourceError("暫時不可用"))
    def test_source_failure_reports_unavailable_without_fabricating_values(self, fetch, region):
        now = timezone.now()
        stop = {"county": "臺中市", "township": "西區", "start_time": (now + timedelta(hours=1)).isoformat(),
                "end_time": (now + timedelta(hours=2)).isoformat()}
        result = guest_forecasts([stop], ())[0]
        self.assertEqual(result["values"], [])
        self.assertIsNone(result["observation"])
        self.assertIn("部分氣象預報來源暫時不可用", result["warnings"])

    @patch("weather_data.guest_weather.air_region", return_value=None)
    @patch("weather_data.guest_weather.fetch_configured_dataset", return_value={})
    @patch("weather_data.guest_weather.parse_cwa_forecast")
    def test_partial_intervals_are_presented_without_claiming_full_coverage(self, parse, fetch, region):
        now = timezone.now()
        base = {"county": "臺中市", "township": "西區", "element": "3小時降雨機率", "published_at": now,
                "time": {"ElementValue": [{"ProbabilityOfPrecipitation": "30"}]}}
        parse.return_value = [{**base, "valid_from": now, "valid_until": now + timedelta(hours=3)},
                              {**base, "valid_from": now + timedelta(hours=3), "valid_until": now + timedelta(hours=6)}]
        stop = {"county": "臺中市", "township": "西區", "start_time": (now + timedelta(hours=2)).isoformat(),
                "end_time": (now + timedelta(hours=5)).isoformat()}
        result = guest_forecasts([stop], ())[0]
        self.assertEqual(len(result["values"]), 2)
        self.assertTrue(all("僅涵蓋行程部分時段" in item["limitations"] for item in result["values"]))

    @patch("weather_data.guest_views.answer_guest", return_value={"answer": "請留意防曬", "references": ["0:0"]})
    @patch("weather_data.guest_views.guest_forecasts", return_value=[{"stop": {}, "values": [], "warnings": []}])
    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    def test_selected_preferences_reach_assistant_without_saving_profile(self, towns, fetch, answer):
        self.prepare_result()
        self.client.post(reverse("guest-conversation"), {"action": "fetch", "rain_tolerance": "umbrella", "sun_protection_priority": "sunscreen", "air_quality_sensitivity": "mask", "thermal_preference": "cold"})
        self.assertIn("偏好攜帶雨傘", answer.call_args.args[1])
        self.assertIn("偏好準備防曬乳", answer.call_args.args[1])
        from .models import PreferenceVersion
        self.assertFalse(PreferenceVersion.objects.exists())

    def prepare_result(self):
        session = self.client.session
        session[SESSION_KEY] = {"turns": ["明天出門"], "confirmed": [{"county": "臺中市"}],
                                "preference": "怕曬", "results": [{"stop": {"township": "西區"}, "values": [], "warnings": []}],
                                "save_token": str(uuid4())}
        session.save()

    def test_advice_feedback_requires_login_and_is_user_isolated(self):
        from .guest_views import recent_advice_feedback

        self.prepare_result()
        url = reverse("guest-conversation")
        self.assertEqual(self.client.post(url, {"action": "advice-feedback", "rating": "shorter"}).status_code, 403)
        user = get_user_model().objects.create_user(username="advice-owner")
        other = get_user_model().objects.create_user(username="advice-other")
        self.client.force_login(user)
        self.assertEqual(self.client.post(url, {"action": "advice-feedback", "rating": "shorter"}).status_code, 302)
        self.assertEqual(AdviceFeedback.objects.count(), 1)
        self.assertIn("更精簡", recent_advice_feedback(user)[0])
        self.assertEqual(recent_advice_feedback(other), [])

    def test_save_only_after_explicit_choice_and_registration(self):
        self.prepare_result()
        self.assertEqual(SavedGuestExperience.objects.count(), 0)
        self.assertRedirects(self.client.post(reverse("guest-conversation"), {"action": "save"}), reverse("register"), fetch_redirect_response=False)
        response = self.client.post(reverse("register"), {"username": "new-guest", "password1": "Safe-password-724!", "password2": "Safe-password-724!"})
        saved = SavedGuestExperience.objects.get()
        self.assertRedirects(response, reverse("saved-guest-detail", args=[saved.pk]), fetch_redirect_response=False)
        self.assertEqual(saved.payload["turns"], ["明天出門"])
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.client.post(reverse("guest-conversation"), {"action": "save"})
        self.assertEqual(SavedGuestExperience.objects.count(), 1)
        other = get_user_model().objects.create_user(username="other-user")
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("saved-guest-detail", args=[saved.pk])).status_code, 404)

    def test_existing_login_transfers_only_after_save_choice(self):
        get_user_model().objects.create_user(username="existing-user", password="Safe-password-724!")
        self.prepare_result()
        self.client.post(reverse("login"), {"username": "existing-user", "password": "Safe-password-724!"})
        self.assertEqual(SavedGuestExperience.objects.count(), 0)
        self.client.post(reverse("guest-conversation"), {"action": "save"})
        self.assertEqual(SavedGuestExperience.objects.get().user.username, "existing-user")

    def test_existing_login_preserves_pending_save_across_session_rotation(self):
        get_user_model().objects.create_user(username="pending-user", password="Safe-password-724!")
        self.prepare_result()
        old_key = self.client.session.session_key
        self.client.post(reverse("guest-conversation"), {"action": "save"})
        response = self.client.post(reverse("login"), {"username": "pending-user", "password": "Safe-password-724!"})
        saved = SavedGuestExperience.objects.get()
        self.assertNotEqual(old_key, self.client.session.session_key)
        self.assertRedirects(response, reverse("saved-guest-detail", args=[saved.pk]), fetch_redirect_response=False)

    @patch("weather_data.guest_views.answer_guest", side_effect=LanguageServiceError("語言服務暫時不可用"))
    def test_advice_failure_preserves_raw_data_and_question(self, answer):
        self.prepare_result()
        response = self.client.post(reverse("guest-conversation"), {"action": "ask", "question": "該注意什麼？"})
        self.assertContains(response, "語言服務暫時不可用")
        self.assertContains(response, "該注意什麼？")
        self.assertContains(response, "目前沒有涵蓋此行程時段的預報")
        self.assertContains(response, "重新規劃行程")

    @patch("weather_data.guest_views.answer_guest", return_value={"answer": "請留意防曬", "references": ["0:0"]})
    @patch("weather_data.guest_views.guest_forecasts")
    @patch("weather_data.guest_views.load_townships", return_value=(Township("臺中市", "西區", "1"),))
    @patch("weather_data.guest_views.parse_draft")
    def test_guest_to_result_advice_and_registration_end_to_end(self, parse, towns, fetch, answer):
        url = reverse("guest-conversation")
        parse.return_value = [{"place_name": "美術館", "county": "臺中市", "township": "西區", "start_time": "", "end_time": ""}]
        self.client.post(url, {"text": "明天去臺中西區美術館"})
        self.client.post(url, {"action": "confirm", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1", "form-MIN_NUM_FORMS": "1", "form-MAX_NUM_FORMS": "20", "form-0-county": "臺中市", "form-0-township": "西區", "form-0-place_name": "美術館", "form-0-start_time": "2026-12-20T10:00", "form-0-end_time": "2026-12-20T11:00"})
        stop = self.client.session[SESSION_KEY]["confirmed"][0]
        fetch.return_value = [{"stop": stop, "values": [{"key": "uv_index", "value": 3, "source": "中央氣象署", "location": "臺中市西區", "published_at": "2026-12-19T00:00:00+08:00", "valid_from": "2026-12-20T00:00:00+08:00", "valid_until": "2026-12-21T00:00:00+08:00", "limitations": []}], "warnings": []}]
        response = self.client.post(url, {"action": "fetch", "preference": "怕曬"}, follow=True)
        self.assertContains(response, "請留意防曬")
        self.assertContains(response, "紫外線指數：3")
        self.assertNotContains(response, "查看資料來源與限制")
        self.client.post(url, {"action": "ask", "question": "為什麼？"})
        self.client.post(url, {"action": "save"})
        self.client.post(reverse("register"), {"username": "full-guest", "password1": "Safe-password-724!", "password2": "Safe-password-724!"})
        saved = SavedGuestExperience.objects.get(user__username="full-guest")
        self.assertEqual(saved.payload["preference"], "怕曬")
        self.assertEqual(saved.payload["chat"][0]["question"], "為什麼？")
        self.assertContains(self.client.get(reverse("saved-guest-detail", args=[saved.pk])), "紫外線指數：3")

    def test_feedback_is_optional_owner_only_and_after_trip(self):
        user = get_user_model().objects.create_user(username="feedback-guest")
        saved = SavedGuestExperience.objects.create(user=user, token=uuid4(), payload={"confirmed": [{"end_time": (timezone.now() + timedelta(hours=1)).isoformat()}], "results": []})
        url = reverse("saved-guest-detail", args=[saved.pk])
        self.client.force_login(user)
        self.assertEqual(self.client.post(url, {"feedback": "還不錯"}).status_code, 400)
        saved.payload["confirmed"][0]["end_time"] = (timezone.now() - timedelta(hours=1)).isoformat()
        saved.save(update_fields=["payload"])
        self.assertEqual(self.client.post(url, {"feedback": "雨具提醒有幫助"}).status_code, 302)
        saved.refresh_from_db()
        self.assertEqual(saved.feedback, "雨具提醒有幫助")
        other = get_user_model().objects.create_user(username="other-feedback-user")
        self.client.force_login(other)
        self.assertEqual(self.client.post(url, {"feedback": "其他人"}).status_code, 404)
