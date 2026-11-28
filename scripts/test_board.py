#!/usr/bin/env python3
"""Automated verification tests for board_server.py (parsers + HTTP lifecycle + auto-shutdown)."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_server  # noqa: E402


SAMPLE_CODEX_LOG = """OpenAI Codex v0.40.0
--------
workdir: C:\\proj\\demo_app
model: test-model
provider: openai
sandbox: read-only
session id: 019abc-test
--------
user
# 第 1 轮设计讨论：API 架构与边界校验
请评审初始目录结构并提出风险点。
thinking
Inspecting directory layout carefully.
exec
ls -la
codex
建议将状态存储与 HTTP 路由拆分为独立模块，避免循环依赖。
tokens used
1,234
建议将状态存储与 HTTP 路由拆分为独立模块，避免循环依赖。
"""

SAMPLE_GENERIC_LOG = """=== PROMPT ===
第 2 轮：实现健康检查与测试用例
=== REPLY ===
已完成 /health 与 3 个单元测试。
=== DONE ===
"""


class BoardServerTests(unittest.TestCase):
    def test_parse_codex_and_workspace_match(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            p1 = td_path / "task-10.log"
            p1.write_text(SAMPLE_CODEX_LOG, encoding="utf-8")
            p2 = td_path / "custom_r2.log"
            p2.write_text(SAMPLE_GENERIC_LOG, encoding="utf-8")

            st_match = board_server.BoardState(
                workspace=r"c:\proj\demo_app",
                title="Test Board",
                tasks_dir=td,
                extra_logs=[str(p2)],
                lead_name="Lead",
                worker_name="Worker",
            )
            data = st_match.collect()
            self.assertEqual(len(data["tasks"]), 2)
            t1 = data["tasks"][0]
            self.assertEqual(t1["stage_title"], "第 1 轮设计讨论：API 架构与边界校验")
            self.assertTrue(t1["is_done"])
            self.assertEqual(t1["tokens_used"], "1,234")
            self.assertTrue(t1["workspace_match"])
            self.assertEqual(len(t1["thinking_notes"]), 1)

            st_mismatch = board_server.BoardState(
                workspace=r"c:\other\repo",
                title="Test Board",
                tasks_dir=td,
                extra_logs=[],
                lead_name="Lead",
                worker_name="Worker",
            )
            self.assertFalse(st_mismatch.collect()["tasks"][0]["workspace_match"])

    def test_live_http_and_auto_shutdown(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            (td_path / "task-1.log").write_text(SAMPLE_CODEX_LOG, encoding="utf-8")
            pid_file = td_path / "board.pid.json"
            port = board_server.find_free_port(8820)

            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).resolve().parent / "board_server.py"),
                    "--workspace", str(td_path),
                    "--tasks-dir", str(td_path),
                    "--port", str(port),
                    "--pid-file", str(pid_file),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                # Wait for listening banner & PID file
                t0 = time.monotonic()
                while time.monotonic() - t0 < 8.0 and not pid_file.exists():
                    time.sleep(0.1)
                self.assertTrue(pid_file.exists(), "PID file was not created")
                info = json.loads(pid_file.read_text(encoding="utf-8"))
                active_port = info["port"]

                with urllib.request.urlopen(f"http://127.0.0.1:{active_port}/", timeout=3) as r:
                    html = r.read().decode("utf-8")
                    self.assertEqual(r.status, 200)
                    self.assertIn("双 Agent 协同设计与开发看板", html)

                with urllib.request.urlopen(f"http://127.0.0.1:{active_port}/api/messages", timeout=3) as r:
                    msg = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(len(msg["tasks"]), 1)
                    self.assertFalse(msg["shutdown"])

                # Trigger graceful --stop auto-shutdown
                res = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve().parent / "board_server.py"),
                        "--stop",
                        "--pid-file", str(pid_file),
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertIn("Stopped dashboard gracefully", res.stdout)
                rc = proc.wait(timeout=5)
                self.assertEqual(rc, 0)
                self.assertFalse(pid_file.exists(), "PID file should be removed after shutdown")
            finally:
                if proc.poll() is None:
                    proc.kill()
                if proc.stdout:
                    proc.stdout.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
