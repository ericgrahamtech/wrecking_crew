# Wrecking Crew — One-Pager

*A hand-rolled multi-agent coding harness: five AI agents in different roles —
tech lead, backend, frontend, QA, reviewer — that build software together on
command. **The crew is the product.** The fantasy-football stats site it built
is just the proof it works.*

~700 lines of plain Python · 6 files · no framework · 5 agents · 4 model providers

---

## The 30-second version

You hand the crew a spec — a written description of software you want. A lead
agent breaks it into tasks and hands each one to a specialist agent, which does
real work: reading files, writing code, running commands. The lead then checks
each result and either accepts it, sends it back once with feedback, or
escalates to the human. 

The interesting part is that each role runs on a *different* AI model from a
different company — Anthropic, OpenAI, Google, plus one running locally on the
machine — each placed where its strengths (and price) fit the job. The whole
thing is about 700 lines of ordinary Python with no agent framework underneath,
so every moving part is visible.

## One word to define up front: the harness

A language model on its own just produces text. A **harness** is the program
wrapped around it that turns text into action: it gives the model tools (read a
file, write a file, run a command), executes whatever the model asks for, feeds
the results back, and repeats. Claude Code, Cursor, and this project are all
harnesses — this one is just small enough to read in one sitting. An **agent**
is a model plus a role description plus the specific tools it's allowed to use.

## What actually happens on a run

One command starts it:
`python crew.py "Build the site described in SPEC.md" --project ./ff_site`. Then:

1. **The orchestrator plans.** The strongest model (Claude Opus, as tech lead)
   reads the spec, breaks it into ordered tasks, and writes the plan to a
   `TASKS.md` file. A `--dry-run` flag stops here, so you can sanity-check the
   plan before spending money on the worker agents.
2. **A worker agent runs a tool loop.** For each task, the orchestrator writes
   a brief and hands it to the right specialist. That agent loops: the model
   asks to use a tool, the harness executes it, the result goes back into the
   conversation, repeat — until the agent says it's done or hits an 8-turn cap.
3. **The orchestrator judges — on evidence, not claims.** The key design
   decision: the orchestrator grades each handoff against the harness's own log
   of what tools actually ran, not against the agent's summary of what it says
   it did. Models are confidently wrong sometimes; the tool log is ground truth.
4. **Accept, bounce, or escalate.** A passing task is accepted and the next one
   starts. A failing task is bounced back exactly once with the reason. If it
   fails again, the run pauses and asks the human: skip, retry with a hint, or
   abort. The human is the final retry tier — by design, not as a fallback.

One agent works at a time — no parallel edits, so agents can never overwrite
each other. It's slower, and that's a deliberate trade at this scale.

## Five agents, four providers — placed by strength and price

| Agent | Model | Why this seat |
|---|---|---|
| **Orchestrator** | Claude Opus (Anthropic) | Planning and judging other agents' work is the hardest job — it gets the strongest, most expensive model. |
| **Backend** | Claude Sonnet (Anthropic) | Core logic — data layer, scoring math, API. Needs the most reliable tool use, one tier down in cost. |
| **Frontend** | Gemini Flash (Google) | Strong at UI code, cheap and fast; also proves the harness isn't wedded to one vendor. |
| **QA** | GPT-5 mini (OpenAI) | Writing and running tests is a well-defined loop with a built-in check — a small model handles it fine. |
| **Reviewer / Docs** | Qwen 27B (local, via Ollama) | Runs free on the machine, no API. It sits in the one seat where failure is cheap: if the review is weak, nothing breaks. |

> The routing principle in one line: match each role's stakes to a model's
> capability and cost — and never put the weakest model in the critical path.

## The four technical ideas worth explaining

If the conversation goes one level deeper, these are the ideas the project
actually demonstrates — each maps to one small file.

**Tools are a contract** (`tools.py`) — Each tool is two halves: a JSON schema
sent to the model ("this tool exists, here are its arguments") and a plain
Python function the harness runs when the model asks. The model never touches
the machine — it only emits structured requests, and the harness decides what
executes. That gap is where all the safety lives.

**One interface over four providers** (`runner.py`) — Every provider's API
speaks a different dialect — different request formats, different tool-call
shapes. A single translation layer normalizes them all to one response shape,
so the rest of the code doesn't know or care which company's model is on the
other end. This is what makes models swappable components instead of lock-in.

**Least privilege, enforced in code** (`tools.py` + `agents.py`) — Each agent
is advertised only the tools its role needs — a tool it isn't told about
doesn't exist for it. Every file path is confined to one project directory, so
agents can't read the API keys. And every shell command runs in a scrubbed
environment with all secrets stripped, so even an innocent debugging command
can't leak a key into a model's context.

**Verify on ground truth, not self-report** (`orchestrator.py`) — Agents grade
each other on the log of actions that actually happened, never on prose
claims. This is arguably the most transferable lesson in the project: any AI
system that trusts its own components' self-reports will eventually ship a
confident lie.

### Why hand-rolled instead of a framework like CrewAI or LangGraph?

Because the point of the class project is understanding the mechanics those
frameworks hide. Everything a framework does — the tool loop, the routing, the
handoffs — is on the surface here in 700 lines. Once you've built it by hand
once, framework choices stop being magic and become trade-offs you can
evaluate.

## What this pattern means for a business

Strip away the coding context and the architecture is a general template for
automating knowledge work: **decompose → route to the cheapest model that can
do the job → verify against evidence → escalate to a human on repeated
failure.** Concretely:

**Cost routing is a real production lever.** Frontier models can cost 20–50×
more per token than small ones. A business that routes every task to the
flagship model overpays; one that routes triage, drafting, and formatting to
cheap or local models and saves the expensive model for judgment calls gets the
same output at a fraction of the cost. The roster table above is that idea in
miniature.

**Verification is the moat, not the model.** Everyone rents the same models.
What makes an AI-powered process trustworthy enough to run a real workflow is
the checking layer around it — grading outputs against ground truth, bounded
retries, a human escalation path. That's the part competitors can't buy off
the shelf, and it's the part this project spends most of its design on.

**The same shape fits non-coding work.** Support triage (cheap model
classifies, strong model handles hard cases, human gets the escalations),
contract review, content pipelines, financial reconciliation — anything
decomposable into brief → work → check. The domain changes; the harness shape
doesn't.

**Local models change the privacy math.** One of the five agents runs entirely
on the local machine — no data leaves the building, no per-token bill. For a
company with sensitive data, hybrid routing (local models for confidential
material, cloud models for hard reasoning) is where a lot of enterprise AI is
heading.

## Where harnesses go from here

This project runs one agent at a time for a couple of hours with a human
nearby. Every constraint in that sentence is currently being removed across the
industry, and each removal changes what the pattern can do:

**Parallelism.** Serial execution here is a safety choice, not a limit. With
proper workspace isolation (separate branches or sandboxes per agent), a
harness dispatches ten agents at once and merges results — turning a two-hour
build into minutes, or exploring five competing designs simultaneously and
keeping the best.

**Duration.** The bounce-once-then-escalate loop is the seed of autonomy. Make
verification strong enough and the human stops being a retry tier and becomes a
reviewer of finished work — fleets running overnight, opening pull requests by
morning.

**Scope.** Give agents more tools than read/write/shell — browsers, email,
spreadsheets, deploy pipelines — and the same orchestrate–work–verify loop runs
business operations, not just codebases. The org-chart shape of this project (a
lead, specialists, QA, review) is not a coincidence; harnesses at scale start
to look like organizations.

> The bottleneck at every scale is the same one this 700-line project centers:
> verification. Model capability is compounding fast; trust in unattended
> output is the scarce resource. Whoever builds the checking layer sets the
> pace.

That's also the honest caveat to close on: more autonomy means more surface
area for expensive or destructive mistakes, which is why the small version
already has spend caps, a path-guarded sandbox, scrubbed secrets, and a human
in the loop. Scaling the crew means scaling the guardrails first.

---

*Files: `crew.py` · `runner.py` · `tools.py` · `agents.py` · `orchestrator.py` · `SPEC.md`*
