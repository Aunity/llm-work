"""Anonymous diagnostics must not use a configured credential or disclose error text."""
import contextlib
import http.client
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("workflow_check", ROOT / "workflow/check.py")
doctor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doctor)
PUBLIC = {"url": "https://mcp.context7.com/mcp", "http_headers": {"Authorization": "PRIVATE"}}


def reply(value, stream=False):
    body = json.dumps(value).encode()
    response = io.BytesIO(b"data: " + body + b"\n" if stream else body)
    response.headers = {"Content-Type": "text/event-stream" if stream else "application/json",
                        "Mcp-Session-Id": "session"}
    return response


def responses(resolved, docs="timeout=5"):
    return [reply({"id": 1, "result": {}}), reply({}),
            reply({"id": 2, "result": {"tools": [{"name": "resolve-library-id"}, {"name": "query-docs"}]}}, True),
            reply({"id": 3, "result": resolved}), reply({"id": 4, "result": {"content": [{"text": docs}]}})]


class Context7Tests(unittest.TestCase):
    def test_shared_transport_still_initializes_deepwiki_before_a_call(self):
        answers = [reply({"id": 1, "result": {}}), reply({}),
                   reply({"id": 2, "result": {"tools": [{"name": "read_wiki_structure"}]}}),
                   reply({"id": 3, "result": {"content": [{"text": "Overview"}]}}, True)]
        with patch("urllib.request.urlopen", side_effect=answers) as call:
            result = doctor.check_deepwiki({"url": "https://example.test/mcp"})
            self.assertTrue(result["content_received"])
            sent = [json.loads(args[0].data) for args, _ in call.call_args_list]
            self.assertEqual([payload["method"] for payload in sent],
                             ["initialize", "notifications/initialized", "tools/list", "tools/call"])
            self.assertNotIn("id", sent[1])
            self.assertEqual(sent[3]["params"]["arguments"]["repoName"], "psf/requests")

    def test_disabled_custom_and_offline_do_not_probe(self):
        with patch("urllib.request.urlopen") as call:
            for config, reason in ((None, "not_configured"), ({"enabled": False}, "disabled"),
                                   ({"url": "https://example.test/?token=PRIVATE"}, "custom_endpoint")):
                self.assertEqual(doctor.context7_report(config, True), {"status": "skipped", "reason": reason})
            self.assertEqual(doctor.context7_report(PUBLIC)["status"], "not_checked")
            call.assert_not_called()

    def test_json_and_sse_without_credentials(self):
        answers = responses({"content": [{"text": "/psf/requests"}]}, "Set timeout to 1. Supply your API key.")
        with patch("urllib.request.urlopen", side_effect=answers) as call:
            report = doctor.context7_report(PUBLIC, True)
            self.assertEqual(report["status"], "pass")
            self.assertEqual(report["scope"], "anonymous")
            self.assertEqual(call.call_count, 5)
            for args, kwargs in call.call_args_list:
                self.assertEqual(args[0].full_url, PUBLIC["url"])
                self.assertNotIn("PRIVATE", str(args[0].headers) + str(args[0].data))
            self.assertIn("session", call.call_args.args[0].headers.values())

    def test_quota_is_terminal_even_when_server_returns_success(self):
        for is_error in (True, False):
            result = {"content": [{"text": "Monthly quota exhausted: PRIVATE"}], "isError": is_error}
            with patch("urllib.request.urlopen", side_effect=responses(result)) as call:
                report = doctor.context7_report(PUBLIC, True)
                self.assertEqual(report["reason"], "quota_exhausted")
                self.assertNotIn("PRIVATE", str(report))
                self.assertEqual(call.call_count, 4)

    def test_protocol_and_transport_failures_are_redacted(self):
        for problem, reason in ((urllib.error.HTTPError("PRIVATE", 403, "PRIVATE", {}, None), "authentication"),
                                (urllib.error.HTTPError("PRIVATE", 429, "PRIVATE", {}, None), "rate_limited"),
                                (TimeoutError("PRIVATE"), "network"),
                                (http.client.BadStatusLine("PRIVATE"), "protocol_error"),
                                (http.client.IncompleteRead(b"PRIVATE"), "protocol_error"),
                                (reply({"error": {"message": "PRIVATE"}}), "protocol_error")):
            with patch("urllib.request.urlopen", side_effect=[problem]) as call:
                report = doctor.context7_report(PUBLIC, True)
                self.assertEqual(report["status"], "degraded")
                self.assertEqual(report["reason"], reason)
                self.assertNotIn("PRIVATE", str(report))
                self.assertEqual(call.call_count, 1)

    def test_doctor_reads_base_setting_and_keeps_other_checks_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "workflow").mkdir()
            for skill in ("workstyle-task", "prototype", "retro", "teach", "writing-for-agents"):
                folder = root / "skills" / skill
                folder.mkdir(parents=True)
                (folder / "SKILL.md").touch()
            (root / "config.toml").write_text('[mcp_servers.context7]\nurl="https://mcp.context7.com/mcp"\n')
            exe = json.dumps(sys.executable)
            profile = root / "workstyle.config.toml"
            profile.write_text(f'[mcp_servers.workstyle_deepwiki]\n[mcp_servers.workstyle_browser]\n'
                               f'command={exe}\nargs=[{exe},"--executable-path",{exe}]\n')
            stream = io.StringIO()
            with (patch.object(doctor, "ROOT", root), patch.object(doctor, "check_browser", return_value={}),
                  patch.object(doctor, "check_deepwiki", return_value={}),
                  patch("urllib.request.urlopen", side_effect=TimeoutError("PRIVATE")),
                  patch.object(sys, "argv", ["check.py", "--codex-home", tmp, "--mcp"]),
                  contextlib.redirect_stdout(stream)):
                self.assertEqual(doctor.main(), 0)
            data = json.loads(stream.getvalue())
            self.assertEqual(data["context7"]["reason"], "network")
            for name in ("workstyle_deepwiki", "workstyle_browser"):
                self.assertEqual(data[name]["status"], "pass")
            self.assertNotIn("PRIVATE", (root / "workflow/check-results.json").read_text())
            self.assertEqual(doctor.profile_context7(root, {"mcp_servers": {"context7": {"enabled": False}}},
                                                     True)["reason"], "disabled")
