#!/usr/bin/env python3
"""
Verify Agent
============
Validates n8n Cloud health and workflow integrity after changes.
Runs as:
  - Pre-deploy check (validate workflow JSONs in workflows/)
  - Post-deploy check (confirm n8n is healthy after execute)
  - Scheduled health check (daily via CI)

Usage:
    python agents/verify/agent.py [--mode pre|post|health] [--workflow-id <id>]

Exit codes:
    0 = all checks passed
    1 = failures found (blocks CI)

Outputs:
    reports/verify_<timestamp>.md
"""
import argparse
import json
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.n8n_client import N8nClient
from shared.claude_client import ask
from shared.report import write_report, github_summary


SYSTEM_PROMPT = """You are an n8n QA engineer.
Analyze the provided verification data and produce a concise QA report.
Flag any issues as CRITICAL, WARNING, or INFO.
Be specific: mention workflow names, node names, error messages."""

REQUIRED_WORKFLOW_FIELDS = {"id", "name", "nodes", "connections"}


def check_json_files() -> list:
    """Validate all workflow JSON files in workflows/ directory."""
    issues = []
    wf_dir = Path("workflows")
    if not wf_dir.exists():
        return [{"level": "WARNING", "msg": "workflows/ directory does not exist"}]

    json_files = list(wf_dir.glob("*.json"))
    if not json_files:
        return [{"level": "INFO", "msg": "No workflow JSON files found in workflows/"}]

    for f in json_files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            issues.append({"level": "CRITICAL", "file": str(f), "msg": f"Invalid JSON: {e}"})
            continue

        missing = REQUIRED_WORKFLOW_FIELDS - set(data.keys())
        if missing:
            issues.append({
                "level": "WARNING",
                "file": str(f),
                "msg": f"Missing fields: {missing}"
            })

        nodes = data.get("nodes", [])
        if not nodes:
            issues.append({"level": "WARNING", "file": str(f), "msg": "Workflow has no nodes"})

        for node in nodes:
            if not node.get("type"):
                issues.append({
                    "level": "WARNING",
                    "file": str(f),
                    "msg": f"Node '{node.get('name', '?')}' has no type"
                })

    return issues


def check_n8n_health(client: N8nClient) -> list:
    """Check n8n Cloud health endpoint."""
    issues = []
    try:
        health = client.health()
        if health.get("status") != "ok":
            issues.append({"level": "CRITICAL", "msg": f"n8n health check failed: {health}"})
        else:
            issues.append({"level": "INFO", "msg": "n8n health check: OK"})
    except Exception as e:
        issues.append({"level": "CRITICAL", "msg": f"Cannot reach n8n: {e}"})
    return issues


def check_recent_failures(client: N8nClient, limit: int = 10) -> list:
    """Check for recent failed executions."""
    issues = []
    try:
        failed = client.get_failed_executions(limit=limit)
        if failed:
            for ex in failed[:5]:
                issues.append({
                    "level": "WARNING",
                    "msg": f"Failed execution: workflow={ex.get('workflowId')} at {ex.get('startedAt', '?')}"
                })
        else:
            issues.append({"level": "INFO", "msg": "No recent failed executions"})
    except Exception as e:
        issues.append({"level": "WARNING", "msg": f"Could not fetch executions: {e}"})
    return issues


def check_inactive_workflows(client: N8nClient) -> list:
    """Warn about workflows that are inactive (might be broken)."""
    issues = []
    try:
        workflows = client.list_workflows()
        inactive = [w for w in workflows if not w.get("active")]
        if inactive:
            for w in inactive:
                issues.append({
                    "level": "INFO",
                    "msg": f"Inactive workflow: '{w['name']}' (id={w['id']})"
                })
    except Exception as e:
        issues.append({"level": "WARNING", "msg": f"Could not list workflows: {e}"})
    return issues


def verify_specific_workflow(client: N8nClient, workflow_id: str) -> list:
    """Deep check a specific workflow after execute agent ran."""
    issues = []
    try:
        wf = client.get_workflow(workflow_id)
        executions = client.get_executions(workflow_id=workflow_id, limit=5)
        recent_failures = [e for e in executions if e.get("status") == "error"]

        if recent_failures:
            issues.append({
                "level": "CRITICAL",
                "msg": f"Workflow '{wf['name']}' still failing after fix ({len(recent_failures)} errors)"
            })
        else:
            issues.append({
                "level": "INFO",
                "msg": f"Workflow '{wf['name']}' — no recent failures ✓"
            })
    except Exception as e:
        issues.append({"level": "CRITICAL", "msg": f"Cannot verify workflow {workflow_id}: {e}"})
    return issues


def summarize_with_claude(all_issues: list) -> str:
    if not all_issues:
        return "All checks passed. No issues found."

    issue_text = json.dumps(all_issues, indent=2)
    return ask(
        SYSTEM_PROMPT,
        f"Summarize these verification results and provide recommendations:\n{issue_text}",
        max_tokens=1024
    )


def render_report(issues: list, ai_summary: str, mode: str) -> str:
    critical = [i for i in issues if i["level"] == "CRITICAL"]
    warnings = [i for i in issues if i["level"] == "WARNING"]
    infos = [i for i in issues if i["level"] == "INFO"]

    status = "🔴 FAILED" if critical else ("🟡 WARNINGS" if warnings else "🟢 PASSED")

    lines = [
        f"# Verify Agent Report — Mode: {mode}",
        f"**Status: {status}**",
        f"Critical: {len(critical)} | Warnings: {len(warnings)} | Info: {len(infos)}",
        "",
        "## AI Summary",
        ai_summary,
        "",
        "## Issues",
    ]
    for i in issues:
        emoji = {"CRITICAL": "🔴", "WARNING": "🟡", "INFO": "ℹ️"}.get(i["level"], "")
        file_part = f" `{i['file']}`" if "file" in i else ""
        lines.append(f"- {emoji} **{i['level']}**{file_part}: {i['msg']}")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Verify Agent — validate n8n health and workflows")
    parser.add_argument("--mode", choices=["pre", "post", "health"], default="health")
    parser.add_argument("--workflow-id", help="Verify specific workflow after fix")
    args = parser.parse_args()

    client = N8nClient()
    all_issues = []

    print(f"[verify] Mode: {args.mode}")

    # JSON structure checks (always)
    all_issues += check_json_files()

    # n8n health (always)
    all_issues += check_n8n_health(client)

    if args.mode in ("post", "health"):
        all_issues += check_recent_failures(client)
        all_issues += check_inactive_workflows(client)

    if args.workflow_id:
        all_issues += verify_specific_workflow(client, args.workflow_id)

    ai_summary = summarize_with_claude(all_issues)
    report_md = render_report(all_issues, ai_summary, args.mode)

    write_report("verify", report_md)
    github_summary(f"## 🔎 Verify Agent\n\n{report_md}")

    critical = [i for i in all_issues if i["level"] == "CRITICAL"]
    print(f"\n[verify] Result: {len(critical)} critical issues")
    sys.exit(1 if critical else 0)


if __name__ == "__main__":
    main()
