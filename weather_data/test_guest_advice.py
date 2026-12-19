from unittest.mock import patch
import json

from django.test import SimpleTestCase

from .guest_advice import answer_guest
from .llm_client import LanguageServiceError
from .llm_client import MAX_INPUT_BYTES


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

    @patch("weather_data.guest_advice.request_json")
    def test_retries_invalid_numbers_with_personalized_grounded_answer(self, request):
        request.side_effect = [
            {"answer": "氣溫 30 度", "references": ["0:0"]},
            {"answer": "你比較怕曬，出門記得準備防曬用品。", "references": ["0:0"]},
        ]
        result = answer_guest(self.results, "怕曬", "行前提醒", [])
        self.assertIn("防曬", result["answer"])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[1]["preference"], "怕曬")
        self.assertIn("不使用阿拉伯數字", request.call_args.args[0])

    @patch("weather_data.guest_advice.request_json")
    def test_four_stop_input_is_compact_and_preserves_all_evidence(self, request):
        item = {"key": "precipitation_probability", "value": 30, "data_kind": "forecast", "source": "中央氣象署",
                "location": "臺北市中正區", "published_at": "2026-12-19T11:00:00+08:00",
                "valid_from": "2026-12-20T09:00:00+08:00", "valid_until": "2026-12-20T12:00:00+08:00",
                "limitations": ["鄉鎮代表點預報可能無法代表行政區內所有地點", "僅涵蓋行程部分時段"]}
        rows = [{"stop": {"place_name": f"第{i}站", "county": "臺北市", "township": "中正區",
                          "start_time": "2026-12-20T09:00:00+08:00", "end_time": "2026-12-20T11:00:00+08:00"},
                 "values": [dict(item) for _ in range(8)]} for i in range(4)]
        request.return_value = {"answer": "請注意天氣", "references": ["0:0"]}
        answer_guest(rows, "一般", "行前提醒", [])
        prompt, payload = request.call_args.args
        self.assertEqual(len(payload["evidence"]), 32)
        self.assertLessEqual(len(prompt.encode()) + len(json.dumps(payload, ensure_ascii=False).encode()), MAX_INPUT_BYTES)
