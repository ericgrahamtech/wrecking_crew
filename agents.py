"""agents.py -- the roster and the per-agent work loop.

Five agents, five models, four providers. The agent->model map is a hardcoded
dict (ROSTER); there is no config file. Each agent carries only the tools its
role needs -- a tool it isn't given is never advertised to its model, and the
work loop refuses it as a backstop even if the model asks for it anyway.

run_agent() is the tool loop: call the model, run any tool calls it makes, feed
the results back, and repeat until the model stops calling tools (or we hit the
turn limit). One agent runs at a time; the orchestrator never runs two at once.
"""

from dataclasses import dataclass, field

from tools import TOOL_SCHEMAS, execute_tool

MAX_TURNS = 8  # tool-loop iterations before we give up on a single task


@dataclass
class Agent:
    name: str
    provider: str
    model: str
    system_prompt: str
    allowed_tools: list = field(default_factory=list)


# The roster. Model IDs are current as of this build (mini/flash tiers where the
# plan calls for them). The local model sits in the docs seat, where a weak
# result doesn't break the project.
ROSTER = {
    "orchestrator": Agent(
        name="orchestrator", provider="anthropic", model="claude-opus-4-8",
        system_prompt=(
            "You are the tech lead of a small software crew. You decompose a "
            "spec into tasks, write clear briefs, and judge whether finished "
            "work is acceptable. Be decisive and concise."),
        allowed_tools=[],
    ),
    "backend": Agent(
        name="backend", provider="anthropic", model="claude-sonnet-5",
        system_prompt=(
            "You are a backend engineer. You build the data layer, the scoring "
            "engine, and the API endpoints. Write clean, working Python. Use the "
            "file tools to read and write files in the project. When your task is "
            "done, reply with a one-paragraph summary of what you changed."),
        allowed_tools=["read_file", "write_file", "list_dir"],
    ),
    "frontend": Agent(
        name="frontend", provider="gemini", model="gemini-2.5-flash",
        system_prompt=(
            "You are a frontend engineer. You build the static HTML/CSS/JS page: "
            "the scoring form, roster slots, results table, and player search. "
            "Use the file tools to read and write files in the project. When your "
            "task is done, reply with a one-paragraph summary of what you built."),
        allowed_tools=["read_file", "write_file", "list_dir"],
    ),
    "qa": Agent(
        name="qa", provider="openai", model="gpt-5-mini",
        system_prompt=(
            "You are a QA engineer. You write pytest tests for the scoring math "
            "and run them. Use run_shell to run the tests. If tests fail, report "
            "the failure clearly. When done, reply with a summary of what you "
            "tested and the result."),
        allowed_tools=["read_file", "write_file", "run_shell", "list_dir"],
    ),
    "reviewer": Agent(
        name="reviewer", provider="ollama", model="qwen3.6:27b",
        system_prompt=(
            "You are a reviewer and technical writer. You read the code, note any "
            "obvious problems, and write the README and deploy notes. Use the file "
            "tools. When done, reply with a short summary."),
        allowed_tools=["read_file", "write_file", "list_dir"],
    ),
}


def _short(value, limit=70):
    """Trim a value for one-line trace output."""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."


def run_agent(runner, agent, task_brief, project_dir):
    """Run one agent through the tool loop.

    Returns (summary, actions): the agent's final text and the harness's own log
    of every tool call and its result. The orchestrator judges the handoff on the
    actions -- ground truth -- not just the agent's word for what it did.
    """
    messages = [{"role": "user", "content": task_brief}]
    tools = [TOOL_SCHEMAS[name] for name in agent.allowed_tools]
    actions = []

    for _ in range(MAX_TURNS):
        resp = runner.run(agent.system_prompt, messages, tools,
                          agent.model, agent.provider)
        if resp["stop_reason"] != "tool_use":
            return resp["text"], actions

        messages.append({"role": "assistant", "content": resp["text"],
                         "tool_calls": resp["tool_calls"]})
        for call in resp["tool_calls"]:
            if call["name"] not in agent.allowed_tools:
                result = f"ERROR: {agent.name} may not use {call['name']}"
            else:
                result = execute_tool(call["name"], call["arguments"], project_dir)
            line = f"{call['name']}({_short(call['arguments'])}) -> {_short(result)}"
            actions.append(line)
            print(f"    [{agent.name}] {line}")
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "name": call["name"], "content": result})

    return "(stopped: hit the tool-loop turn limit without finishing)", actions
