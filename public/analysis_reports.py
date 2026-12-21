#!/usr/bin/env python3
"""Derive article metrics and scoped source counts without network or AEO."""
import argparse
import ast
import json
from pathlib import Path
import statistics


def distribution(values):
    return {"n": len(values), "median": statistics.median(values), "min": min(values), "max": max(values)} if values else None


def article_metrics(evidence):
    runs = [json.loads(x.read_text()) for x in sorted((evidence / "runs").glob("*/result.json"))]
    output = {"scope": "per completed run; success denominator includes every measured run; pilots excluded",
              "cached_input": "subset of prompt tokens, already included in total; not added again",
              "timing": "task and discovery-plus-task; provider caches may be warm", "arms": {}}
    for arm in ("deterministic_rest", "custom_rest_tools", "mcp_all", "mcp_issues"):
        entries = [x for x in runs if x["arm"] == arm]
        completed = [x for x in entries if x["success"]]
        row = {"measured_runs": len(entries), "completed_runs": len(completed),
               "strict_successes": sum(x["strict_instruction_success"] for x in entries),
               "tool_errors": sum(x["tool_error_count"] for x in entries),
               "guard_violations": sum(x["guard_violation_count"] for x in entries), "usage": {}}
        for key in ("task_seconds", "total_with_discovery_seconds", "discovery_seconds", "model_turns", "tool_calls",
                    "github_http_calls_including_discovery"):
            row[key] = distribution([x[key] for x in completed if key in x])
        for key in ("total_token_count", "prompt_token_count", "candidates_token_count", "thoughts_token_count", "cached_content_token_count"):
            values = [x["usage"][key] for x in completed if key in x["usage"]]
            if arm == "deterministic_rest":
                values = [0] * len(completed)  # No model requests, not missing provider telemetry.
            row["usage"][key] = distribution(values)
        row["usage"]["prompt_minus_cached_input"] = distribution([
            x["usage"]["prompt_token_count"] - x["usage"]["cached_content_token_count"]
            for x in completed if "prompt_token_count" in x["usage"] and "cached_content_token_count" in x["usage"]])
        output["arms"][arm] = row
    return output


def loc(source):
    groups = {
        "deterministic_task_including_extraction": {"fixture.py": ["summary", "deterministic"]},
        "custom_tool_schemas_and_adapter": {"adapters.py": ["custom_catalogue", "CustomREST"]},
        "mcp_tool_adapter": {"adapters.py": ["project_mcp_result", "HostedMCP"]},
        "rest_client_shared_by_direct_and_custom": {"transport.py": ["REST"]},
        "mcp_protocol_client": {"transport.py": ["MCP"]},
        "common_http_auth_header_redaction_and_id_validation": {"transport.py": ["HTTP", "github_token", "safe_headers", "issue_number"]},
        "common_agent_schema_projection": {"provider.py": ["clean_schema", "declarations"]},
        "fixture_scope_guard_excluded_from_integration_totals": {"adapters.py": ["Guard"]},
    }
    result = {"metric": "physical nonblank, non-comment lines within named AST regions; docstrings included",
              "correction_to_original": "The original integration-loc omitted deterministic summary extraction; this supplement includes it without changing the executed source or original report.",
              "limits": "Describes this handwritten harness, not SDK-based implementation effort. Shared model loop, recorder, fixture setup/reset/oracle and reporting excluded; imports/module constants excluded. Common infrastructure is separately itemized, not silently assigned to one path.",
              "groups": {}}
    for group, files in groups.items():
        regions = []
        for filename, names in files.items():
            lines = (source / filename).read_text().splitlines()
            nodes = {x.name: x for x in ast.parse("\n".join(lines)).body if isinstance(x, (ast.FunctionDef, ast.ClassDef))}
            for name in names:
                node = nodes[name]
                count = sum(bool(x.strip()) and not x.lstrip().startswith("#") for x in lines[node.lineno-1:node.end_lineno])
                regions.append({"file": filename, "symbol": name, "start_line": node.lineno, "end_line": node.end_lineno, "lines": count})
        result["groups"][group] = {"lines": sum(x["lines"] for x in regions), "regions": regions}
    n = {key: value["lines"] for key, value in result["groups"].items()}
    result["task_plus_selected_protocol_client"] = {
        "deterministic_rest": n["deterministic_task_including_extraction"] + n["rest_client_shared_by_direct_and_custom"],
        "custom_rest_tools": n["custom_tool_schemas_and_adapter"] + n["rest_client_shared_by_direct_and_custom"],
        "hosted_mcp": n["mcp_tool_adapter"] + n["mcp_protocol_client"]}
    result["shared_dependencies_not_in_those_subtotals"] = {
        "all_paths_http_auth_redaction_id_validation": n["common_http_auth_header_redaction_and_id_validation"],
        "both_model_paths_schema_projection": n["common_agent_schema_projection"]}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    reports = {"article-metrics.json": article_metrics(args.evidence), "integration-loc-inclusive.json": loc(args.source)}
    if args.write:
        for name, report in reports.items():
            (args.evidence / name).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()
