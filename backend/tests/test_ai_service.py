import asyncio
import unittest
from unittest.mock import patch

import httpx

from backend import agents


class AIServiceTests(unittest.TestCase):
    def call_agent_with_transport(self, handler, **kwargs):
        original_client = httpx.AsyncClient
        transport = httpx.MockTransport(handler)

        def client_factory(*args, **client_kwargs):
            return original_client(*args, transport=transport, **client_kwargs)

        with patch.object(agents, "NVIDIA_API_KEY", "test-key"), \
             patch.object(agents.httpx, "AsyncClient", side_effect=client_factory):
            return asyncio.run(agents.ask_agent(**kwargs))

    def test_success_sends_context_and_only_valid_history_roles(self):
        captured = {}

        async def handler(request):
            captured["authorization"] = request.headers.get("authorization")
            captured["body"] = request.read()
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "Current revenue is recorded in the supplied data."}}],
            })

        result = self.call_agent_with_transport(
            handler,
            agent_name="financial_advisor",
            message="Summarize revenue",
            history=[
                {"role": "user", "content": "previous question"},
                {"role": "system", "content": "discard this role"},
            ],
            business_context={"totals": {"revenue": 12.5}},
        )
        self.assertEqual(result["reply"], "Current revenue is recorded in the supplied data.")
        self.assertEqual(captured["authorization"], "Bearer test-key")
        self.assertIn(b"Current authorized business context", captured["body"])
        self.assertNotIn(b"discard this role", captured["body"])

    def test_provider_errors_are_sanitized(self):
        async def handler(_request):
            return httpx.Response(429, json={"error": "contains provider detail"})

        result = self.call_agent_with_transport(
            handler, agent_name="central_assistant", message="Hello",
        )
        self.assertEqual(result, {"error": "The AI provider returned HTTP 429."})

    def test_missing_api_key_does_not_send_a_request(self):
        with patch.object(agents, "NVIDIA_API_KEY", None):
            result = asyncio.run(agents.ask_agent("central_assistant", "Hello"))
        self.assertEqual(result["error"], "NVIDIA API key is missing. Configure NVIDIA_API_KEY in backend/.env.")


if __name__ == "__main__":
    unittest.main()
