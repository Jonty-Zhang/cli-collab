---
name: cli-collab
description: Use when partnering with external coding CLI agents (such as Codex CLI, Claude Code, or Gemini CLI) on multi-step engineering tasks requiring deep upfront design discussion, autonomous end-to-end execution in the main workspace, strict lead-agent verification, or a live localhost chat dashboard.
---

# CLI-Collab (Lead Architect + Worker CLI + Live Web Board)

**Lead Agent owns architecture, quality, and verification; the Worker CLI owns heavy implementation; both operate strictly inside the Lead Agent's active workspace.**

**REQUIRED SUB-SKILL:** Load and enforce `self-pua` (`references/self-pua-contract.md`) unless the user explicitly requests step-by-step confirmation. Violating the letter of these rules violates the spirit.

## Iron Rules

1. **Same Workspace Only:** Pin the Worker CLI working directory (`-C "<MAIN_WS>"` / `cd "<MAIN_WS>"`) to the Lead Agent's active workspace. NEVER use temp directories, Desktop, or unrequested `git worktree` copies.
2. **Design Before Code (Multi-Round):** Run >= 2 read-only design discussion rounds (`--sandbox read-only`) before any write batch. Challenge assumptions, lock interfaces, failure modes, and acceptance gates.
3. **Fresh Write Sessions:** NEVER `resume` a `read-only` CLI session for implementation (`resume` inherits `read-only` and silently fails edits). Launch a fresh `--sandbox workspace-write` invocation carrying the locked spec.
4. **Coarse Cohesive Batches:** Delegate coherent subsystems (e.g., Batch 1: workspace/configs/contracts; Batch 2: core logic/UI/tests), NOT 10 single-file micro-calls.
5. **Live Board Before Round 1 & Auto-Stop at Done:** Start the WeChat-style board **before** Round 1 (`BypassSandbox: true` on Windows so localhost is reachable), share the URL immediately, and **MUST run `--stop` + kill the daemon before final delivery**. Never leave zombie servers running.
6. **Verify Independently:** Read modified files, run builds/tests/runtime probes yourself, inspect visual outputs, and bounce defect tickets back until verified passing.

## Execution Workflow

1. **Expand Scope (`self-pua`):** Translate the user's goal into deliverables, constraints, quality bar, and verification tests autonomously (ask zero trivial questions).
2. **Launch Live Dashboard:**
   ```bash
   python "<SKILL_DIR>/scripts/board_server.py" \
     --workspace "<MAIN_WS>" \
     --tasks-dir "<RUNTIME_TASKS_DIR>" \
     --port 0 \
     --pid-file "<RUNTIME_TMP>/cli_board.pid.json"
   ```
   See `references/cli-invocation.md` for multi-CLI log formatting and UTF-8 stdin piping.
3. **Round 1..N Design Debate (`read-only`):** Dispatch architecture review, critique weak points, refine specs & numerical targets until converged.
4. **Coarse Batch Execution (`workspace-write`):** Execute major implementation batches in `<MAIN_WS>`.
5. **Lead Review & Defect Loop:** Verify diffs, unit/integration suites, and live UI/renders. Send concrete failures back to the CLI worker until green.
6. **Auto-Shutdown & Deliver:** Stop the dashboard cleanly (`python "<SKILL_DIR>/scripts/board_server.py" --stop --pid-file "<RUNTIME_TMP>/cli_board.pid.json"` + `manage_task kill`), verify zero lingering processes, then deliver.

## Red Flags — STOP and Fix Immediately

| Excuse / Temptation | Reality & Required Action |
| --- | --- |
| "1 design call is enough" | Leads to rework. Complete >= 2 challenge rounds until interfaces & acceptance criteria are locked. |
| "Use `git worktree` or `/tmp` for safety" | Violates same-workspace contract. Always pass `<MAIN_WS>`. |
| "`codex exec resume` the design session to edit" | Inherits `read-only`. Always start fresh `workspace-write`. |
| "Keep the web viewer running so user can check later" | Leaves zombie ports. `--stop` MUST run at task end (UI includes an Export HTML button for offline archives). |
| "CLI reported tests pass, ship it" | Untrusted claim. Read files and run final checks yourself after the last edit. |
