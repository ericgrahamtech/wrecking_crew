import sys
import subprocess
import time
import json
import os
import signal

import pytest

# Ensure project root is on sys.path so imports like `from scoring import ...` work
TESTS_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(TESTS_DIR, ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scoring import calculate_fantasy_points, DEFAULT_SCORING_RULES


def test_calculate_fantasy_points_default_and_override():
    # Hand-constructed stat line
    stats = {
        "passing_yards": 250,
        "passing_tds": 2,
        "passing_interceptions": 1,
        "rushing_yards": 30,
        "rushing_tds": 1,
        "receptions": 5,
        "receiving_yards": 60,
        "receiving_tds": 1,
        "two_pt_conversions": 1,
        "fumbles_lost": 1,
    }

    # Compute expected under default rules (hand-calculated):
    # passing: 250/25 = 10
    # pass TDs: 2 * 4 = 8
    # INTs: 1 * -2 = -2
    # rushing: 30/10 = 3
    # rush TD: 1 * 6 = 6
    # receptions: 5 * 0.5 = 2.5
    # receiving yards: 60/10 = 6
    # receiving TD: 1 * 6 = 6
    # two-pt: 1 * 2 = 2
    # fumble: 1 * -2 = -2
    # total = 39.5
    expected_default = 39.5
    pts_default = calculate_fantasy_points(stats, DEFAULT_SCORING_RULES)
    assert pts_default == expected_default, f"expected {expected_default}, got {pts_default}"

    # Now change rules: make receptions full PPR and make passing yards worth less
    rules_override = dict(DEFAULT_SCORING_RULES)
    rules_override["reception"] = 1.0
    rules_override["pass_yds_per_pt"] = 50  # 250/50 = 5 instead of 10

    # Recompute expected: original 39.5 -5 (passing yards change) +2.5 (receptions change) = 37.0
    expected_override = 37.0
    pts_override = calculate_fantasy_points(stats, rules_override)
    assert pts_override == expected_override, f"expected {expected_override}, got {pts_override}"


def _start_uvicorn_process(port=8001):
    """Start uvicorn as a subprocess and return the Popen object."""
    cmd = [sys.executable, "-m", "uvicorn", "main:app", "--port", str(port), "--host", "127.0.0.1"]
    # Start in its own process group so we can kill the whole tree if needed
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=os.setsid)
    return proc


def _stop_process(proc):
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    proc.wait(timeout=5)


def test_api_integration_smoke():
    port = 8001
    proc = _start_uvicorn_process(port=port)
    try:
        # Wait for server to start; poll for readiness up to a timeout
        url_base = f"http://127.0.0.1:{port}"
        timeout = 15
        started = False
        for _ in range(timeout):
            try:
                resp = subprocess.run(["curl", "-sS", f"{url_base}/api/defaults"], capture_output=True, text=True, timeout=2)
                if resp.returncode == 0 and resp.stdout:
                    # Try parse JSON to confirm it's a valid response
                    data = json.loads(resp.stdout)
                    started = True
                    break
            except Exception:
                pass
            time.sleep(1)

        if not started:
            out, err = proc.communicate(timeout=1)
            pytest.fail(f"uvicorn did not start in time. stdout={out!r} stderr={err!r}")

        # Validate /api/defaults contains scoring and roster and season
        resp = subprocess.run(["curl", "-sS", f"{url_base}/api/defaults"], capture_output=True, text=True, timeout=5)
        assert resp.returncode == 0, f"curl failed: {resp.stderr}"
        defaults = json.loads(resp.stdout)
        assert "scoring" in defaults and "roster" in defaults and "season" in defaults
        # Check a couple of scoring keys match library defaults
        scoring = defaults["scoring"]
        assert scoring["pass_yds_per_pt"] == DEFAULT_SCORING_RULES["pass_yds_per_pt"]
        assert scoring["reception"] == DEFAULT_SCORING_RULES["reception"]
        roster = defaults["roster"]
        assert roster["QB"] == 1 and roster["RB"] == 2 and roster["FLEX"] == 1

        # POST /api/rankings with empty body (defaults)
        post = subprocess.run([
            "curl",
            "-sS",
            "-X",
            "POST",
            "-H",
            "Content-Type: application/json",
            "-d",
            "{}",
            f"{url_base}/api/rankings",
        ], capture_output=True, text=True, timeout=10)
        assert post.returncode == 0, f"curl POST failed: {post.stderr}"
        rankings = json.loads(post.stdout)
        assert isinstance(rankings, list) and len(rankings) > 0
        # Check first item has expected fields
        first = rankings[0]
        for key in ("player_id", "points", "overall_rank", "position_rank", "startable"):
            assert key in first
        assert isinstance(first["points"], (int, float))
        assert isinstance(first["overall_rank"], int) and first["overall_rank"] >= 1

    finally:
        # Ensure process is killed
        try:
            _stop_process(proc)
        except Exception:
            pass
