# Multi-CLI Invocation & Same-Workspace Contract

## Hard Workspace Rule

**Worker CLI workspace MUST equal Main Agent active workspace (`MAIN_WS`).**

- Codex CLI: `-C "<MAIN_WS>"`
- Claude Code: `cd "<MAIN_WS>"` before `claude -p ...`
- Gemini CLI: run in `<MAIN_WS>`
- Generic CLI: run with cwd = `<MAIN_WS>`

Never pass a scratch directory, `/tmp`, Desktop, or unrequested `git worktree` as the CLI working directory. Inspect `workdir` in the dashboard (`⚠ 目录偏移` warning triggers automatically on mismatch).

---

## Safe Prompt Passing (Windows PowerShell & UTF-8)

Multi-line Chinese prompts, Markdown tables, and quotes often corrupt if passed inline on PowerShell. **Pipe via UTF-8 stdin or `.txt` file (`cmd /c ... < prompt.txt`)**:

```powershell
# PowerShell: write UTF-8 prompt file (no BOM), then pipe to Codex
[System.IO.File]::WriteAllText($promptFile, $promptText, [System.Text.UTF8Encoding]::new($false))
cmd /c "codex exec -m <model> -c model_reasoning_effort=`"high`" -s workspace-write -C `"<MAIN_WS>`" --skip-git-repo-check - < `"$promptFile`""
```

---

## Design Rounds vs Implementation Batches

| Phase | Codex Sandbox Mode | Rule |
| --- | --- | --- |
| Design discussion (Round 1..N) | `--sandbox read-only` | Read codebase, challenge assumptions, produce trade-offs & concrete contracts; NO code edits yet |
| Coarse implementation batch | `--sandbox workspace-write` (fresh `codex exec`) | **NEVER `codex exec resume` from a `read-only` session** — `resume` inherits `read-only` and silently fails writes |
| Follow-up fix on same write batch | `codex exec resume <session_id>` (or fresh `workspace-write`) | Pass exact test failure logs & review findings |

If using non-Codex CLIs (e.g. Claude Code / Gemini CLI / custom agent scripts):
- Tee output to `<scratch>/cli_stage_<N>.log` formatted with `=== PROMPT ===`, `=== REPLY ===`, `=== DONE ===` (or `--output-format stream-json`) and pass `--logs "<scratch>/cli_stage_*.log"` to `board_server.py`.
- For Antigravity `run_command` tasks running Codex CLI, point `board_server.py --tasks-dir` to `<appDataDir>/brain/<conversation-id>/.system_generated/tasks` so every CLI task appears automatically in real time.

---

## Dashboard Lifecycle Commands

Start once **before** Round 1 design discussion (outside sandbox on Windows so the user's browser can connect):

```powershell
python "<SKILL_DIR>\scripts\board_server.py" `
  --workspace "<MAIN_WS>" `
  --tasks-dir "<RUNTIME_TASKS_DIR>" `
  --port 0 `
  --pid-file "<RUNTIME_TMP>\board.pid.json"
```

Auto-stop **immediately** before final delivery:

```powershell
python "<SKILL_DIR>\scripts\board_server.py" --stop --pid-file "<RUNTIME_TMP>\board.pid.json"
```
(Plus `manage_task` `kill` on the daemon TaskId if launched via background daemon tool.)
