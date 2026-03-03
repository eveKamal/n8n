#!/usr/bin/env python3
"""
Analyzer Sub-Agent
==================
Sub-agent 1 of 3 — controlled by the Orchestrator.

Responsibilities:
  - Load and parse the n8n workflow JSON
  - Map the full node graph (nodes + connections)
  - Identify broken references, missing fields, error-prone patterns
  - Check Airtable data chain integrity (Webhook → all Airtable GETs)
  - Produce a structured analysis report consumed by the Fixer agent

Outputs:
  reports/analysis_<timestamp>.json   (machine-readable findings)
  reports/analysis_<timestamp>.md     (human-readable report)
"""
import json
import sys
import os
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.claude_client import ask
from shared.report import write_report, write_json


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

def build_node_graph(workflow: dict) -> dict:
    """Build adjacency list + node lookup from workflow JSON."""
    nodes_by_name = {}
    for node in workflow.get("nodes", []):
        nodes_by_name[node["name"]] = {
            "id": node.get("id"),
            "name": node["name"],
            "type": node["type"],
            "position": node.get("position"),
            "parameters": node.get("parameters", {}),
            "credentials": node.get("credentials"),
            "onError": node.get("onError"),
            "retryOnFail": node.get("retryOnFail", False),
            "alwaysOutputData": node.get("alwaysOutputData", False),
        }

    edges = []
    adjacency = {}
    reverse_adj = {}
    for src_name, conn_types in workflow.get("connections", {}).items():
        for conn_type, outputs in conn_types.items():
            for output_idx, targets in enumerate(outputs):
                for target in targets:
                    tgt_name = target["node"]
                    edge = {
                        "source": src_name,
                        "target": tgt_name,
                        "type": conn_type,
                        "output_index": output_idx,
                        "target_input": target.get("index", 0),
                    }
                    edges.append(edge)
                    adjacency.setdefault(src_name, []).append(tgt_name)
                    reverse_adj.setdefault(tgt_name, []).append(src_name)

    return {
        "nodes": nodes_by_name,
        "edges": edges,
        "adjacency": adjacency,
        "reverse_adjacency": reverse_adj,
    }


# ---------------------------------------------------------------------------
# Structural checks
# ---------------------------------------------------------------------------

def check_dangling_references(graph: dict) -> list:
    """Find connections that reference non-existent nodes."""
    issues = []
    node_names = set(graph["nodes"].keys())
    for edge in graph["edges"]:
        if edge["source"] not in node_names:
            issues.append({
                "level": "CRITICAL",
                "category": "dangling_ref",
                "message": f"Connection source '{edge['source']}' does not exist as a node",
            })
        if edge["target"] not in node_names:
            issues.append({
                "level": "CRITICAL",
                "category": "dangling_ref",
                "message": f"Connection target '{edge['target']}' does not exist as a node",
            })
    return issues


def check_orphan_nodes(graph: dict) -> list:
    """Find nodes with no inbound or outbound connections (except triggers)."""
    issues = []
    trigger_types = {"n8n-nodes-base.webhook", "n8n-nodes-base.scheduleTrigger",
                     "n8n-nodes-base.emailTrigger"}
    # Nodes that are tools/models connected via ai_tool/ai_languageModel are not orphans
    ai_connected = set()
    for edge in graph["edges"]:
        if edge["type"] in ("ai_tool", "ai_languageModel"):
            ai_connected.add(edge["source"])

    for name, node in graph["nodes"].items():
        has_inbound = name in graph["reverse_adjacency"]
        has_outbound = name in graph["adjacency"]
        is_trigger = node["type"] in trigger_types
        is_ai_sub = name in ai_connected

        if not has_inbound and not has_outbound and not is_trigger and not is_ai_sub:
            issues.append({
                "level": "WARNING",
                "category": "orphan_node",
                "message": f"Node '{name}' ({node['type']}) has no connections",
            })
    return issues


def check_airtable_chain(graph: dict) -> list:
    """Validate the Airtable data-fetching chain specifically."""
    issues = []
    airtable_nodes = {name: node for name, node in graph["nodes"].items()
                      if "airtable" in node["type"]}

    for name, node in airtable_nodes.items():
        params = node["parameters"]
        # Check for missing base/table
        base = params.get("base", {})
        table = params.get("table", {})
        if not base.get("value"):
            issues.append({
                "level": "CRITICAL",
                "category": "airtable_config",
                "message": f"Airtable node '{name}' has no base ID configured",
            })
        if not table.get("value"):
            issues.append({
                "level": "CRITICAL",
                "category": "airtable_config",
                "message": f"Airtable node '{name}' has no table ID configured",
            })
        # Check credentials
        if not node.get("credentials"):
            issues.append({
                "level": "CRITICAL",
                "category": "missing_credentials",
                "message": f"Airtable node '{name}' has no credentials configured",
            })
        # Check if lookup ID expression could fail
        record_id = params.get("id", "")
        if "Competitors" in str(record_id):
            # These depend on array indexing — fragile
            issues.append({
                "level": "WARNING",
                "category": "fragile_expression",
                "message": f"Airtable node '{name}' uses array indexing on Competitors field — "
                           f"fails if fewer competitors than expected",
            })
    return issues


def check_error_handling(graph: dict) -> list:
    """Check nodes that should have error handling but don't."""
    issues = []
    # HTTP Request and Airtable nodes that hit external APIs should have error handling
    risky_types = {"n8n-nodes-base.httpRequest", "n8n-nodes-base.airtable"}
    for name, node in graph["nodes"].items():
        if node["type"] in risky_types:
            has_error_handling = node.get("onError") == "continueRegularOutput"
            has_retry = node.get("retryOnFail", False)
            if not has_error_handling and not has_retry:
                issues.append({
                    "level": "WARNING",
                    "category": "no_error_handling",
                    "message": f"Node '{name}' ({node['type']}) has no error handling "
                               f"(no onError or retryOnFail)",
                })
    return issues


def check_expression_references(workflow: dict, graph: dict) -> list:
    """Check for expressions referencing nodes that don't exist."""
    issues = []
    node_names = set(graph["nodes"].keys())
    import re
    # Pattern: $node["NodeName"] or $node['NodeName']
    ref_pattern = re.compile(r'\$node\[[\"\']([^\"\']+)[\"\']\]')

    for node in workflow.get("nodes", []):
        params_str = json.dumps(node.get("parameters", {}))
        refs = ref_pattern.findall(params_str)
        for ref in refs:
            if ref not in node_names:
                issues.append({
                    "level": "CRITICAL",
                    "category": "broken_expression",
                    "message": f"Node '{node['name']}' references non-existent node '{ref}' "
                               f"in its expressions",
                })
    return issues


def check_credential_exposure(workflow: dict) -> list:
    """Check for hardcoded API keys or tokens in node parameters."""
    issues = []
    import re
    secret_patterns = [
        (re.compile(r'Bearer\s+[a-zA-Z0-9_\-]{20,}'), "Bearer token"),
        (re.compile(r'sk-[a-zA-Z0-9]{20,}'), "OpenAI-style API key"),
        (re.compile(r'r8_[a-zA-Z0-9]{20,}'), "Replicate API key"),
    ]
    for node in workflow.get("nodes", []):
        params_str = json.dumps(node.get("parameters", {}))
        for pattern, label in secret_patterns:
            if pattern.search(params_str):
                issues.append({
                    "level": "CRITICAL",
                    "category": "credential_exposure",
                    "message": f"Node '{node['name']}' contains a hardcoded {label} "
                               f"in its parameters — must be moved to n8n credentials",
                })
    return issues


# ---------------------------------------------------------------------------
# Data chain tracer
# ---------------------------------------------------------------------------

def trace_data_chain(graph: dict) -> dict:
    """Trace the linear data-fetching chain from Webhook to all Airtable nodes."""
    chain = []
    visited = set()

    def walk(node_name, depth=0):
        if node_name in visited:
            return
        visited.add(node_name)
        node = graph["nodes"].get(node_name)
        if not node:
            return
        chain.append({
            "step": len(chain) + 1,
            "name": node_name,
            "type": node["type"],
            "depth": depth,
        })
        for target in graph["adjacency"].get(node_name, []):
            walk(target, depth + 1)

    # Start from Webhook
    if "Webhook" in graph["nodes"]:
        walk("Webhook")

    return {"chain": chain, "total_steps": len(chain)}


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------

CLAUDE_SYSTEM = """You are an n8n workflow QA expert.
Given a structural analysis of an n8n workflow, produce a concise summary:
1. Overall health assessment (healthy / needs fixes / broken)
2. Critical issues that will cause failures
3. Warnings that may cause intermittent failures
4. The data-fetching chain integrity (Webhook → Airtable → processing)
5. Specific recommendations ordered by priority
Be precise. Reference node names directly."""


def analyze_workflow(workflow_path: str, use_claude: bool = True) -> dict:
    """Run full analysis on a workflow JSON file."""
    path = Path(workflow_path)
    workflow = json.loads(path.read_text(encoding="utf-8"))

    print(f"[analyzer] Loaded: {path.name} ({len(workflow.get('nodes',[]))} nodes)")

    graph = build_node_graph(workflow)
    data_chain = trace_data_chain(graph)

    # Run all checks
    all_issues = []
    all_issues += check_dangling_references(graph)
    all_issues += check_orphan_nodes(graph)
    all_issues += check_airtable_chain(graph)
    all_issues += check_error_handling(graph)
    all_issues += check_expression_references(workflow, graph)
    all_issues += check_credential_exposure(workflow)

    critical = [i for i in all_issues if i["level"] == "CRITICAL"]
    warnings = [i for i in all_issues if i["level"] == "WARNING"]

    print(f"[analyzer] Found {len(critical)} critical, {len(warnings)} warnings")

    # Claude summary (optional — skip if no API key)
    ai_summary = ""
    if use_claude and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            analysis_text = json.dumps({
                "issues": all_issues,
                "data_chain": data_chain,
                "node_count": len(graph["nodes"]),
                "airtable_nodes": [n for n, nd in graph["nodes"].items()
                                   if "airtable" in nd["type"]],
            }, indent=2)
            ai_summary = ask(CLAUDE_SYSTEM, analysis_text, max_tokens=2048)
        except Exception as e:
            ai_summary = f"Claude analysis skipped: {e}"
    else:
        ai_summary = "Claude analysis skipped (no API key or use_claude=False)"

    result = {
        "workflow_file": str(path),
        "workflow_name": workflow.get("name", path.stem),
        "node_count": len(graph["nodes"]),
        "connection_count": len(graph["edges"]),
        "issues": all_issues,
        "critical_count": len(critical),
        "warning_count": len(warnings),
        "data_chain": data_chain,
        "ai_summary": ai_summary,
        "airtable_nodes": [
            {"name": n, "table": nd["parameters"].get("table", {}).get("cachedResultName", "?")}
            for n, nd in graph["nodes"].items() if "airtable" in nd["type"]
        ],
    }

    # Write reports
    report_md = render_analysis_report(result)
    write_report("analysis", report_md)
    write_json("analysis", result)

    return result


def render_analysis_report(result: dict) -> str:
    """Render analysis result as markdown."""
    lines = [
        f"# Workflow Analysis: {result['workflow_name']}",
        f"**File:** `{result['workflow_file']}`",
        f"**Nodes:** {result['node_count']} | **Connections:** {result['connection_count']}",
        f"**Critical:** {result['critical_count']} | **Warnings:** {result['warning_count']}",
        "",
        "## AI Summary",
        result["ai_summary"],
        "",
        "## Airtable Nodes",
    ]
    for at in result["airtable_nodes"]:
        lines.append(f"- `{at['name']}` → table: {at['table']}")

    lines += ["", "## Data Chain (Webhook → Processing)"]
    for step in result["data_chain"]["chain"][:20]:  # cap display
        indent = "  " * step["depth"]
        lines.append(f"{indent}{step['step']}. **{step['name']}** ({step['type']})")

    lines += ["", "## Issues"]
    for issue in result["issues"]:
        emoji = {"CRITICAL": "CRIT", "WARNING": "WARN"}.get(issue["level"], "INFO")
        lines.append(f"- [{emoji}] [{issue['category']}] {issue['message']}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    import argparse
    parser = argparse.ArgumentParser(description="Analyzer Agent — analyze n8n workflow structure")
    parser.add_argument("--workflow", required=True, help="Path to workflow JSON file")
    parser.add_argument("--no-claude", action="store_true", help="Skip Claude AI analysis")
    args = parser.parse_args()

    result = analyze_workflow(args.workflow, use_claude=not args.no_claude)
    print(f"\n[analyzer] Done. {result['critical_count']} critical, {result['warning_count']} warnings")
    sys.exit(1 if result["critical_count"] > 0 else 0)


if __name__ == "__main__":
    main()
