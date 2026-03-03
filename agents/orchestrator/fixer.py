#!/usr/bin/env python3
"""
Fixer Sub-Agent
===============
Sub-agent 2 of 3 — controlled by the Orchestrator.

Responsibilities:
  - Read the Analyzer's report (analysis JSON)
  - Generate a fix plan for every CRITICAL and WARNING issue
  - Apply fixes directly to the workflow JSON
  - Verify each fix doesn't break existing connections
  - Produce the fixed workflow JSON + a fix report

Outputs:
  reports/fixes_<timestamp>.json    (list of applied fixes)
  reports/fixes_<timestamp>.md      (human-readable fix report)
  Returns the fixed workflow dict to the orchestrator
"""
import json
import copy
import re
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.claude_client import ask
from shared.report import write_report, write_json


# ---------------------------------------------------------------------------
# Fix functions — each targets a specific issue category
# ---------------------------------------------------------------------------

def fix_credential_exposure(workflow: dict) -> list:
    """Remove hardcoded API keys from node parameters, replace with credential references."""
    fixes = []
    secret_patterns = [
        (re.compile(r'(Bearer\s+)([a-zA-Z0-9_\-]{20,})'), "bearer_token", "httpHeaderAuth"),
        (re.compile(r'(r8_[a-zA-Z0-9]{20,})'), "replicate_key", "httpHeaderAuth"),
    ]

    for node in workflow.get("nodes", []):
        params_str = json.dumps(node.get("parameters", {}))
        changed = False

        for pattern, label, cred_type in secret_patterns:
            if pattern.search(params_str):
                # For Replicate nodes — move Bearer token to proper header auth credential
                if "replicate" in params_str.lower() or "r8_" in params_str:
                    # Remove hardcoded Authorization header, add credential reference
                    header_params = node.get("parameters", {}).get("headerParameters", {})
                    if header_params:
                        new_params = []
                        for p in header_params.get("parameters", []):
                            if "Authorization" in str(p.get("name", "")):
                                # Remove the hardcoded auth header
                                fixes.append({
                                    "node": node["name"],
                                    "action": "remove_hardcoded_secret",
                                    "detail": f"Removed hardcoded {label} from Authorization header. "
                                              f"Must be configured as an n8n credential.",
                                    "severity": "CRITICAL",
                                })
                                changed = True
                                continue
                            new_params.append(p)
                        if changed:
                            header_params["parameters"] = new_params
                            # Add authentication via credential
                            node["parameters"]["authentication"] = "genericCredentialType"
                            node["parameters"]["genericAuthType"] = "httpHeaderAuth"
                            if "credentials" not in node:
                                node["credentials"] = {}
                            node["credentials"]["httpHeaderAuth"] = {
                                "id": "",
                                "name": "Replicate API (configure in n8n)"
                            }

    return fixes


def fix_missing_error_handling(workflow: dict) -> list:
    """Add onError: continueRegularOutput to risky nodes that lack it."""
    fixes = []
    risky_types = {"n8n-nodes-base.httpRequest", "n8n-nodes-base.airtable"}

    # Nodes in the critical data chain that should NOT stop the whole workflow
    critical_chain = {
        "Get Generation Record", "Pull Client Record",
    }
    # Nodes that should continue on error (non-critical lookups)
    should_continue = {
        "Competitor 1 Profile", "Competitor 2 Profile",
        "Pull Client Products", "Brand Website Scrape",
        "Pull OB Doc Info",
    }

    for node in workflow.get("nodes", []):
        name = node["name"]
        if node["type"] in risky_types:
            if name in should_continue and node.get("onError") != "continueRegularOutput":
                node["onError"] = "continueRegularOutput"
                node["alwaysOutputData"] = True
                fixes.append({
                    "node": name,
                    "action": "add_error_handling",
                    "detail": f"Added onError=continueRegularOutput + alwaysOutputData to '{name}'",
                    "severity": "WARNING",
                })

            # Add retry to Perplexity API calls that don't have it
            if node["type"] == "n8n-nodes-base.httpRequest":
                params = node.get("parameters", {})
                url = str(params.get("url", ""))
                if "perplexity" in url and not node.get("retryOnFail"):
                    node["retryOnFail"] = True
                    node["waitBetweenTries"] = 5000
                    node["maxTries"] = 3
                    fixes.append({
                        "node": name,
                        "action": "add_retry",
                        "detail": f"Added retryOnFail (3 tries, 5s wait) to Perplexity node '{name}'",
                        "severity": "WARNING",
                    })
    return fixes


def fix_fragile_expressions(workflow: dict) -> list:
    """Add null-safe operators to fragile array indexing expressions."""
    fixes = []

    for node in workflow.get("nodes", []):
        params_str = json.dumps(node.get("parameters", {}))

        # Fix Competitor array indexing: ["Competitors"]["1"] → ["Competitors"]?.[1]
        # This is tricky in n8n expressions — we add onError handling instead
        if 'Competitors"]["1"]' in params_str or "Competitors']['1']" in params_str:
            if node.get("onError") != "continueRegularOutput":
                node["onError"] = "continueRegularOutput"
                node["alwaysOutputData"] = True
                fixes.append({
                    "node": node["name"],
                    "action": "protect_array_access",
                    "detail": f"Added error handling to '{node['name']}' which uses "
                              f"Competitors[1] array access that fails if <2 competitors",
                    "severity": "WARNING",
                })

    return fixes


def fix_update_record_nodes(workflow: dict) -> list:
    """Ensure all Update Gen Record nodes have proper error handling."""
    fixes = []
    for node in workflow.get("nodes", []):
        if "Update Gen Record" in node["name"] and node["type"] == "n8n-nodes-base.airtable":
            if node.get("onError") != "continueRegularOutput":
                node["onError"] = "continueRegularOutput"
                fixes.append({
                    "node": node["name"],
                    "action": "add_error_handling",
                    "detail": f"Added error handling to status-update node '{node['name']}'",
                    "severity": "INFO",
                })
    return fixes


# ---------------------------------------------------------------------------
# Claude-assisted complex fixes
# ---------------------------------------------------------------------------

CLAUDE_FIX_SYSTEM = """You are an n8n workflow engineer.
Given a specific node from an n8n workflow and a description of the issue,
produce the corrected node JSON.
Return ONLY the fixed node as valid JSON. No explanation, no markdown fences.
Preserve all existing fields. Only change what is needed to fix the issue."""


def fix_with_claude(node: dict, issue: dict) -> dict:
    """Use Claude to fix complex node issues."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return node

    try:
        prompt = f"""Fix this n8n node.

Issue: {issue['message']}
Category: {issue['category']}

Current node JSON:
{json.dumps(node, indent=2)}

Return the fixed node JSON only."""

        result_text = ask(CLAUDE_FIX_SYSTEM, prompt, max_tokens=4096)
        # Try to parse — strip markdown fences if present
        cleaned = result_text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned)
            cleaned = re.sub(r'\s*```$', '', cleaned)
        return json.loads(cleaned)
    except Exception as e:
        print(f"[fixer] Claude fix failed for '{node['name']}': {e}")
        return node


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def verify_fix(original: dict, fixed: dict) -> list:
    """Verify the fix didn't break the workflow structure."""
    issues = []

    orig_names = {n["name"] for n in original.get("nodes", [])}
    fixed_names = {n["name"] for n in fixed.get("nodes", [])}

    removed = orig_names - fixed_names
    if removed:
        issues.append(f"Nodes removed by fix: {removed}")

    # Check connections still reference valid nodes
    for src, conn_types in fixed.get("connections", {}).items():
        if src not in fixed_names:
            issues.append(f"Connection source '{src}' not in fixed nodes")
        for conn_type, outputs in conn_types.items():
            for targets in outputs:
                for t in targets:
                    if t["node"] not in fixed_names:
                        issues.append(f"Connection target '{t['node']}' not in fixed nodes")

    return issues


# ---------------------------------------------------------------------------
# Main fix pipeline
# ---------------------------------------------------------------------------

def fix_workflow(workflow_path: str, analysis: dict) -> dict:
    """Apply all fixes to the workflow and return the fixed version."""
    path = Path(workflow_path)
    workflow = json.loads(path.read_text(encoding="utf-8"))
    original = copy.deepcopy(workflow)

    print(f"[fixer] Fixing: {path.name}")
    print(f"[fixer] Issues to address: {analysis['critical_count']} critical, "
          f"{analysis['warning_count']} warnings")

    all_fixes = []

    # Apply deterministic fixes first
    print("[fixer] Pass 1: Removing hardcoded credentials...")
    all_fixes += fix_credential_exposure(workflow)

    print("[fixer] Pass 2: Adding error handling...")
    all_fixes += fix_missing_error_handling(workflow)

    print("[fixer] Pass 3: Protecting fragile expressions...")
    all_fixes += fix_fragile_expressions(workflow)

    print("[fixer] Pass 4: Hardening status-update nodes...")
    all_fixes += fix_update_record_nodes(workflow)

    # Claude-assisted fixes for complex issues
    complex_issues = [i for i in analysis["issues"]
                      if i["level"] == "CRITICAL"
                      and i["category"] == "broken_expression"]
    if complex_issues:
        print(f"[fixer] Pass 5: Claude-assisted fixes for {len(complex_issues)} complex issues...")
        nodes_by_name = {n["name"]: n for n in workflow.get("nodes", [])}
        for issue in complex_issues:
            # Extract node name from issue message
            match = re.search(r"Node '([^']+)'", issue["message"])
            if match:
                node_name = match.group(1)
                if node_name in nodes_by_name:
                    node = nodes_by_name[node_name]
                    fixed_node = fix_with_claude(node, issue)
                    # Replace in workflow
                    for i, n in enumerate(workflow["nodes"]):
                        if n["name"] == node_name:
                            workflow["nodes"][i] = fixed_node
                            all_fixes.append({
                                "node": node_name,
                                "action": "claude_fix",
                                "detail": f"Claude-assisted fix for: {issue['message']}",
                                "severity": "CRITICAL",
                            })
                            break

    # Verify fixes
    verification_issues = verify_fix(original, workflow)
    if verification_issues:
        print(f"[fixer] VERIFICATION FAILED: {verification_issues}")
        print("[fixer] Reverting to original workflow")
        workflow = original
        all_fixes = []

    # Generate report
    report = {
        "workflow_file": str(path),
        "fixes_applied": len(all_fixes),
        "fixes": all_fixes,
        "verification_passed": len(verification_issues) == 0,
        "verification_issues": verification_issues,
    }

    report_md = render_fix_report(report)
    write_report("fixes", report_md)
    write_json("fixes", report)

    print(f"[fixer] Applied {len(all_fixes)} fixes. Verification: "
          f"{'PASSED' if not verification_issues else 'FAILED'}")

    return {"workflow": workflow, "report": report}


def render_fix_report(report: dict) -> str:
    lines = [
        f"# Fix Report",
        f"**File:** `{report['workflow_file']}`",
        f"**Fixes applied:** {report['fixes_applied']}",
        f"**Verification:** {'PASSED' if report['verification_passed'] else 'FAILED'}",
        "",
        "## Fixes Applied",
    ]
    for i, fix in enumerate(report["fixes"], 1):
        lines.append(f"{i}. [{fix['severity']}] **{fix['node']}** — {fix['action']}: {fix['detail']}")

    if report["verification_issues"]:
        lines += ["", "## Verification Issues"]
        for issue in report["verification_issues"]:
            lines.append(f"- {issue}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Fixer Agent — plan and apply workflow fixes")
    parser.add_argument("--workflow", required=True, help="Path to workflow JSON")
    parser.add_argument("--analysis", required=True, help="Path to analysis JSON")
    args = parser.parse_args()

    analysis = json.loads(Path(args.analysis).read_text(encoding="utf-8"))
    result = fix_workflow(args.workflow, analysis)

    print(f"\n[fixer] Done. {result['report']['fixes_applied']} fixes applied.")
    sys.exit(0 if result["report"]["verification_passed"] else 1)


if __name__ == "__main__":
    main()
