"""Structure of releases-repo/.github/workflows/endpoint.yml (YAML validation, permissions, no unpinned actions)."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF_PATH = ROOT / "releases-repo" / ".github" / "workflows" / "endpoint.yml"
TEXT = WF_PATH.read_text()
WF = yaml.safe_load(TEXT)
ON = WF.get("on", WF.get(True))  # PyYAML reads the bare key `on` as True


def test_triggers():
    crons = [s["cron"] for s in ON["schedule"]]
    assert "*/15 * * * *" in crons
    assert "workflow_dispatch" in ON
    assert len(crons) == 3


def test_permissions_minimal():
    assert WF["permissions"] == {}
    jobs = WF["jobs"]
    assert jobs["publish"]["permissions"] == {"contents": "write"}
    assert jobs["keepalive"]["permissions"] == {"actions": "write"}
    assert jobs["backup-freshness"]["permissions"] == {}


def test_job_conditions_match_crons():
    crons = [s["cron"] for s in ON["schedule"]]
    for job in WF["jobs"].values():
        for cron in re.findall(r"github\.event\.schedule == '([^']+)'", job["if"]):
            assert cron in crons


def test_actions_pinned_to_shas():
    for job in WF["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                assert re.match(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$", step["uses"]), step["uses"]


def test_step_order_health_before_write():
    names = [s.get("id") or s["name"] for s in WF["jobs"]["publish"]["steps"]]
    assert names.index("select") < names.index("write")
    health = next(i for i, s in enumerate(WF["jobs"]["publish"]["steps"]) if "healthz" in s.get("run", ""))
    assert names.index("select") < health < names.index("write")


def test_no_expression_injection_in_run():
    # step outputs and event data reach shell scripts only through env, never ${{ }} inside run:
    for job in WF["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step.get("name")


def test_secrets_only_where_needed():
    assert TEXT.count("secrets.RUNPOD_RO_KEY") == 1
    assert "set -x" not in TEXT
