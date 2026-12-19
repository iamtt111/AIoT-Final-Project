import json
from unittest.mock import patch

import groq
import httpx
from django.test import SimpleTestCase

from .llm_client import LanguageServiceError, MAX_INPUT_BYTES, MAX_RESPONSE_BYTES, request_json


class LanguageClientTests(SimpleTestCase):
    @patch.dict("os.environ", {"GROQ_API_KEY": "private-test-key", "GROQ_MODEL": "openai/gpt-oss-20b"})
    @patch("weather_data.llm_client.groq.Groq")
    def test_success_and_key_not_in_message(self, groq_client):
        client = groq_client.return_value.__enter__.return_value
        response = client.chat.completions.with_streaming_response.create.return_value.__enter__.return_value
        response.iter_bytes.return_value = [json.dumps({"choices": [{"message": {"content": '{"ok":true}'}}]}).encode()]
        self.assertEqual(request_json("Return JSON", {"text": "hello"}), {"ok": True})
        args = client.chat.completions.with_streaming_response.create.call_args.kwargs
        self.assertNotIn("private-test-key", json.dumps(args))
        self.assertEqual(args["model"], "openai/gpt-oss-20b")

    @patch.dict("os.environ", {"GROQ_API_KEY": "private-test-key"})
    @patch("weather_data.llm_client.groq.Groq")
    def test_errors_and_response_limit(self, groq_client):
        client = groq_client.return_value.__enter__.return_value
        create = client.chat.completions.with_streaming_response.create
        for status in (403, 429):
            response = httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))
            create.side_effect = groq.APIStatusError("private-test-key", response=response, body=None)
            with self.assertRaises(LanguageServiceError) as caught:
                request_json("Return JSON", {})
            self.assertNotIn("private-test-key", str(caught.exception))
        create.side_effect = None
        stream = create.return_value.__enter__.return_value
        stream.iter_bytes.return_value = [b"x" * (MAX_RESPONSE_BYTES + 1)]
        with self.assertRaisesMessage(LanguageServiceError, "回應過長"):
            request_json("Return JSON", {})
        with self.assertRaises(LanguageServiceError):
            request_json("Return JSON", {"text": "a" * MAX_INPUT_BYTES})
