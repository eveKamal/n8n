#!/usr/bin/env python3
"""
Plan Agent
==========
Reads the Research Agent output and creates a concrete fix plan.
Outputs PLAN.md listing exact changes to make per workflow.

Usage:
    python agents/plan/agent.py --research-file reports/research_<ts>.md

Outputs:
    reports/plan_<timestamp>.md
    reports/plan_<timestamp>.json  (machine-readable action list)
"""
import argparse
import json
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.n8n_client import N8nClient
from shared.claude_client import ask
from shared.report import write_report, write_json, github_summary


SYSTEM_PROMPT = """You are an n8n workflow architect.
Given a research report about n8n failures, produce a precise execution plan.

Your PLAN.md must contain:
1. **Goal** — one sentence describing what we're fixing
2. **Affected Workflows** — list with IDs and names
3. **Tasks** — numbered list, each task must have:
   - Task ID (T1, T2, ...)
   - Workflow ID and name
   - Action type: CREATE | UPDATE | DELETE | ACTIVATE | DEACTIVATE | FIX_NODE
   - Specific change description (which node, what setting, what value)
   - Risk: LOW | MEDIUM | HIGH
   - Rollback: how to undo this change
4. **Execution Order** — which tasks depend on others
5. **Verification Steps** — how to confirm each fix worked
6. **Out of Scope** — what we're NOT fixing in this run

Output valid JSON block at the end with this schema:
```json
{
  "plan_version": "1.0",
  "tasks": [
    {
      "id": "T1",
      "workflow_id": "xxx",
      "action": "FIX_NODE",
      "node_name": "HTTP Request",
      "description": "Change URL from ... to ...",
      "risk": "LOW",
      "rollback": "revert JSON field nodes[x].parameters.url"
    }
  ]
}
```"""


def load_latest_research() -> str:
    reports = sorted(Path("reports").glob("research_*.md"), reverse=True)
    if not reports:
        raise FileNotFoundError("No research report found. Run research agent first.")
    print(f"[plan] Using research report: {reports[0]}")
    return reports[0].read_text(encoding="utf-8")


def enrich_with_workflows(research_md: str, client: N8nClient) -> str:
    """Append current workflow list to give Claude fresh context."""
    workflows = client.list_workflows()
    summary = json.dumps(
        [{"id": w["id"], "name": w["name"], "active": w.get("active")} for w in workflows],
        indent=2
    )
    return f"{research_md}\n\n## Current n8n Workflows (live)\n```json\n{summary}\n```"


def parse_json_block(plan_md: str) -> dict:
    """Extract JSON block from plan markdown."""
    import re
    match = re.search(r"```json\s*(\{.*?\})\s*```", plan_md, re.DOTALL)
    if match:
        return json.loads(match.group(1))
    return {"tasks": []}


def main():
    parser = argparse.ArgumentParser(description="Plan Agent — create fix plan from research")
    parser.add_argument("--research-file", help="Path to research markdown file")
    args = parser.parse_args()

    client = N8nClient()

    if args.research_file:
        research_md = Path(args.research_file).read_text(encoding="utf-8")
    else:
        research_md = load_latest_research()

    enriched = enrich_with_workflows(research_md, client)

    print("[plan] Generating fix plan with Claude...")
    plan_md = ask(SYSTEM_PROMPT, enriched, max_tokens=4096)

    tasks = parse_json_block(plan_md)
    write_json("plan", tasks)
    report_path = write_report("plan", plan_md)

    github_summary(f"## 📋 Plan Agent\n\n{plan_md}")

    print(f"\n[plan] Done. Report: {report_path}")
    print(f"[plan] Tasks planned: {len(tasks.get('tasks', []))}")


if __name__ == "__main__":
    main()
