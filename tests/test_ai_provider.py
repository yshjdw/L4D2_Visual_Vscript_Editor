import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import uuid

from PySide6.QtCore import QSettings
from l4visual import ai_provider as ai

PROMPT = [{"role": "system", "content": "safe"}, {"role": "user", "content": "test"}]
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "look",
            "description": "read blocks",
            "parameters": {"type": "object", "properties": {"x": {"type": "integer"}}},
        },
    }
]


def stream(*events):
    return b"".join(b"data: " + (json.dumps(e).encode() if isinstance(e, dict) else e) + b"\n\n" for e in events)


class ProtocolTests(unittest.TestCase):
    def test_refused_local_proxy_uses_current_windows_proxy(self):
        from urllib.error import URLError
        from urllib.request import Request
        with patch.object(ai, "build_opener") as factory, patch.object(ai, "_alternate_proxy",return_value="http://127.0.0.1:1088"):
            first, second = unittest.mock.Mock(), unittest.mock.Mock()
            factory.side_effect = [first,second]
            first.open.side_effect = URLError(ConnectionRefusedError())
            req = Request("https://api.deepseek.com/chat/completions",data=b"{}")
            self.assertIs(ai._open(req),second.open.return_value)
            self.assertIsNot(second.open.call_args.args[0],req)
            self.assertEqual(second.open.call_args.args[0].data,b"{}")

    def test_network_reason_is_specific_and_redacted(self):
        import socket, ssl
        from urllib.error import URLError
        for reason, marker in [(TimeoutError(), "TIMEOUT"), (socket.gaierror(), "DNS"),
                               (ssl.SSLError(), "TLS"), (ConnectionResetError(), "RESET"),
                               (ConnectionRefusedError(), "REFUSED")]:
            with patch.object(ai, "_open", side_effect=URLError(reason)), self.assertRaises(ai.ProviderError) as err:
                ai.complete(ai.default_config(), "private-key", PROMPT, [], None, lambda:False)
            self.assertIn(marker, str(err.exception))
            self.assertNotIn("private-key", str(err.exception))

    def reply(self, provider, response, **changes):
        config = {**ai.default_config(provider), **changes}
        self.chunks = []
        with patch.object(ai, "_open", return_value=io.BytesIO(response)):
            return ai.complete(config, "test-secret", PROMPT, TOOLS, self.chunks.append, lambda: False)

    def replay(self, provider, result):
        messages = [
            *PROMPT,
            ai.assistant_message(result),
            {"role": "tool", "tool_call_id": result["calls"][0]["id"], "content": "done"},
        ]
        return json.loads(ai.build_request(ai.default_config(provider), "test-secret", messages, TOOLS).data)

    def test_official_protocols_and_custom(self):
        for provider, endpoint, auth, field, value in [
            ("deepseek", "https://api.deepseek.com/chat/completions", "Authorization", "reasoning_effort", "high"),
            ("kimi", "https://api.moonshot.cn/v1/chat/completions", "Authorization", "reasoning_effort", "high"),
            ("openai", "https://api.openai.com/v1/chat/completions", "Authorization", "reasoning_effort", "high"),
            ("claude", "https://api.anthropic.com/v1/messages", "X-api-key", "output_config", {"effort": "high"}),
            (
                "gemini",
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent?alt=sse",
                "X-goog-api-key",
                "generationConfig",
                {"thinkingConfig": {"thinkingLevel": "HIGH"}},
            ),
            ("custom", "http://127.0.0.1:1234/v1/chat/completions", "Authorization", "top_k", 4),
        ]:
            with self.subTest(provider=provider):
                config = ai.default_config(provider)
                if provider == "custom":
                    config.update(
                        base_url="http://127.0.0.1:1234/v1/",
                        model="local",
                        top_k=4,
                        extra_body={"chat_template": "custom"},
                    )
                else:
                    config["effort"] = "high"
                request = ai.build_request(config, "test-secret", PROMPT, TOOLS)
                self.assertEqual(request.full_url, endpoint)
                self.assertIn("test-secret", request.get_header(auth))
                self.assertNotIn(b"test-secret", request.data)
                payload = json.loads(request.data)
                self.assertEqual(payload[field], value)
                if provider == "gemini":
                    self.assertEqual(payload["systemInstruction"]["parts"][0]["text"], "safe")
                    self.assertEqual(payload["tools"][0]["functionDeclarations"][0]["name"], "look")
                elif provider == "claude":
                    self.assertEqual(payload["system"], "safe")
                    self.assertEqual(payload["tools"][0]["input_schema"]["type"], "object")
                else:
                    self.assertEqual(payload["tools"], TOOLS)
                    self.assertEqual(payload["messages"], PROMPT)
                    if provider == "custom":
                        self.assertEqual(payload["chat_template"], "custom")

    def test_chat_stream_fragments_and_reasoning_roundtrip(self):
        for provider in ["kimi", "deepseek"]:
            result = self.reply(
                provider,
                stream(
                    {"choices": [{"delta": {"reasoning_content": "state", "content": "a"}}]},
                    {
                        "choices": [
                            {
                                "delta": {
                                    "content": "b",
                                    "tool_calls": [
                                        {"index": 0, "id": "c", "function": {"name": "look", "arguments": '{"x":'}}
                                    ],
                                }
                            }
                        ]
                    },
                    {
                        "choices": [
                            {
                                "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "1}"}}]},
                                "finish_reason": "tool_calls",
                            }
                        ]
                    },
                    {
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 8,
                            "completion_tokens": 2,
                            "total_tokens": 10,
                            "prompt_tokens_details": {"cached_tokens": 4},
                        },
                    },
                    b"[DONE]",
                ),
            )
            self.assertEqual(self.chunks, ["a", "b"])
            self.assertEqual(result["calls"], [{"id": "c", "name": "look", "arguments": {"x": 1}}])
            self.assertEqual(result["usage"]["cached_tokens"], 4)
            self.assertEqual(self.replay(provider, result)["messages"][2]["reasoning_content"], "state")

    def test_claude_thinking_and_tool_replay(self):
        result = self.reply(
            "claude",
            stream(
                {"type": "message_start", "message": {"usage": {"input_tokens": 4, "cache_read_input_tokens": 2}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "x"}},
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "signature_delta", "signature": "signed"},
                },
                {"type": "content_block_stop", "index": 0},
                {
                    "type": "content_block_start",
                    "index": 1,
                    "content_block": {"type": "tool_use", "id": "c", "name": "look", "input": {}},
                },
                {
                    "type": "content_block_delta",
                    "index": 1,
                    "delta": {"type": "input_json_delta", "partial_json": '{"x":2}'},
                },
                {"type": "content_block_stop", "index": 1},
                {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 1}},
                {"type": "message_stop"},
            ),
        )
        self.assertEqual(result["usage"]["total_tokens"], 7)
        replay = self.replay("claude", result)["messages"]
        self.assertEqual(replay[1]["content"][0]["signature"], "signed")
        self.assertEqual(replay[1]["content"][1]["input"], {"x": 2})
        self.assertEqual(replay[2]["content"][0]["tool_use_id"], "c")

    def test_gemini_signature_and_tool_result_replay(self):
        result = self.reply(
            "gemini",
            stream(
                {"candidates": [{"content": {"parts": [{"text": "go"}]}}]},
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"functionCall": {"name": "look", "args": {"x": 1}}, "thoughtSignature": "signed"}
                                ]
                            },
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 1,
                        "candidatesTokenCount": 2,
                        "thoughtsTokenCount": 3,
                        "totalTokenCount": 6,
                    },
                },
            ),
        )
        self.assertEqual(result["usage"]["output_tokens"], 5)
        replay = self.replay("gemini", result)["contents"]
        self.assertEqual(replay[1]["parts"][1]["thoughtSignature"], "signed")
        self.assertEqual(replay[2]["parts"][0]["functionResponse"]["name"], "look")

    def test_full_nonstream_responses(self):
        for provider, data in [
            ("openai", {"choices": [{"message": {"content": "OK"}}]}),
            ("claude", {"content": [{"type": "text", "text": "OK"}]}),
            ("gemini", {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}),
        ]:
            result = self.reply(provider, json.dumps(data).encode(), stream=False)
            self.assertEqual(result["text"], "OK")
            self.assertEqual(self.chunks, ["OK"])
            self.assertEqual(result["usage"], {})

    def test_interrupted_or_invalid_response_does_not_return_tools(self):
        event = {
            "choices": [
                {"delta": {"tool_calls": [{"index": 0, "id": "c", "function": {"name": "look", "arguments": "{}"}}]}}
            ]
        }
        with self.assertRaises(ai.ProviderError):
            self.reply("openai", stream(event))
        event["choices"][0]["delta"]["tool_calls"][0]["function"]["arguments"] = '{"x":'
        with self.assertRaises(ai.ProviderError):
            self.reply("openai", stream(event, b"[DONE]"))
        with self.assertRaises(InterruptedError):
            ai.complete(ai.default_config("deepseek"), "test-secret", PROMPT, TOOLS, None, lambda: True)

    def test_invalid_configs_fail_before_network(self):
        for changes in [
            {"top_k": 10},
            {"extra_body": {"messages": []}},
            {"model_kwargs": {"tools": []}},
            {"extra_body": {"reasoning_effort": "high"}, "effort": "high"},
            {"model_kwargs": {"seed": 1}, "extra_body": {"seed": 2}},
            {"effort": "max"},
            {"extra_body": {"api_key": "sensitive"}},
            {"base_url": "https://example.com"},
            {"model_kwargs": {"top_k": 8}},
            {"extra_body": {"stream": False}},
            {"extra_body": {"tool_choice": "auto"}},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ai.build_request({**ai.default_config("openai"), **changes}, "secret", PROMPT, TOOLS)

    def test_error_omits_server_and_key(self):
        failure = HTTPError("https://host", 401, "test-secret", {}, io.BytesIO(b"test-secret"))
        with patch.object(ai, "_open", side_effect=failure), self.assertRaises(ai.ProviderError) as err:
            ai.complete(ai.default_config("kimi"), "test-secret", PROMPT, TOOLS, None, lambda: False)
        self.assertIn("401", str(err.exception))
        self.assertNotIn("test-secret", str(err.exception))

    def test_invalid_sampling_and_nested_credentials_are_rejected(self):
        for provider, changes in [
            ("claude", {"effort": "high", "top_k": 10}),
            ("claude", {"effort": "low", "model_kwargs": {"temperature": 0.7}}),
            ("claude", {"model_kwargs": {"temperature": 0.7, "top_p": 0.98}}),
            ("openai", {"effort": "high", "extra_body": {"temperature": 0.8}}),
            ("deepseek", {"extra_body": {"thinking": {"type": "invalid"}}}),
            ("openai", {"extra_body": {"metadata": {"api_key": "abc"}}}),
        ]:
            with self.subTest(provider=provider, changes=changes), self.assertRaises(ValueError):
                ai.validate_config({**ai.default_config(provider), **changes})

    def test_incomplete_usage_is_not_reported_as_zero(self):
        result = self.reply(
            "openai",
            json.dumps({"choices": [{"message": {"content": "hey"}}], "usage": {"prompt_tokens": 8}}).encode(),
            stream=False,
        )
        self.assertEqual(result["usage"]["input_tokens"], 8)
        self.assertIsNone(result["usage"].get("total_tokens"))
        self.assertIsNone(result["usage"].get("cached_tokens"))

    def test_cancel_while_streaming_and_malformed_argument_keys(self):
        chunks = []
        data = stream(
            {"choices": [{"delta": {"content": "one"}}]}, {"choices": [{"delta": {"content": "two"}}]}, b"[DONE]"
        )
        with patch.object(ai, "_open", return_value=io.BytesIO(data)), self.assertRaises(InterruptedError):
            ai.complete(ai.default_config("kimi"), "test-secret", PROMPT, TOOLS, chunks.append, lambda: bool(chunks))
        self.assertEqual(chunks, ["one"])
        for invalid in ['{"x":1,"x":2}', '{"x":NaN}']:
            with self.assertRaises(ai.ProviderError):
                self.reply(
                    "openai",
                    stream(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [{"id": "c", "function": {"name": "look", "arguments": invalid}}]
                                    }
                                }
                            ]
                        },
                        b"[DONE]",
                    ),
                )

    def test_finish_reason_must_not_allow_truncated_calls(self):
        calls = [{"id": "c", "function": {"name": "look", "arguments": "{}"}}]
        for finish in ["length", "content_filter", "error", "cancelled"]:
            with self.subTest(finish=finish), self.assertRaises(ai.ProviderError):
                self.reply(
                    "openai",
                    stream({"choices": [{"delta": {"tool_calls": calls}, "finish_reason": finish}]}, b"[DONE]"),
                )
        block = {"type": "tool_use", "id": "c", "name": "look", "input": {}}
        with self.assertRaises(ai.ProviderError):
            self.reply(
                "claude",
                stream({"type": "content_block_start", "index": 0, "content_block": block}, {"type": "message_stop"}),
            )
        with self.assertRaises(ai.ProviderError):
            self.reply("claude", json.dumps({"content": [block], "stop_reason": "max_tokens"}).encode(), stream=False)
        with self.assertRaises(ai.ProviderError):
            self.reply(
                "gemini",
                stream(
                    {
                        "candidates": [
                            {"content": {"parts": [{"functionCall": {"name": "look"}}]}, "finishReason": "MAX_TOKENS"}
                        ]
                    }
                ),
            )


class ConfigTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.ini"
        self.settings = QSettings(str(self.path), QSettings.IniFormat)

    def test_custom_url_boundary_and_model_profiles(self):
        c = ai.default_config("custom")
        c.update(base_url="http://localhost:8080/v1", model="A", top_k=3, stream=False)
        c["templates"]["logic"] = "focus on branches"
        ai.save_config(self.settings, c)
        ai.save_config(self.settings, dict(c, model="B", top_k=8))
        self.assertEqual(ai.load_config(self.settings)["top_k"], 8)
        self.assertEqual(ai.load_config(self.settings, "custom", "A")["top_k"], 3)
        self.assertEqual(ai.load_config(self.settings, "custom", "A")["templates"]["logic"], "focus on branches")
        for url in [
            "https://user:key@example.com",
            "https://example.com/?token=x",
            "file:///C:/tmp",
            "http://example.com",
        ]:
            with self.assertRaises(ValueError):
                ai.save_config(self.settings, dict(c, base_url=url))

    @unittest.skipUnless(os.name == "nt", "Windows credential manager")
    def test_windows_credential_roundtrip_and_host_isolation(self):
        c = dict(ai.default_config("custom"), base_url=f"https://{uuid.uuid4().hex}.example.com/v1", model="A")
        secret = uuid.uuid4().hex
        self.addCleanup(ai.set_api_key, c, "")
        ai.set_api_key(c, secret)
        ai.save_config(self.settings, c)
        self.assertNotIn(secret, self.path.read_text())
        self.assertEqual(ai.get_api_key(ai.load_config(self.settings)), secret)
        self.assertEqual(ai.get_api_key(dict(c, base_url=c["base_url"] + "x")), "")
        ai.set_api_key(c, "")
        self.assertEqual(ai.get_api_key(c), "")
