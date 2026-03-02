#!/usr/bin/env python3
"""
Research Agent
==============
Investigates failed/broken n8n workflows.
Fetches execution logs, inspects workflow structure,
and produces a RESEARCH.md report consumed by Plan Agent.

Usage:
    python agents/research/agent.py [--workflow-id <id>] [--limit 20]

Outputs:
    reports/research_<timestamp>.md
    reports/research_<timestamp>.json  (structured findings)
"""
import argparse
import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.n8n_client import N8nClient
from shared.claude_client import ask
from shared.report import write_report, write_json, github_summary


SYSTEM_PROMPT = """You are an n8n automation expert and debugger.
You analyze n8n workflow execution failures and identify root causes.
Your output is a structured markdown report with:
- Executive summary (2-3 sentences)
- List of affected workflows with IDs
- Root cause analysis per failure
- Error patterns found
- Recommended fixes (specific, actionable)
- Risk assessment (low/medium/high)
Be precise. Reference node names, error messages, and workflow IDs directly."""


def fetch_context(client: N8nClient, workflow_id: str = None, limit: int = 20) -> dict:
    """Gather all relevant data from n8n."""
    print("[research] Fetching failed executions...")
    failed = client.get_failed_executions(limit=limit)
    if workflow_id:
        failed = [e for e in failed if e.get("workflowId") == workflow_id]

    print(f"[research] Found {len(failed)} failed executions")

    workflows_detail = {}
    for execution in failed[:10]:  # cap at 10 for context size
        wf_id = execution.get("workflowId")
        if wf_id and wf_id not in workflows_detail:
            try:
                workflows_detail[wf_id] = client.get_workflow(wf_id)
            except Exception as e:
                print(f"[research] Warning: could not fetch workflow {wf_id}: {e}")

    all_workflows = client.list_workflows()
    inactive = [w for w in all_workflows if not w.get("active", True)]

    return {
        "failed_executions": failed,
        "workflows_detail": workflows_detail,
        "all_workflows_summary": [
            {"id": w["id"], "name": w["name"], "active": w.get("active")}
            for w in all_workflows
        ],
        "inactive_workflows": inactive,
        "health": client.health(),
    }


def analyze(context: dict) -> str:
    """Ask Claude to analyze the failures."""
    print("[research] Sending to Claude for analysis...")

    user_msg = f"""Analyze these n8n failures and produce a research report:

## n8n Health
{json.dumps(context['health'], indent=2)}

## Failed Executions ({len(context['failed_executions'])} total)
{json.dumps(context['failed_executions'][:10], indent=2)}

## Affected Workflow Details
{json.dumps(context['workflows_detail'], indent=2)}

## All Workflows Summary
{json.dumps(context['all_workflows_summary'], indent=2)}

## Inactive Workflows
{json.dumps(context['inactive_workflows'], indent=2)}

Produce a detailed RESEARCH.md report."""

    return ask(SYSTEM_PROMPT, user_msg, max_tokens=4096)


def main():
    parser = argparse.ArgumentParser(description="Research Agent — analyze n8n failures")
    parser.add_argument("--workflow-id", help="Focus on specific workflow ID")
    parser.add_argument("--limit", type=int, default=20, help="Max executions to fetch")
    args = parser.parse_args()

    client = N8nClient()

    context = fetch_context(client, workflow_id=args.workflow_id, limit=args.limit)
    report_md = analyze(context)

    write_json("research", context)
    report_path = write_report("research", report_md)

    github_summary(f"## 🔍 Research Agent Report\n\n{report_md}")

    print(f"\n[research] Done. Report: {report_path}")
    print(f"[research] Failed executions found: {len(context['failed_executions'])}")

    # Exit code 1 if failures found (triggers plan agent in CI)
    sys.exit(1 if context["failed_executions"] else 0)


if __name__ == "__main__":
    main()
