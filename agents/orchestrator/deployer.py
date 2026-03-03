#!/usr/bin/env python3
"""
Deployer Sub-Agent
==================
Sub-agent 3 of 3 — controlled by the Orchestrator.

Responsibilities:
  - Take the fixed workflow JSON from the Fixer
  - Export it to workflows/ with proper naming
  - Validate the exported JSON is well-formed
  - Optionally push to n8n Cloud via API (if credentials available)
  - Produce a deployment report

Outputs:
  workflows/<name>.json             (the deployed workflow file)
  reports/deploy_<timestamp>.md     (deployment report)
  reports/deploy_<timestamp>.json   (machine-readable results)
"""
import json
import sys
import os
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.report import write_report, write_json


REQUIRED_FIELDS = {"nodes", "connections"}
WORKFLOW_DIR = Path("workflows")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_workflow_json(workflow: dict) -> list:
    """Final validation before export."""
    issues = []

    # Required top-level fields
    missing = REQUIRED_FIELDS - set(workflow.keys())
    if missing:
        issues.append(f"Missing required fields: {missing}")

    # Must have at least one node
    nodes = workflow.get("nodes", [])
    if not nodes:
        issues.append("Workflow has no nodes")

    # Every node must have name and type
    for i, node in enumerate(nodes):
        if not node.get("name"):
            issues.append(f"Node at index {i} has no name")
        if not node.get("type"):
            issues.append(f"Node '{node.get('name', f'index-{i}')}' has no type")

    # All connection targets must reference existing nodes
    node_names = {n["name"] for n in nodes}
    for src, conn_types in workflow.get("connections", {}).items():
        if src not in node_names:
            issues.append(f"Connection source '{src}' not in nodes")
        for conn_type, outputs in conn_types.items():
            for targets in outputs:
                for t in targets:
                    if t["node"] not in node_names:
                        issues.append(f"Connection target '{t['node']}' not in nodes")

    # JSON must be serializable (catches circular refs, etc.)
    try:
        json.dumps(workflow)
    except (TypeError, ValueError) as e:
        issues.append(f"Workflow is not JSON-serializable: {e}")

    return issues


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def export_workflow(workflow: dict, filename: str = None) -> Path:
    """Export workflow JSON to workflows/ directory."""
    WORKFLOW_DIR.mkdir(exist_ok=True)

    if not filename:
        name = workflow.get("name", "unnamed_workflow")
        # Sanitize for filesystem
        safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
        safe = safe.strip().replace(" ", "_").lower()
        # Remove consecutive underscores
        while "__" in safe:
            safe = safe.replace("__", "_")
        filename = f"{safe}.json"

    path = WORKFLOW_DIR / filename
    path.write_text(
        json.dumps(workflow, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )
    return path


# ---------------------------------------------------------------------------
# Optional: Push to n8n Cloud
# ---------------------------------------------------------------------------

def push_to_n8n(workflow: dict, dry_run: bool = True) -> dict:
    """Push workflow to n8n Cloud if credentials are available."""
    result = {"pushed": False, "details": ""}

    n8n_url = os.environ.get("N8N_URL")
    n8n_key = os.environ.get("N8N_API_KEY")

    if not n8n_url or not n8n_key:
        result["details"] = "Skipped: N8N_URL or N8N_API_KEY not set"
        return result

    if dry_run:
        result["details"] = "Skipped: dry-run mode"
        return result

    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        from shared.n8n_client import N8nClient
        client = N8nClient()

        # Check if workflow exists by name
        existing = client.list_workflows()
        wf_name = workflow.get("name", "")
        match = None
        for w in existing:
            if w.get("name") == wf_name:
                match = w
                break

        if match:
            client.update_workflow(match["id"], workflow)
            result.update({"pushed": True, "details": f"Updated existing workflow '{wf_name}' (id={match['id']})"})
        else:
            created = client.create_workflow(workflow)
            result.update({"pushed": True, "details": f"Created new workflow '{wf_name}' (id={created.get('id', '?')})"})

    except Exception as e:
        result["details"] = f"Push failed: {e}"

    return result


# ---------------------------------------------------------------------------
# Main deploy pipeline
# ---------------------------------------------------------------------------

def deploy_workflow(workflow: dict, fix_report: dict,
                    filename: str = None, dry_run: bool = True) -> dict:
    """Full deploy: validate → export → optionally push to n8n."""
    print("[deployer] Validating workflow...")
    validation_issues = validate_workflow_json(workflow)

    if validation_issues:
        print(f"[deployer] VALIDATION FAILED: {len(validation_issues)} issues")
        for issue in validation_issues:
            print(f"  - {issue}")
        report = {
            "status": "FAILED",
            "validation_issues": validation_issues,
            "exported_path": None,
            "n8n_push": {"pushed": False, "details": "Blocked by validation errors"},
        }
        report_md = render_deploy_report(report, fix_report)
        write_report("deploy", report_md)
        write_json("deploy", report)
        return report

    print("[deployer] Validation passed. Exporting...")
    exported_path = export_workflow(workflow, filename)
    print(f"[deployer] Exported: {exported_path}")

    # Optional n8n push
    n8n_result = push_to_n8n(workflow, dry_run=dry_run)
    print(f"[deployer] n8n push: {n8n_result['details']}")

    report = {
        "status": "SUCCESS",
        "validation_issues": [],
        "exported_path": str(exported_path),
        "n8n_push": n8n_result,
        "workflow_name": workflow.get("name", "unknown"),
        "node_count": len(workflow.get("nodes", [])),
        "fixes_from_fixer": fix_report.get("fixes_applied", 0),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    report_md = render_deploy_report(report, fix_report)
    write_report("deploy", report_md)
    write_json("deploy", report)

    return report


def render_deploy_report(report: dict, fix_report: dict) -> str:
    status_emoji = "PASS" if report["status"] == "SUCCESS" else "FAIL"
    lines = [
        f"# Deploy Report [{status_emoji}]",
        f"**Status:** {report['status']}",
        f"**Workflow:** {report.get('workflow_name', '?')}",
        f"**Nodes:** {report.get('node_count', '?')}",
        f"**Fixes applied:** {fix_report.get('fixes_applied', 0)}",
        "",
    ]

    if report["exported_path"]:
        lines.append(f"**Exported to:** `{report['exported_path']}`")

    lines += [
        "",
        "## n8n Cloud Push",
        f"Pushed: {report['n8n_push'].get('pushed', False)}",
        f"Details: {report['n8n_push'].get('details', 'N/A')}",
    ]

    if report["validation_issues"]:
        lines += ["", "## Validation Issues"]
        for issue in report["validation_issues"]:
            lines.append(f"- {issue}")

    if fix_report.get("fixes"):
        lines += ["", "## Applied Fixes (from Fixer)"]
        for fix in fix_report["fixes"]:
            lines.append(f"- [{fix['severity']}] {fix['node']}: {fix['detail']}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Deployer Agent — export and push workflow")
    parser.add_argument("--workflow", required=True, help="Path to fixed workflow JSON")
    parser.add_argument("--fix-report", required=True, help="Path to fix report JSON")
    parser.add_argument("--filename", help="Output filename (default: auto from workflow name)")
    parser.add_argument("--push", action="store_true", help="Push to n8n Cloud (requires env vars)")
    args = parser.parse_args()

    workflow = json.loads(Path(args.workflow).read_text(encoding="utf-8"))
    fix_report = json.loads(Path(args.fix_report).read_text(encoding="utf-8"))

    result = deploy_workflow(workflow, fix_report,
                             filename=args.filename,
                             dry_run=not args.push)

    print(f"\n[deployer] Done. Status: {result['status']}")
    sys.exit(0 if result["status"] == "SUCCESS" else 1)


if __name__ == "__main__":
    main()
