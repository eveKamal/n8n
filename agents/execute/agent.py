#!/usr/bin/env python3
"""
Execute Agent
=============
Reads the Plan Agent output and applies fixes to n8n Cloud.
- Updates workflows via n8n API
- Exports changed workflow JSONs to workflows/ for versioning
- Creates a GitHub PR via git commit (in CI) or direct push

Usage:
    python agents/execute/agent.py [--plan-file reports/plan_<ts>.json] [--dry-run]

Outputs:
    workflows/<name>.json  (updated workflow exports)
    reports/execute_<timestamp>.md
"""
import argparse
import json
import sys
import os
import copy
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.n8n_client import N8nClient
from shared.claude_client import ask
from shared.report import write_report, write_json, github_summary


SYSTEM_PROMPT = """You are an n8n workflow engineer.
Given a workflow JSON and a fix description, produce the corrected workflow JSON.
Return ONLY valid JSON, no explanation, no markdown fences.
Preserve all existing fields. Only change what the fix describes."""


def load_latest_plan() -> dict:
    plans = sorted(Path("reports").glob("plan_*.json"), reverse=True)
    if not plans:
        raise FileNotFoundError("No plan JSON found. Run plan agent first.")
    print(f"[execute] Using plan: {plans[0]}")
    return json.loads(plans[0].read_text(encoding="utf-8"))


def fix_workflow_with_claude(workflow: dict, task: dict) -> dict:
    """Ask Claude to apply a fix to the workflow JSON."""
    prompt = f"""Fix this n8n workflow JSON.

Fix to apply: {task['description']}
Node to fix: {task.get('node_name', 'N/A')}

Current workflow JSON:
{json.dumps(workflow, indent=2)}

Return the complete fixed workflow JSON only."""

    result_text = ask(SYSTEM_PROMPT, prompt, max_tokens=8192)

    try:
        return json.loads(result_text)
    except json.JSONDecodeError as e:
        print(f"[execute] Warning: Claude returned invalid JSON for task {task['id']}: {e}")
        return workflow  # fallback: no change


def export_workflow(workflow: dict):
    """Save workflow JSON to workflows/ directory."""
    Path("workflows").mkdir(exist_ok=True)
    name = workflow.get("name", workflow.get("id", "unknown"))
    safe_name = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip()
    path = Path("workflows") / f"{safe_name}.json"
    path.write_text(json.dumps(workflow, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[execute] Exported: {path}")
    return path


def run_task(client: N8nClient, task: dict, dry_run: bool) -> dict:
    action = task["action"]
    wf_id = task.get("workflow_id")
    result = {"task_id": task["id"], "action": action, "status": "skipped", "details": ""}

    print(f"\n[execute] Task {task['id']}: {action} on workflow {wf_id}")

    try:
        if action == "ACTIVATE":
            if not dry_run:
                client.activate_workflow(wf_id)
            result.update({"status": "ok", "details": f"Workflow {wf_id} activated"})

        elif action == "DEACTIVATE":
            if not dry_run:
                client.deactivate_workflow(wf_id)
            result.update({"status": "ok", "details": f"Workflow {wf_id} deactivated"})

        elif action in ("FIX_NODE", "UPDATE"):
            workflow = client.get_workflow(wf_id)
            original = copy.deepcopy(workflow)

            fixed = fix_workflow_with_claude(workflow, task)

            if fixed != original:
                if not dry_run:
                    client.update_workflow(wf_id, fixed)
                export_workflow(fixed)
                result.update({"status": "ok", "details": f"Workflow {wf_id} updated"})
            else:
                result.update({"status": "no_change", "details": "Claude made no changes"})

        elif action == "DELETE":
            if not dry_run:
                client.delete_workflow(wf_id)
            result.update({"status": "ok", "details": f"Workflow {wf_id} deleted"})

        elif action == "CREATE":
            # For CREATE, description should include full workflow JSON path
            wf_file = task.get("workflow_file")
            if wf_file:
                wf_data = json.loads(Path(wf_file).read_text())
                if not dry_run:
                    created = client.create_workflow(wf_data)
                    export_workflow(created)
                result.update({"status": "ok", "details": f"Workflow created"})

    except Exception as e:
        result.update({"status": "error", "details": str(e)})
        print(f"[execute] ERROR: {e}")

    return result


def main():
    parser = argparse.ArgumentParser(description="Execute Agent — apply fixes to n8n")
    parser.add_argument("--plan-file", help="Path to plan JSON file")
    parser.add_argument("--dry-run", action="store_true", help="Simulate without making changes")
    args = parser.parse_args()

    if args.dry_run:
        print("[execute] DRY RUN MODE — no changes will be made")

    client = N8nClient()

    if args.plan_file:
        plan = json.loads(Path(args.plan_file).read_text(encoding="utf-8"))
    else:
        plan = load_latest_plan()

    tasks = plan.get("tasks", [])
    print(f"[execute] Executing {len(tasks)} tasks...")

    results = []
    for task in tasks:
        r = run_task(client, task, dry_run=args.dry_run)
        results.append(r)

    ok = [r for r in results if r["status"] == "ok"]
    errors = [r for r in results if r["status"] == "error"]

    summary_md = f"""## ⚡ Execute Agent Results

| Task | Action | Status | Details |
|------|--------|--------|---------|
""" + "\n".join(
        f"| {r['task_id']} | {r['action']} | {r['status']} | {r['details']} |"
        for r in results
    ) + f"""

**Total:** {len(tasks)} tasks | ✅ {len(ok)} ok | ❌ {len(errors)} errors
{"⚠️ DRY RUN — no actual changes made" if args.dry_run else ""}
"""

    write_json("execute", {"results": results, "dry_run": args.dry_run})
    write_report("execute", summary_md)
    github_summary(summary_md)

    print(f"\n[execute] Done: {len(ok)}/{len(tasks)} tasks succeeded")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
