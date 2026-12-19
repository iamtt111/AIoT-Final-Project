from unittest.mock import patch

from django.test import SimpleTestCase

from .guest_advice import answer_guest
from .llm_client import LanguageServiceError


class GuestAdviceTests(SimpleTestCase):
    def setUp(self):
        self.results = [{"stop": {"place_name": "美術館"}, "values": [{"key": "uv_index", "value": 3.0,
                         "source": "中央氣象署", "limitations": ["鄉鎮代表點限制"]}]}]

    @patch("weather_data.guest_advice.request_json")
    def test_grounded_answer_and_preferences(self, request):
        request.return_value = {"answer": "紫外線指數為 3，請留意防曬", "references": ["0:0"]}
        self.assertIn("3", answer_guest(self.results, "怕曬", "需要防曬嗎", [])["answer"])
        self.assertEqual(request.call_args.args[1]["preference"], "怕曬")

    @patch("weather_data.guest_advice.request_json")
    def test_rejects_unknown_citations_and_unsupported_numbers(self, request):
        request.return_value = {"answer": "氣溫 30 度", "references": ["0:0"]}
        with self.assertRaises(LanguageServiceError):
            answer_guest(self.results, "", "天氣如何", [])
        request.return_value = {"answer": "請注意", "references": ["unknown"]}
        with self.assertRaises(LanguageServiceError):
            answer_guest(self.results, "", "天氣如何", [])

    @patch("weather_data.guest_advice.request_json")
    def test_no_data_does_not_call_model(self, request):
        with self.assertRaises(LanguageServiceError):
            answer_guest([], "", "天氣如何", [])
        request.assert_not_called()
