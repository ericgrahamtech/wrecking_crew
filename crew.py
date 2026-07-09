"""crew.py -- the entry point and the only file you run.

    python crew.py "Build the site described in SPEC.md" --project ./ff_site

It loads the API keys from .env, reads the spec, builds the runner, and hands
off to the orchestrator. The spec lives in a file (SPEC.md by default) so the
command line stays short.
"""

import argparse
from pathlib import Path

from dotenv import load_dotenv

import orchestrator
from runner import AgentRunner


def main():
    parser = argparse.ArgumentParser(description="Wrecking Crew -- a multi-provider dev crew.")
    parser.add_argument("prompt", help="The instruction, quoted. Point it at a spec file.")
    parser.add_argument("--project", required=True,
                        help="The only directory the crew may touch.")
    parser.add_argument("--spec", default="SPEC.md",
                        help="Spec file to hand the orchestrator (default SPEC.md).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Write the task plan to TASKS.md and stop.")
    args = parser.parse_args()

    # Load keys once, here. The provider SDKs read their own env vars; no key
    # string ever appears in the code.
    load_dotenv()

    spec_path = Path(args.spec)
    spec_text = spec_path.read_text() if spec_path.exists() else ""
    if not spec_text:
        print(f"warning: spec file {args.spec} not found or empty; "
              "planning from the prompt alone.")

    project_dir = Path(args.project)
    project_dir.mkdir(parents=True, exist_ok=True)

    runner = AgentRunner()
    orchestrator.run(runner, args.prompt, spec_text, project_dir, args.dry_run)


if __name__ == "__main__":
    main()
