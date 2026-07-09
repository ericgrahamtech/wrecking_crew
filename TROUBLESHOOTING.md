# Troubleshooting Log

A record of the problems hit while building and running the Wrecking Crew
harness, and how each was resolved. Ordered roughly as they happened.

## 1. Verifying the four provider backends (runner.py)

The plan calls `runner.py` the highest-risk file (provider tool-call formats
differ), so each backend was confirmed with a live "reply with ok" call before
building anything on top of it. Two surprises surfaced:

- **OpenAI `gpt-5-mini` rejected `max_tokens`.** The call failed with
  `400 ... 'max_tokens' is not supported with this model. Use
  'max_completion_tokens' instead`. The gpt-5 tier renamed the output cap.
  **Fix:** the OpenAI backend passes `max_completion_tokens`; the Ollama backend
  (same OpenAI protocol, local server) still passes `max_tokens`. The parameter
  name is now a small per-backend argument.

- **The local model returned empty text.** `nemotron-3-nano` (and later
  `qwen3.6:27b`) sometimes came back with an empty `content` string. Inspecting
  the raw reply showed the answer had gone into a separate `reasoning` field —
  these are "thinking" models. This is variance, not a crash, and the plan
  deliberately seats the local model in the fault-tolerant docs role for exactly
  this reason. Left as-is.

## 2. Verifying the tool-call round-trip

Plain-text replies passing isn't enough — the real risk is the tool loop. A full
round-trip (model requests a tool → harness runs it → result fed back → model
answers) was tested against all four providers. All four passed, which validated
the message-format translation in `runner.py` (`_to_anthropic`, `_to_openai`,
`_to_gemini`).

## 3. Verifying the security guards (tools.py)

Confirmed before trusting agents with file/shell access:

- Path escapes via `..` and via an absolute path outside the project were both
  rejected by `_safe_path`.
- `run_shell`'s child process saw **empty** `ANTHROPIC_API_KEY` / `*_TOKEN`
  variables (the `scrubbed_env()` filter works) while keeping harmless ones like
  `PATH`. Keys never reach a subprocess.
- An unknown tool name is backstopped by `execute_tool` instead of crashing.

## 4. Frontend task bounced — unverified API field names

During the real build, the orchestrator's judge **bounced the frontend task
twice**. The frontend agent had written `index.html` but only read `main.py`,
never checking the actual JSON keys the `/api/rankings` response returns. The
results-table JavaScript could therefore read the wrong field names (e.g.
`points` vs `fantasy_points`) and render a blank table.

**Resolution:** this was a correct catch, not an over-strict judge, so we
retried with a hint telling the frontend to read `data_layer.py` and the
`/api/rankings` handler and match the exact JSON keys before writing the page.

## 5. Gemini crash — `'NoneType' object has no attribute 'parts'`

On the hinted retry, the run crashed in `runner.py._run_gemini` at
`candidate.content.parts`, because `candidate.content` was `None`.

**Root cause:** `gemini-2.5-flash` "thinks" by default, and those thinking tokens
count against `max_output_tokens` (4096). On a heavy turn (read two files, then
write a ~10 KB HTML file) thinking consumed the whole budget, so Gemini returned
`finish_reason=MAX_TOKENS` with no content. This also explained the earlier
empty frontend summaries — the model was being starved before it could produce
output.

**Fix (two changes in `_run_gemini`):**
1. Disabled Gemini thinking with `ThinkingConfig(thinking_budget=0)`, so the full
   token budget goes to real output and tool calls.
2. Guarded the `None` content so a bad turn returns an empty result the loop can
   handle instead of taking down the whole run.

**Verified** by replaying the failing scenario against stub backend files: the
frontend now reads both files, writes `index.html`, and its table JS uses the
exact backend keys.

## 6. Reviewer task bounced — no written deliverable

The reviewer task (local model, `qwen3.6:27b`) read the code but produced an
**empty summary** and never wrote a README or a review verdict, so the judge
bounced it — correctly, since nothing landed on disk. The empty output is the
same reasoning-model behavior from step 1 (answer goes to the `reasoning` field).

**Resolution:** skipped it. The reviewer sits in the fault-tolerant seat by
design; the critical path (backend built, frontend built, QA tested) had already
passed, so the site was complete without it. Two follow-ups noted for later: a
forcing hint that makes the deliverable a `write_file` call rather than prose, or
a runner-level fallback that reads the local model's `reasoning` field when
`content` is empty.

## 7. Running the finished app

The crew wrote a FastAPI app, but `fastapi`/`uvicorn` were not in the original
`requirements.txt`; confirmed both are installed in the venv. File paths in the
app are anchored to `Path(__file__).resolve().parent`, so it runs regardless of
the current directory. Smoke-tested every endpoint on a scratch port:

- `GET /` serves the frontend HTML,
- `GET /api/defaults` returns scoring rules + roster + season,
- `POST /api/rankings` returns the full ranked player list with
  `points / overall_rank / position_rank / startable`.

Run command (from the repo root):

```bash
cd ff_site
../.venv/bin/uvicorn main:app --reload
# then open http://127.0.0.1:8000
```
