"""tools.py -- the four tools the crew can use, plus their advertised schemas.

Each tool is two halves (see the plan):
  * a function -- a thin stdlib wrapper with a path guard and string output, and
  * a schema dict -- the JSON-Schema advertisement sent to the model so it knows
    the tool exists and what arguments it takes.

The model emits a structured tool-call request; execute_tool() dispatches it to
the matching function and hands the string result back into the conversation.
Every path-taking tool is confined to the --project directory, and run_shell --
the one and only subprocess call site -- runs with a scrubbed environment so an
agent can never read the API keys.
"""

import os
import re
import subprocess
from pathlib import Path

SHELL_TIMEOUT = 120  # seconds; caps a runaway build/test command


def _safe_path(project_dir, path):
    """Resolve `path` inside project_dir, rejecting anything that escapes it.

    This is the guard that keeps every file tool (and the harness's .env, which
    lives outside project_dir) out of reach. Symlinks and '..' are resolved
    before the check, so tricks don't get around it.
    """
    root = Path(project_dir).resolve()
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"path {path!r} is outside the project directory")
    return target


def read_file(project_dir, path):
    target = _safe_path(project_dir, path)
    try:
        return target.read_text()
    except UnicodeDecodeError:
        return (f"ERROR: {path} is a binary file, not text -- don't read_file it. "
                "Load it in your code instead (e.g. pandas.read_parquet).")


def write_file(project_dir, path, content):
    target = _safe_path(project_dir, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    return f"wrote {len(content)} chars to {path}"


def list_dir(project_dir, path="."):
    target = _safe_path(project_dir, path)
    names = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir())
    return "\n".join(names) if names else "(empty)"


def scrubbed_env():
    """A copy of the environment with every key/token/secret variable removed.

    Child processes inherit the parent's full environment by default, which
    would hand the agents every API key load_dotenv() loaded. Passing this dict
    to subprocess.run(env=...) replaces that inheritance entirely.
    """
    return {k: v for k, v in os.environ.items()
            if not re.search(r"KEY|TOKEN|SECRET", k, re.IGNORECASE)}


def run_shell(project_dir, command):
    root = str(Path(project_dir).resolve())
    result = subprocess.run(
        command, shell=True, cwd=root, env=scrubbed_env(),
        capture_output=True, text=True, timeout=SHELL_TIMEOUT,
    )
    out = result.stdout + result.stderr
    return f"exit code {result.returncode}\n{out}".strip()


# --- dispatch table + advertised schemas --------------------------------

_FUNCTIONS = {
    "read_file": read_file,
    "write_file": write_file,
    "list_dir": list_dir,
    "run_shell": run_shell,
}


def execute_tool(name, args, project_dir):
    """Run a tool by name and return its result as a string.

    Backstops an unknown name (a tool the agent was never given) and turns any
    tool failure into a readable error the model can react to, instead of
    crashing the run.
    """
    func = _FUNCTIONS.get(name)
    if func is None:
        return f"ERROR: no such tool {name!r}"
    try:
        return func(project_dir, **args)
    except Exception as e:
        return f"ERROR: {type(e).__name__}: {e}"


TOOL_SCHEMAS = {
    "read_file": {
        "name": "read_file",
        "description": "Read a text file from the project directory.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string",
                                    "description": "Path relative to the project root."}},
            "required": ["path"],
        },
    },
    "write_file": {
        "name": "write_file",
        "description": "Write (or overwrite) a text file in the project directory.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path relative to the project root."},
                "content": {"type": "string", "description": "Full file contents to write."},
            },
            "required": ["path", "content"],
        },
    },
    "list_dir": {
        "name": "list_dir",
        "description": "List the entries in a project directory.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string",
                                    "description": "Directory path relative to the project root (default '.')."}},
            "required": [],
        },
    },
    "run_shell": {
        "name": "run_shell",
        "description": "Run a shell command from the project directory (used to run tests and builds).",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string", "description": "The shell command to run."}},
            "required": ["command"],
        },
    },
}
