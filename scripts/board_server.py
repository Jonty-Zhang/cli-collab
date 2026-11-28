#!/usr/bin/env python3
"""Live WeChat-style collaboration web dashboard backend for cli-collab.

Auto-discovers Antigravity task logs or custom CLI log files, renders clean
architect-to-CLI bubbles, auto-selects an available port, and supports graceful
auto-shutdown via /api/shutdown or `--stop`.
"""
from __future__ import annotations

import argparse
import http.server
import json
import os
import re
import socket
import socketserver
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

STATIC_DIR = Path(__file__).resolve().parent


def find_free_port(preferred: int = 0, max_tries: int = 100) -> int:
    start = preferred if preferred and preferred > 0 else 18080
    for p in range(start, start + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _infer_stage_title(user_prompt: str, fallback: str) -> str:
    if not user_prompt:
        return fallback
    for raw_ln in user_prompt.splitlines():
        ln = raw_ln.strip().lstrip("#*- >").strip()
        if not ln:
            continue
        # Skip boilerplate preamble lines if another meaningful line exists
        if len(ln) <= 64:
            return ln
        return ln[:60].rstrip() + "..."
    return fallback


def _clean_text_lines(text: str) -> str:
    skip_substrings = (
        "failed to refresh available models",
        "MCP startup:",
        "Reading prompt from stdin...",
    )
    cleaned = [
        ln for ln in text.splitlines()
        if not ln.startswith("WARNING:") and not any(s in ln for s in skip_substrings)
    ]
    return "\n".join(cleaned).strip()


def _parse_codex_log(path: Path, raw: str) -> dict[str, Any] | None:
    if "is not supported when using Codex" in raw or "Codex cannot find" in raw and len(raw) < 600:
        return None

    lines = raw.splitlines()
    task_id = path.stem
    mtime = path.stat().st_mtime

    session_id = ""
    model = "codex"
    sandbox = ""
    workdir = ""
    for ln in lines[:45]:
        s = ln.strip()
        if s.startswith("session id:"):
            session_id = s.split(":", 1)[1].strip()
        elif s.startswith("model:"):
            model = s.split(":", 1)[1].strip()
        elif s.startswith("sandbox:"):
            sandbox = s.split(":", 1)[1].strip()
        elif s.startswith("workdir:"):
            workdir = s.split(":", 1)[1].strip()

    blocks: list[tuple[str, str]] = []
    cur_type: str | None = None
    cur_buf: list[str] = []

    def flush() -> None:
        nonlocal cur_type, cur_buf
        if cur_type and cur_buf:
            text = "\n".join(cur_buf).strip()
            if text:
                blocks.append((cur_type, text))
        cur_type = None
        cur_buf = []

    in_header = True
    for ln in lines:
        if in_header:
            if ln.strip() == "user":
                in_header = False
                cur_type = "user"
                cur_buf = []
            continue

        stripped = ln.strip()
        if stripped in ("codex", "exec", "thinking", "tokens used"):
            flush()
            cur_type = "tokens" if stripped == "tokens used" else stripped
            cur_buf = []
        elif stripped.startswith("web search:"):
            if cur_type not in ("exec", "web"):
                flush()
                cur_type = "web"
                cur_buf = [stripped]
            else:
                cur_buf.append(stripped)
        elif stripped.startswith(("file update:", "apply_patch")):
            flush()
            cur_type = "exec"
            cur_buf = [ln]
        else:
            if cur_type == "tokens":
                if re.fullmatch(r"[\d,]+", stripped):
                    cur_type = "final_summary"
                    cur_buf = []
                else:
                    cur_buf.append(ln)
            else:
                if cur_type is None:
                    cur_type = "codex"
                cur_buf.append(ln)
    flush()

    user_prompt = ""
    codex_msgs: list[str] = []
    thinking_notes: list[str] = []
    activities: list[dict[str, str]] = []
    final_summary = ""
    tokens_used = ""

    for btype, btext in blocks:
        if btype == "user" and not user_prompt:
            user_prompt = _clean_text_lines(btext)
        elif btype == "codex":
            c = _clean_text_lines(btext)
            if c:
                codex_msgs.append(c)
        elif btype == "final_summary":
            final_summary = _clean_text_lines(btext)
        elif btype == "thinking":
            c = _clean_text_lines(btext)
            if c:
                thinking_notes.append(c if len(c) <= 1200 else c[:900] + f"\n... [已折叠长思考，共 {len(c)} 字符]")
        elif btype in ("exec", "web"):
            short = btext if len(btext) <= 1000 else btext[:700] + f"\n... [已折叠长输出，共 {len(btext)} 字符]"
            activities.append({"kind": btype, "text": short})

    m_tok = re.search(r"tokens used\s*\n([\d,]+)", raw)
    if m_tok:
        tokens_used = m_tok.group(1)

    is_done = bool(final_summary or tokens_used)
    reply_main = final_summary if final_summary else ("\n\n".join(codex_msgs) if codex_msgs else "")
    interim_notes = (
        codex_msgs[:-1]
        if (final_summary and len(codex_msgs) > 1 and codex_msgs[-1].strip() == final_summary.strip())
        else (codex_msgs if (final_summary and codex_msgs and codex_msgs[-1].strip() != final_summary.strip()) else [])
    )

    return {
        "task_id": task_id,
        "cli_type": f"Codex ({model})",
        "session_id": session_id,
        "model": model,
        "sandbox": sandbox,
        "workdir": workdir,
        "stage_title": _infer_stage_title(user_prompt, f"Codex · {task_id}"),
        "mtime": mtime,
        "is_done": is_done,
        "tokens_used": tokens_used,
        "user_prompt": user_prompt,
        "interim_notes": interim_notes,
        "thinking_notes": thinking_notes[-8:],
        "reply_main": reply_main,
        "activities": activities[-30:],
        "activity_count": len(activities),
    }


def _parse_generic_cli_log(path: Path, raw: str) -> dict[str, Any] | None:
    """Parse non-Codex CLI logs (JSON-lines or delimited PROMPT/REPLY logs)."""
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return None
    task_id = path.stem
    mtime = path.stat().st_mtime

    # Support explicit stage log format:
    # === PROMPT === ... === REPLY === ... (or JSON events)
    if "=== PROMPT ===" in raw:
        parts = raw.split("=== PROMPT ===", 1)[1]
        if "=== REPLY ===" in parts:
            prompt_s, reply_s = parts.split("=== REPLY ===", 1)
            is_done = "=== DONE ===" in reply_s
            reply_clean = reply_s.replace("=== DONE ===", "").strip()
        else:
            prompt_s, reply_clean, is_done = parts, "", False
        user_prompt = prompt_s.strip()
        return {
            "task_id": task_id,
            "cli_type": "CLI Worker",
            "session_id": "",
            "model": "cli",
            "sandbox": "",
            "workdir": "",
            "stage_title": _infer_stage_title(user_prompt, f"CLI · {task_id}"),
            "mtime": mtime,
            "is_done": is_done,
            "tokens_used": "",
            "user_prompt": user_prompt,
            "interim_notes": [],
            "thinking_notes": [],
            "reply_main": reply_clean,
            "activities": [],
            "activity_count": 0,
        }

    # Support Claude / Gemini stream-json lines if detected
    json_objs = []
    for ln in lines:
        if ln.lstrip().startswith("{") and ln.rstrip().endswith("}"):
            try:
                json_objs.append(json.loads(ln))
            except Exception:
                pass
    if json_objs and any(o.get("type") in ("assistant", "result", "message", "content") for o in json_objs):
        texts = []
        acts = []
        done = False
        prompt = ""
        for o in json_objs:
            t = o.get("type", "")
            if t == "user" and not prompt:
                prompt = str(o.get("message", "") or o.get("content", ""))
            elif t in ("assistant", "message"):
                msg = o.get("message") or o.get("content") or ""
                if isinstance(msg, dict):
                    for blk in msg.get("content", []):
                        if isinstance(blk, dict) and blk.get("type") == "text":
                            texts.append(blk.get("text", ""))
                        elif isinstance(blk, dict) and blk.get("type") == "tool_use":
                            acts.append({"kind": "exec", "text": json.dumps(blk, ensure_ascii=False)[:600]})
                elif isinstance(msg, str) and msg.strip():
                    texts.append(msg)
            elif t == "result":
                done = True
                if o.get("result"):
                    texts.append(str(o["result"]))
        reply_main = texts[-1] if texts else ""
        return {
            "task_id": task_id,
            "cli_type": "Stream-JSON CLI",
            "session_id": "",
            "model": "stream-json",
            "sandbox": "",
            "workdir": "",
            "stage_title": _infer_stage_title(prompt, f"CLI · {task_id}"),
            "mtime": mtime,
            "is_done": done,
            "tokens_used": "",
            "user_prompt": prompt,
            "interim_notes": texts[:-1],
            "thinking_notes": [],
            "reply_main": reply_main,
            "activities": acts[-25:],
            "activity_count": len(acts),
        }
    return None


def parse_log_file(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    if "OpenAI Codex v" in raw:
        return _parse_codex_log(path, raw)
    return _parse_generic_cli_log(path, raw)


def _task_sort_key(path: Path) -> tuple[int, float, str]:
    m = re.match(r"task-(\d+)$", path.stem)
    if m:
        return (0, float(int(m.group(1))), path.name)
    try:
        return (1, path.stat().st_mtime, path.name)
    except OSError:
        return (1, 0.0, path.name)


class BoardState:
    def __init__(
        self,
        workspace: str,
        title: str,
        tasks_dir: str | None,
        extra_logs: list[str],
        lead_name: str,
        worker_name: str,
    ) -> None:
        self.workspace = workspace
        self.title = title
        self.tasks_dir = Path(tasks_dir) if tasks_dir else None
        self.extra_logs = [Path(p) for p in extra_logs]
        self.lead_name = lead_name
        self.worker_name = worker_name
        self.shutting_down = False

    def collect(self) -> dict[str, Any]:
        candidate_files: list[Path] = []
        seen: set[Path] = set()

        if self.tasks_dir and self.tasks_dir.exists():
            for p in sorted(self.tasks_dir.glob("task-*.log"), key=_task_sort_key):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    candidate_files.append(p)

        for ep in self.extra_logs:
            if ep.is_dir():
                for p in sorted(ep.glob("*.log"), key=_task_sort_key):
                    rp = p.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        candidate_files.append(p)
            elif ep.exists():
                rp = ep.resolve()
                if rp not in seen:
                    seen.add(rp)
                    candidate_files.append(ep)

        tasks: list[dict[str, Any]] = []
        for p in candidate_files:
            parsed = parse_log_file(p)
            if parsed:
                parsed["workspace_match"] = _workspaces_match(self.workspace, parsed.get("workdir", ""))
                tasks.append(parsed)

        return {
            "title": self.title,
            "workspace": self.workspace,
            "lead_name": self.lead_name,
            "worker_name": self.worker_name,
            "shutdown": self.shutting_down,
            "tasks": tasks,
        }


def _norm_path(p: str) -> str:
    if not p:
        return ""
    return os.path.normcase(os.path.normpath(p.strip().rstrip("/\\")))


def _workspaces_match(main_ws: str, cli_workdir: str) -> bool | None:
    if not main_ws or not cli_workdir:
        return None
    return _norm_path(main_ws) == _norm_path(cli_workdir)


class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_handler(state: BoardState, httpd_ref: dict[str, Any]):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, obj: dict[str, Any]) -> None:
            payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/api/messages":
                self._send_json(200, state.collect())
                return
            if path == "/api/health":
                self._send_json(200, {"ok": True, "shutdown": state.shutting_down})
                return
            if path in ("/", "/index.html"):
                html_bytes = (STATIC_DIR / "board_ui.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path == "/api/shutdown":
                state.shutting_down = True
                self._send_json(200, {"ok": True, "message": "Dashboard shutting down"})
                srv = httpd_ref.get("server")
                if srv is not None:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
                return
            self.send_response(404)
            self.end_headers()

    return Handler


def stop_via_pid_or_port(pid_file: str | None, port: int | None) -> int:
    target_port = port
    if pid_file and Path(pid_file).exists():
        try:
            info = json.loads(Path(pid_file).read_text(encoding="utf-8"))
            target_port = target_port or info.get("port")
        except Exception:
            pass
    if target_port:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{target_port}/api/shutdown", method="POST", data=b"{}")
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    print(f"Stopped dashboard gracefully via HTTP on port {target_port}", flush=True)
                    if pid_file and Path(pid_file).exists():
                        Path(pid_file).unlink(missing_ok=True)
                    return 0
        except Exception:
            pass
    if pid_file and Path(pid_file).exists():
        try:
            info = json.loads(Path(pid_file).read_text(encoding="utf-8"))
            pid = int(info.get("pid", 0))
            if pid > 0:
                import signal
                os.kill(pid, signal.SIGTERM)
                print(f"Sent SIGTERM to PID {pid}", flush=True)
            Path(pid_file).unlink(missing_ok=True)
            return 0
        except Exception as e:
            print(f"Warning stopping via PID file: {e}")
    print("Dashboard already stopped or unreachable.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="WeChat-style live CLI collaboration web dashboard")
    ap.add_argument("--workspace", default=os.getcwd(), help="Main agent active workspace path")
    ap.add_argument("--tasks-dir", default=os.environ.get("BOARD_TASKS_DIR", ""), help="Tasks directory containing task-*.log")
    ap.add_argument("--logs", nargs="*", default=[], help="Additional log files or directories")
    ap.add_argument("--title", default="", help="Dashboard group title")
    ap.add_argument("--lead-name", default="主 Agent (总设计 & 审核)", help="Lead architect display name")
    ap.add_argument("--worker-name", default="CLI 协同 Agent", help="CLI worker fallback display name")
    ap.add_argument("--port", type=int, default=int(os.environ.get("CLI_BOARD_PORT", "0")), help="Preferred port (0 = auto-select free port)")
    ap.add_argument("--pid-file", default="", help="Optional JSON file storing pid and active port")
    ap.add_argument("--stop", action="store_true", help="Gracefully stop running dashboard via --pid-file or --port")
    args = ap.parse_args()

    if args.stop:
        return stop_via_pid_or_port(args.pid_file or None, args.port if args.port else None)

    ws_name = Path(args.workspace).name or args.workspace
    title = args.title or f"{ws_name} · 双 Agent 协同实况"
    chosen_port = find_free_port(args.port)
    state = BoardState(
        workspace=args.workspace,
        title=title,
        tasks_dir=args.tasks_dir or None,
        extra_logs=args.logs,
        lead_name=args.lead_name,
        worker_name=args.worker_name,
    )
    httpd_ref: dict[str, Any] = {}
    handler_cls = make_handler(state, httpd_ref)

    with ReusableTCPServer(("127.0.0.1", chosen_port), handler_cls) as httpd:
        httpd_ref["server"] = httpd
        if args.pid_file:
            pf = Path(args.pid_file)
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(json.dumps({"pid": os.getpid(), "port": chosen_port, "workspace": args.workspace}), encoding="utf-8")
        print(f"ARCHITECT_CLI_BOARD listening at http://127.0.0.1:{chosen_port}/", flush=True)
        try:
            httpd.serve_forever()
        finally:
            if args.pid_file:
                Path(args.pid_file).unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
