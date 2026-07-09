"""orchestrator.py -- plans the work and drives the crew.

Flow: ask the orchestrator model to break the spec into tasks -> write TASKS.md
-> for each task, brief the assigned agent, run it, and judge the result. A
rejected task is bounced back once with the reason; a second failure stops for a
human decision (skip / retry with a hint / abort). stdout is the trace.
"""

import json
from pathlib import Path

from agents import ROSTER, run_agent

WORKER_ROLES = ["backend", "frontend", "qa", "reviewer"]


def _ask(runner, prompt):
    """One plain text turn from the orchestrator model (no tools)."""
    agent = ROSTER["orchestrator"]
    resp = runner.run(agent.system_prompt,
                      [{"role": "user", "content": prompt}],
                      [], agent.model, agent.provider)
    return resp["text"]


def _parse_tasks(text):
    """Pull the JSON task array out of the model's reply."""
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        raise ValueError("orchestrator did not return a task list:\n" + text)
    tasks = json.loads(text[start:end + 1])
    # keep only tasks assigned to a real worker role
    return [t for t in tasks if t.get("agent") in WORKER_ROLES]


def decompose(runner, prompt, spec_text):
    """Turn the spec into an ordered list of task dicts."""
    ask = (
        f"{prompt}\n\nHere is the spec:\n\n{spec_text}\n\n"
        "Break this into a short ordered list of concrete tasks. Return ONLY a "
        "JSON array. Each element must be an object with these keys:\n"
        '  "id": a short number or slug,\n'
        '  "title": a one-line title,\n'
        f'  "agent": one of {WORKER_ROLES},\n'
        '  "brief": a clear paragraph telling that agent exactly what to build.\n'
        "Assign each task to the agent whose role fits it. Keep it to the tasks "
        "that matter for a first working version.")
    return _parse_tasks(_ask(runner, ask))


def write_tasks_file(project_dir, tasks):
    """Write the plan to TASKS.md in the project directory (the orchestrator owns it)."""
    lines = ["# TASKS", ""]
    for t in tasks:
        lines.append(f"## {t['id']}. {t['title']}  ({t['agent']})")
        lines.append(t["brief"])
        lines.append("")
    path = Path(project_dir) / "TASKS.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))
    print(f"wrote plan to {path}")


def _judge(runner, task, summary, actions):
    """Ask the orchestrator model to accept or bounce a finished task.

    The tool actions are the harness's own log of what actually ran (with each
    tool's real result), so judge on those rather than the agent's prose.
    """
    evidence = "\n".join(actions) if actions else "(the agent made no tool calls)"
    verdict = _ask(runner, (
        f"Task: {task['title']}\nBrief: {task['brief']}\n\n"
        f"Tool actions the agent actually performed, logged by the harness "
        f"(this is ground truth, not the agent's claims):\n{evidence}\n\n"
        f"The agent's own summary:\n{summary}\n\n"
        "You are signing off a first working version, not a final audit. Each "
        "agent has only a limited set of tools, and writing and running tests is "
        "the QA agent's separate task -- so do NOT bounce work just because the "
        "agent could not independently verify, test, or run it; that verification "
        "happens in a later task. ACCEPT when the log shows the brief was carried "
        "out (the expected files were written without unresolved errors). BOUNCE "
        "only for a concrete problem visible in the log: the work wasn't "
        "attempted, a tool errored and was left broken, or the output plainly "
        "contradicts the brief. Reply with the single word ACCEPT or BOUNCE, then "
        "one sentence explaining why."))
    accepted = "ACCEPT" in verdict.upper().split("BOUNCE")[0]
    return accepted, verdict.strip()


def _dispatch(runner, task, project_dir):
    """Run one task: try, judge, bounce once, then escalate to the human."""
    agent = ROSTER[task["agent"]]
    brief = task["brief"]

    for attempt in (1, 2):
        print(f"\n=== task {task['id']}: {task['title']} -> {agent.name} "
              f"(attempt {attempt}) ===")
        summary, actions = run_agent(runner, agent, brief, project_dir)
        print(f"  [{agent.name}] summary: {summary}")

        accepted, verdict = _judge(runner, task, summary, actions)
        print(f"  judge: {verdict}")
        if accepted:
            return
        brief = task["brief"] + f"\n\nA previous attempt was rejected: {verdict}"

    # second failure -> human is the final retry tier
    choice = input(f"\nTask {task['id']} failed twice. [s]kip / [r]etry with a "
                   "hint / [a]bort? ").strip().lower()
    if choice.startswith("a"):
        raise SystemExit("aborted by human")
    if choice.startswith("s"):
        print("  skipped by human")
        return
    hint = input("  hint: ")
    _dispatch(runner, {**task, "brief": task["brief"] + f"\n\nHuman hint: {hint}"},
              project_dir)


def run(runner, prompt, spec_text, project_dir, dry_run):
    """Top-level entry point called by crew.py."""
    print("planning...")
    tasks = decompose(runner, prompt, spec_text)
    print(f"decomposed into {len(tasks)} task(s):")
    for t in tasks:
        print(f"  - {t['id']}: {t['title']} ({t['agent']})")
    write_tasks_file(project_dir, tasks)

    if dry_run:
        print("\n--dry-run: plan written, stopping before any work.")
        return

    for task in tasks:
        _dispatch(runner, task, project_dir)
    print("\nall tasks done.")
