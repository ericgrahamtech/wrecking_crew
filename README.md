# Wrecking Crew

A hand-rolled, multi-provider agentic coding crew. It's a dev-time tool that
lives on your machine and builds software on command by routing tasks across
four LLM providers — Anthropic, OpenAI, Google, and a local Ollama model — each
sitting in the role that fits its strengths.

The crew is the deliverable. The fantasy football stats site described in
`SPEC.md` is just the test job: the crew builds it into a project directory, and
the finished site contains no LLMs at all.

---

## How it works

```
crew.py  →  orchestrator plans (SPEC.md → tasks → TASKS.md)
             │
             └─ for each task:  agents.py runs one agent through a tool loop
                                  (runner.py talks to the provider,
                                   tools.py executes read/write/list/shell)
                                → orchestrator judges the handoff on the
                                  harness's own tool-action log
                                → accept, bounce once, or escalate to you
```

One agent runs at a time — there are no parallel file edits. The orchestrator
owns the plan; each worker agent gets only the tools its role needs.

### The five agents

| Agent | Role | Provider | Model |
|---|---|---|---|
| **orchestrator** | Decomposes the spec, writes briefs, judges handoffs | Anthropic | `claude-opus-4-8` |
| **backend** | Data layer, scoring engine, API endpoints | Anthropic | `claude-sonnet-5` |
| **frontend** | Static HTML/CSS/JS page | Google | `gemini-2.5-flash` |
| **qa** | Writes and runs pytest for the scoring math | OpenAI | `gpt-5-mini` |
| **reviewer** | Reviews code, writes README / deploy notes | Ollama (local) | `qwen3.6:27b` |

The local model gets the role where failure is cheap (text in, text out, minimal
tool calls). It's deliberately kept out of the critical path. The agent→model
map is a hardcoded dict in `agents.py` — there is no routing config file.

### The pieces

- **`runner.py`** — `AgentRunner`, one interface over all four providers.
  `run(system_prompt, messages, tools, model, provider)` translates a
  provider-neutral request into each SDK's format and normalizes every reply to
  one shape: `{"text", "tool_calls", "stop_reason"}`. All the provider quirks
  live here (e.g. `gpt-5`'s `max_completion_tokens`, Gemini's function-call
  format, Ollama reusing the OpenAI protocol) so nothing else has to know about
  them.
- **`tools.py`** — the four tools (`read_file`, `write_file`, `list_dir`,
  `run_shell`) as thin stdlib wrappers, each returning a readable string. Every
  path-taking tool is confined to `--project` by a path guard (symlinks and `..`
  resolved before the check). `run_shell` is the single subprocess call site and
  always runs with a **scrubbed environment** so an agent can never read the API
  keys. Also holds the JSON-Schema advertisements sent to the models.
- **`agents.py`** — the `Agent` dataclass, the five instances, and `run_agent()`:
  the tool loop that calls the model, executes its tool calls, feeds the results
  back, and repeats until the model stops (or hits the 8-turn cap). It returns
  the agent's summary **plus the harness's log of what actually ran**.
- **`orchestrator.py`** — decomposes the spec into tasks, writes `TASKS.md`, then
  for each task briefs the agent, runs it, and judges the result **against the
  tool-action log** (ground truth, not the agent's prose). A rejected task is
  bounced back once with the reason; a second failure blocks for your decision.
- **`crew.py`** — the entry point and the only file you run. Parses args, loads
  `.env`, reads the spec, builds the runner, and hands off to the orchestrator.

---

## Requirements

- Python 3.12 (a `.venv` with everything from `requirements.txt` is expected).
- API keys for the three cloud providers, in a `.env` file (see below).
- [Ollama](https://ollama.com) running locally with the reviewer model pulled:
  ```bash
  ollama pull qwen3.6:27b
  # Ollama serves at http://127.0.0.1:11434 — no API key needed.
  ```
- `data/player_stats.parquet` — already fetched (weekly NFL player stats,
  2011–2025) via `fetch_data.py`. Only needed for the fantasy-site test job.

### Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # then fill in your real keys
```

`.env` holds the three keys under their standard SDK variable names:

```
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...
GOOGLE_API_KEY=...
```

`load_dotenv()` reads them once in `crew.py`; the provider SDKs pick them up from
the environment automatically, so no key string ever appears in the code. `.env`
is gitignored — never commit real keys.

---

## Usage

`crew.py` takes a quoted instruction, a `--project` directory (the only place the
crew may write), and an optional `--spec` file (default `SPEC.md`).

```bash
# 1. Sanity-check the plan first: writes <project>/TASKS.md and stops before
#    spending any API money on the worker agents. Eyeball the decomposition.
python crew.py "Build the site described in SPEC.md" --project ./ff_site --dry-run

# 2. Real run: orchestrator plans, then dispatches the crew task by task.
python crew.py "Build the site described in SPEC.md" --project ./ff_site
```

### Flags

| Flag | Meaning |
|---|---|
| `prompt` (positional) | The instruction, quoted. Point it at a spec file for anything nontrivial. |
| `--project` | The only directory the crew may touch (path-guarded; created if missing). Keep it separate from the harness dir so `.env` stays out of reach. |
| `--spec` | Spec file handed to the orchestrator (default `SPEC.md`). |
| `--dry-run` | Write the task plan to `TASKS.md` and stop. |

### Reading the run

stdout **is** the trace: the active agent, each tool call and its result, the
agent's summary, and the accept/bounce decision for every task. On a task's
second failure the run pauses on `input()` and you become the final retry tier:

- `s` — skip the task
- `r` — retry with a hint you type
- `a` — abort the run

### Smoke test

A trivial end-to-end check that exercises all five agents (used during
development). Point `--spec` at a throwaway spec and `--project` at a scratch
directory:

```bash
python crew.py "each agent writes its own hello file" \
  --project ./smoke_site --spec smoke_spec.md
```

Expect four tasks (one per worker role), each writing a `hello_<role>.txt` file
and being accepted by the orchestrator.

---

## Security notes

- **Key isolation.** `.env` lives in the harness directory; `--project` points at
  a separate directory. The path guard blocks any file tool from reading outside
  `--project`, so it blocks reads of `.env` for free.
- **Scrubbed subprocess environment.** `run_shell` is the only place the codebase
  spawns a process, and it always passes a copy of the environment with every
  `KEY` / `TOKEN` / `SECRET` variable removed. The keys stay in the parent
  harness process where the SDKs need them; everything an agent spawns runs in a
  world where those variables were never set.
- Set spend limits in each provider console as insurance against runaway loops.

---

## Project structure

```
crew.py           entry point (the only file you run)
runner.py         AgentRunner — one interface, four provider backends
tools.py          read_file / write_file / list_dir / run_shell + path guard + env scrub
agents.py         Agent dataclass, the five-agent roster, the tool loop
orchestrator.py   plan → dispatch → judge → bounce/escalate
SPEC.md           the fantasy-site spec (input to the crew, not code)
.env.example      key placeholders (copy to .env)
requirements.txt  pinned dependencies
fetch_data.py     one-time data pull (already run)
data/             player_stats.parquet
```

`project_01_focused_plan.md` has the full design rationale and the 2-hour scope.
