# cli-collab

An agent skill for structured **Lead Architect + Worker CLI** collaboration: enforce multi-round upfront architecture design before writing any code, delegate cohesive implementation batches strictly inside the main workspace, verify results independently, and monitor everything live through an auto-stopping WeChat-style web dashboard.

## Highlights

- **Design Before Code**: Runs `>= 2` read-only architecture debate rounds (`--sandbox read-only`) before any edit batch so interfaces, invariants, and failure modes converge early.
- **Same-Workspace Contract**: Pins the CLI worker (`-C <MAIN_WS>` / `cd <MAIN_WS>`) directly to the Lead Agent's active workspace—no stray `/tmp` folders or unrequested `git worktree` copies. Never `resume` a `read-only` session for writes.
- **Autonomous Execution (`self-pua`)**: Integrates `self-pua` discipline (`references/self-pua-contract.md`) to expand goals upfront, decide minor engineering details autonomously, and reject unverified "done" claims.
- **Live WeChat-Style Dashboard (`scripts/board_server.py`)**:
  - Automatically detects an available localhost port (`--port 0`), parses Codex CLI, `stream-json`, and generic `=== PROMPT === / === REPLY ===` stage logs, and flags workspace mismatches (`⚠ 目录偏移`).
  - Features keyword search, code-block copy buttons, collapsible `thinking` / terminal execution records, and one-click offline HTML export.
  - **Auto-Shutdown**: Stops cleanly via `--stop --pid-file ...` (`POST /api/shutdown`) once the task finishes—no zombie background servers left behind.

## Repository Layout

```text
cli-collab/
├── .gitignore
├── README.md
├── SKILL.md                          # Core skill definition, workflow, and red-flag rules
├── references/
│   ├── cli-invocation.md             # Multi-CLI invocation, UTF-8 piping, and board lifecycle
│   └── self-pua-contract.md          # Integrated autonomous execution contract
└── scripts/
    ├── board_server.py               # Parameterized HTTP backend + log parsers + graceful shutdown
    ├── board_ui.html                 # WeChat-style chat bubble dashboard UI
    └── test_board.py                 # Unit tests for parsers, workspace check, and auto-shutdown
```

## Installation

Clone into your global cross-runtime skills directory (`~/.agents/skills/`):

```bash
git clone https://github.com/Jonty-Zhang/cli-collab.git ~/.agents/skills/cli-collab
```

> Companion skill: `cli-collab` cross-references `self-pua`. Ensure `self-pua` is installed if you want full autonomous sub-skill loading.

## Quick Usage

### 1. Start the live dashboard before Round 1

```bash
python ~/.agents/skills/cli-collab/scripts/board_server.py \
  --workspace "/path/to/your/project" \
  --tasks-dir "/path/to/runtime/tasks" \
  --port 0 \
  --pid-file "/tmp/cli_board.pid.json"
```

Open the printed `http://127.0.0.1:<port>/` URL to watch every design round, terminal trace, and review fix live.

### 2. Run multi-round design & coarse batches (see `references/cli-invocation.md`)

- **Round 1..N (Design)**: invoke CLI in `--sandbox read-only` with `-C "<MAIN_WS>"`.
- **Implementation**: launch a fresh `--sandbox workspace-write` run in `<MAIN_WS>`.
- **Verification**: inspect diffs, execute builds/tests directly, and loop defects until passing.

### 3. Auto-stop dashboard on completion

```bash
python ~/.agents/skills/cli-collab/scripts/board_server.py \
  --stop \
  --pid-file "/tmp/cli_board.pid.json"
```

## Verification Tests

Run the bundled parser and HTTP lifecycle tests:

```bash
python -B scripts/test_board.py
```
