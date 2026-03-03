#!/usr/bin/env python3
"""
Orchestrator Agent — Main Controller
=====================================
The main agent that coordinates the 3 sub-agents in sequence:

  1. ANALYZER  — Parse workflow, map node graph, find issues
  2. FIXER     — Plan fixes, apply them, verify integrity
  3. DEPLOYER  — Validate, export to workflows/, optionally push to n8n Cloud

Pipeline:  Analyze → Fix(Plan+Verify) → Deploy(Execute)

Usage:
    # Full pipeline on the market research workflow
    python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json

    # Dry run (no push to n8n Cloud)
    python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json --dry-run

    # Skip Claude AI (offline mode — structural checks only)
    python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json --no-claude

    # Push to n8n Cloud after fixing
    python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json --push

Outputs:
    reports/analysis_<ts>.md + .json   (from Analyzer)
    reports/fixes_<ts>.md + .json      (from Fixer)
    reports/deploy_<ts>.md + .json     (from Deployer)
    reports/orchestrator_<ts>.md       (full pipeline summary)
    workflows/<name>.json              (fixed workflow)
"""
import argparse
import json
import sys
import os
import time
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from shared.report import write_report, write_json, github_summary

# Sub-agents
from orchestrator.analyzer import analyze_workflow
from orchestrator.fixer import fix_workflow
from orchestrator.deployer import deploy_workflow


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def run_pipeline(workflow_path: str, use_claude: bool = True,
                 push: bool = False, dry_run: bool = True) -> dict:
    """
    Run the full Analyze → Fix → Deploy pipeline.

    Returns a summary dict with results from all 3 stages.
    """
    start_time = time.time()
    pipeline = {
        "workflow_path": workflow_path,
        "stages": {},
        "status": "RUNNING",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }

    # -----------------------------------------------------------------------
    # STAGE 1: ANALYZE
    # -----------------------------------------------------------------------
    print("=" * 60)
    print("  STAGE 1/3: ANALYZER")
    print("=" * 60)

    try:
        analysis = analyze_workflow(workflow_path, use_claude=use_claude)
        pipeline["stages"]["analyze"] = {
            "status": "OK",
            "critical": analysis["critical_count"],
            "warnings": analysis["warning_count"],
            "node_count": analysis["node_count"],
        }
        print(f"\n  >> Analyzer: {analysis['critical_count']} critical, "
              f"{analysis['warning_count']} warnings\n")
    except Exception as e:
        pipeline["stages"]["analyze"] = {"status": "ERROR", "error": str(e)}
        pipeline["status"] = "FAILED_AT_ANALYZE"
        print(f"\n  >> Analyzer FAILED: {e}\n")
        _write_summary(pipeline, start_time)
        return pipeline

    # If no issues found, skip to deploy
    if analysis["critical_count"] == 0 and analysis["warning_count"] == 0:
        print("  >> No issues found. Skipping Fixer, going straight to Deploy.\n")
        workflow = json.loads(Path(workflow_path).read_text(encoding="utf-8"))
        fix_report = {"fixes_applied": 0, "fixes": [], "verification_passed": True}
        pipeline["stages"]["fix"] = {"status": "SKIPPED", "reason": "No issues found"}
    else:
        # -------------------------------------------------------------------
        # STAGE 2: FIX (Plan + Verify)
        # -------------------------------------------------------------------
        print("=" * 60)
        print("  STAGE 2/3: FIXER (Plan + Verify)")
        print("=" * 60)

        try:
            fix_result = fix_workflow(workflow_path, analysis)
            workflow = fix_result["workflow"]
            fix_report = fix_result["report"]

            pipeline["stages"]["fix"] = {
                "status": "OK" if fix_report["verification_passed"] else "VERIFY_FAILED",
                "fixes_applied": fix_report["fixes_applied"],
                "verification_passed": fix_report["verification_passed"],
            }
            print(f"\n  >> Fixer: {fix_report['fixes_applied']} fixes applied, "
                  f"verification {'PASSED' if fix_report['verification_passed'] else 'FAILED'}\n")

            if not fix_report["verification_passed"]:
                pipeline["status"] = "FAILED_AT_FIX_VERIFY"
                _write_summary(pipeline, start_time)
                return pipeline

        except Exception as e:
            pipeline["stages"]["fix"] = {"status": "ERROR", "error": str(e)}
            pipeline["status"] = "FAILED_AT_FIX"
            print(f"\n  >> Fixer FAILED: {e}\n")
            _write_summary(pipeline, start_time)
            return pipeline

    # -----------------------------------------------------------------------
    # STAGE 3: DEPLOY (Execute + Export)
    # -----------------------------------------------------------------------
    print("=" * 60)
    print("  STAGE 3/3: DEPLOYER (Execute + Export)")
    print("=" * 60)

    try:
        deploy_result = deploy_workflow(
            workflow, fix_report,
            filename="market_research_generator.json",
            dry_run=(dry_run and not push),
        )
        pipeline["stages"]["deploy"] = {
            "status": deploy_result["status"],
            "exported_path": deploy_result.get("exported_path"),
            "n8n_pushed": deploy_result.get("n8n_push", {}).get("pushed", False),
        }
        print(f"\n  >> Deployer: {deploy_result['status']}")
        if deploy_result.get("exported_path"):
            print(f"  >> Exported: {deploy_result['exported_path']}")
        print()

    except Exception as e:
        pipeline["stages"]["deploy"] = {"status": "ERROR", "error": str(e)}
        pipeline["status"] = "FAILED_AT_DEPLOY"
        print(f"\n  >> Deployer FAILED: {e}\n")
        _write_summary(pipeline, start_time)
        return pipeline

    # -----------------------------------------------------------------------
    # DONE
    # -----------------------------------------------------------------------
    pipeline["status"] = "SUCCESS"
    _write_summary(pipeline, start_time)
    return pipeline


def _write_summary(pipeline: dict, start_time: float):
    """Write the orchestrator summary report."""
    elapsed = time.time() - start_time
    pipeline["elapsed_seconds"] = round(elapsed, 1)
    pipeline["finished_at"] = datetime.now(timezone.utc).isoformat()

    summary_md = render_summary(pipeline)
    write_report("orchestrator", summary_md)
    write_json("orchestrator", pipeline)
    github_summary(summary_md)


def render_summary(pipeline: dict) -> str:
    status_map = {
        "SUCCESS": "PASS",
        "FAILED_AT_ANALYZE": "FAIL @ Analyze",
        "FAILED_AT_FIX": "FAIL @ Fix",
        "FAILED_AT_FIX_VERIFY": "FAIL @ Fix Verify",
        "FAILED_AT_DEPLOY": "FAIL @ Deploy",
    }
    status_label = status_map.get(pipeline["status"], pipeline["status"])

    lines = [
        f"# Orchestrator Pipeline Report [{status_label}]",
        "",
        f"**Workflow:** `{pipeline['workflow_path']}`",
        f"**Status:** {pipeline['status']}",
        f"**Duration:** {pipeline.get('elapsed_seconds', '?')}s",
        f"**Started:** {pipeline.get('started_at', '?')}",
        "",
        "## Pipeline Stages",
        "",
        "| Stage | Status | Details |",
        "|-------|--------|---------|",
    ]

    for stage_name in ["analyze", "fix", "deploy"]:
        stage = pipeline["stages"].get(stage_name, {})
        status = stage.get("status", "NOT_RUN")
        details = []

        if stage_name == "analyze":
            if "critical" in stage:
                details.append(f"{stage['critical']} critical, {stage['warnings']} warnings")
            if "node_count" in stage:
                details.append(f"{stage['node_count']} nodes")

        elif stage_name == "fix":
            if "fixes_applied" in stage:
                details.append(f"{stage['fixes_applied']} fixes")
            if "verification_passed" in stage:
                details.append(f"verify={'PASS' if stage['verification_passed'] else 'FAIL'}")
            if stage.get("reason"):
                details.append(stage["reason"])

        elif stage_name == "deploy":
            if stage.get("exported_path"):
                details.append(f"exported: `{stage['exported_path']}`")
            if "n8n_pushed" in stage:
                details.append(f"n8n push: {'yes' if stage['n8n_pushed'] else 'no'}")

        if "error" in stage:
            details.append(f"error: {stage['error']}")

        detail_str = " | ".join(details) if details else "-"
        agent_label = {"analyze": "Analyzer", "fix": "Fixer", "deploy": "Deployer"}[stage_name]
        lines.append(f"| {agent_label} | {status} | {detail_str} |")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Orchestrator — run Analyze → Fix → Deploy pipeline on n8n workflows",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Analyze + fix + export (default, no n8n push)
  python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json

  # Full pipeline with n8n Cloud push
  python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json --push

  # Offline mode (no Claude AI calls)
  python agents/orchestrator/agent.py --workflow workflows/market_research_generator.json --no-claude
        """
    )
    parser.add_argument("--workflow", required=True,
                        help="Path to the n8n workflow JSON file")
    parser.add_argument("--push", action="store_true",
                        help="Push fixed workflow to n8n Cloud (requires N8N_URL + N8N_API_KEY)")
    parser.add_argument("--dry-run", action="store_true", default=True,
                        help="Don't push to n8n Cloud (default)")
    parser.add_argument("--no-claude", action="store_true",
                        help="Skip Claude AI analysis (structural checks only)")
    args = parser.parse_args()

    print()
    print("=" * 60)
    print("  n8n WORKFLOW ORCHESTRATOR")
    print("  Analyze -> Fix(Plan+Verify) -> Deploy(Execute)")
    print("=" * 60)
    print(f"  Workflow: {args.workflow}")
    print(f"  Claude AI: {'OFF' if args.no_claude else 'ON'}")
    print(f"  n8n Push: {'ON' if args.push else 'OFF (dry-run)'}")
    print("=" * 60)
    print()

    result = run_pipeline(
        workflow_path=args.workflow,
        use_claude=not args.no_claude,
        push=args.push,
        dry_run=not args.push,
    )

    print("=" * 60)
    print(f"  PIPELINE COMPLETE: {result['status']}")
    print(f"  Duration: {result.get('elapsed_seconds', '?')}s")
    for stage_name in ["analyze", "fix", "deploy"]:
        stage = result["stages"].get(stage_name, {})
        print(f"    {stage_name}: {stage.get('status', 'NOT_RUN')}")
    print("=" * 60)

    sys.exit(0 if result["status"] == "SUCCESS" else 1)


if __name__ == "__main__":
    main()
