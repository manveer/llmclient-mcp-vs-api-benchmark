#!/usr/bin/env python3
"""Recompute the published aggregate report offline using only Python's stdlib."""
import argparse
import json
import statistics
from pathlib import Path


def report(evidence):
    results = [json.loads(x.read_text()) for x in sorted((evidence / "runs").glob("*/result.json"))]
    output = {}
    for arm in ("deterministic_rest", "custom_rest_tools", "mcp_all", "mcp_issues"):
        entries = [x for x in results if x["arm"] == arm]
        if not entries:
            continue
        row = {"runs": len(entries), "successes": sum(bool(x["success"]) for x in entries),
               "strict_instruction_successes": sum(bool(x["strict_instruction_success"]) for x in entries),
               "verified_final_state_completions": sum(x["remote_final_state_complete"] is True for x in entries),
               "verification_unknown": sum(x["verification_status"] == "unknown" for x in entries),
               "usage_incomplete_runs": sum(not x["usage_complete"] for x in entries)}
        for key in ("task_seconds", "total_with_discovery_seconds", "discovery_seconds", "model_turns",
                    "model_request_attempts", "failed_model_attempts", "tool_calls", "tool_error_count", "guard_violation_count"):
            values = [x[key] for x in entries if key in x]
            row[key] = {"median": statistics.median(values), "min": min(values), "max": max(values)} if values else None
        row["usage_totals"] = {key: sum(x["usage"].get(key, 0) for x in entries)
                               for key in set().union(*(x["usage"] for x in entries))}
        output[arm] = row
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.evidence), indent=2, sort_keys=True))
