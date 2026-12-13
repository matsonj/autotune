"""Offline tests: no camera, no API key, no network.

    python -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import sys
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import mock_camera  # noqa: E402
from canon_tuner import advisor, cli  # noqa: E402
from canon_tuner.ccapi import Camera, allowed_values  # noqa: E402


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads(json.dumps(mock_camera.SETTINGS))

    def test_range_ability_expands(self):
        vals = allowed_values(self.settings["colortemperature"])
        self.assertEqual(vals[0], 2500)
        self.assertEqual(vals[-1], 10000)

    def test_readonly_setting_excluded(self):
        self.assertNotIn("shootingmodedial", advisor.tunable_options(self.settings))
        self.settings["av"]["ability"] = []
        self.assertNotIn("av", advisor.tunable_options(self.settings))

    def test_schema_enums_match_ability(self):
        opts = advisor.tunable_options(self.settings)
        schema = advisor.build_schema(opts)
        iso = schema["properties"]["settings"]["properties"]["iso"]["properties"]["value"]
        self.assertEqual(iso["enum"], self.settings["iso"]["ability"])
        ct = schema["properties"]["settings"]["properties"]["colortemperature"]["properties"]["value"]
        self.assertEqual(ct["type"], "integer")

    def test_parse_drops_invalid_and_unchanged(self):
        opts = advisor.tunable_options(self.settings)
        data = {
            "assessment": "a", "notes": "",
            "settings": {
                "iso": {"change": True, "value": "99999", "reason": "bogus"},
                "tv": {"change": True, "value": "1/60", "reason": "same as now"},
                "av": {"change": False, "value": "f8.0", "reason": "not flagged"},
                "wb": {"change": True, "value": "colortemp", "reason": "ok"},
                "colortemperature": {"change": True, "value": 4300, "reason": "ok"},
            },
        }
        adv = advisor.parse_advice(data, self.settings, opts)
        self.assertEqual([c.setting for c in adv.changes], ["wb", "colortemperature"])  # apply order kept


class LoopTests(unittest.TestCase):
    def setUp(self):
        mock_camera.SETTINGS["iso"]["value"] = "400"
        self.srv = serve(mock_camera.Handler)
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()

    def run_cli(self, *extra):
        out = HERE / "_runs"
        return cli.main(["127.0.0.1", "--port", str(self.port), "--fake-ai", "--out", str(out), *extra])

    def test_dry_run_changes_nothing(self):
        self.assertEqual(self.run_cli("--dry-run"), 0)
        self.assertEqual(mock_camera.SETTINGS["iso"]["value"], "400")

    def test_apply(self):
        self.assertEqual(self.run_cli("--yes"), 0)
        self.assertEqual(Camera("127.0.0.1", self.port).get_setting("iso"), "800")


def advice_answer(iso="1600"):
    answer = {
        "assessment": "Underexposed, slight blur.", "notes": "",
        "settings": {k: {"change": False, "value": v["value"], "reason": ""}
                     for k, v in mock_camera.SETTINGS.items() if k in ("tv", "av", "exposure", "wb", "colortemperature")},
    }
    answer["settings"]["iso"] = {"change": True, "value": iso, "reason": "Brighter without slowing the shutter."}
    return answer


def fake_api(captured, response_body):
    class FakeAPI(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            captured["path"] = self.path
            captured["headers"] = dict(self.headers)
            captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps(response_body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return FakeAPI


class OpenRouterRequestTests(unittest.TestCase):
    def test_request_shape_and_parse(self):
        captured = {}
        srv = serve(fake_api(captured, {
            "id": "gen-test", "model": "openai/gpt-6.3-astra",
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(advice_answer())}}],
        }))
        old_url, old_key = advisor.config.OPENROUTER_URL, os.environ.get("OPENROUTER_API_KEY")
        advisor.config.OPENROUTER_URL = f"http://127.0.0.1:{srv.server_address[1]}/api/v1/chat/completions"
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        try:
            adv = advisor.suggest(json.loads(json.dumps(mock_camera.SETTINGS)), mock_camera.TINY_JPEG, goal="test")
        finally:
            srv.shutdown()
            advisor.config.OPENROUTER_URL = old_url
            os.environ.pop("OPENROUTER_API_KEY") if old_key is None else os.environ.__setitem__("OPENROUTER_API_KEY", old_key)

        body = captured["body"]
        self.assertEqual(captured["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(body["model"], "~openai/gpt-astra-latest")
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertTrue(body["response_format"]["json_schema"]["strict"])
        self.assertTrue(body["provider"]["require_parameters"])
        self.assertTrue(body["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(adv.model, "openai/gpt-6.3-astra")
        self.assertEqual([(c.setting, c.value) for c in adv.changes], [("iso", "1600")])

    def test_missing_key_is_clear(self):
        old = os.environ.pop("OPENROUTER_API_KEY", None)
        try:
            with unittest.mock.patch.object(advisor, "load_key", return_value=""):
                with self.assertRaisesRegex(RuntimeError, "OPENROUTER_API_KEY"):
                    advisor.suggest(json.loads(json.dumps(mock_camera.SETTINGS)), mock_camera.TINY_JPEG)
        finally:
            if old is not None:
                os.environ["OPENROUTER_API_KEY"] = old


@unittest.skipUnless(importlib.util.find_spec("anthropic"), "anthropic not installed")
class ClaudeRequestTests(unittest.TestCase):
    """Runs the real SDK against a local fake API to check the request we send."""

    def test_request_shape_and_parse(self):
        captured = {}
        answer = {
            "assessment": "Underexposed, slight blur.", "notes": "",
            "settings": {k: {"change": False, "value": v["value"], "reason": ""}
                         for k, v in mock_camera.SETTINGS.items() if k in ("tv", "av", "exposure", "wb", "colortemperature")},
        }
        answer["settings"]["iso"] = {"change": True, "value": "1600", "reason": "Brighter without slowing the shutter."}

        class FakeAPI(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                captured["path"] = self.path
                captured["headers"] = dict(self.headers)
                captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                body = json.dumps({
                    "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                    "content": [{"type": "text", "text": json.dumps(answer)}],
                    "stop_reason": "end_turn", "stop_sequence": None,
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = serve(FakeAPI)
        old = {k: os.environ.get(k) for k in ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY")}
        os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{srv.server_address[1]}"
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        try:
            adv = advisor.suggest(json.loads(json.dumps(mock_camera.SETTINGS)), mock_camera.TINY_JPEG, goal="test",
                                  provider="anthropic", effort="medium")
        finally:
            srv.shutdown()
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

        body = captured["body"]
        self.assertEqual(body["model"], "claude-opus-5-5")
        self.assertEqual(body["output_config"]["effort"], "medium")
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(body["fallbacks"], "default")
        self.assertIn("server-side-fallback-2026-07-01", captured["headers"].get("anthropic-beta", ""))
        self.assertEqual(body["messages"][0]["content"][0]["type"], "image")
        self.assertEqual([(c.setting, c.value) for c in adv.changes], [("iso", "1600")])


if __name__ == "__main__":
    unittest.main()
