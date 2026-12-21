#!/usr/bin/env python3
"""Verify reused declaration probes against measured inputs without network calls."""
import argparse
import hashlib
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def declarations(request):
    return request["config"]["tools"][0]["function_declarations"]


def mapping(items):
    result = {x["name"]: x for x in items}
    assert len(result) == len(items), "Duplicate tool name"
    return result


def validate(evidence, original=None):
    output = {
        "classification": "original no-execution calibration reused by corrected result-projection suite",
        "source_commit": "68ebf3fb9d39056e071c192f1c99fe4d36aba273",
        "method": "SHA-256 of sorted-key compact UTF-8 JSON mapping tool name to full declaration (name, description, parameters_json_schema); order is checked separately",
        "new_provider_calls": 0,
        "scope": "Matching declarations, request configuration and observed first-input counts corroborate reuse for these runs; this is not a universal tokenizer guarantee.",
        "arms": {},
    }
    for arm, count in (("custom_rest_tools", 4), ("mcp_issues", 11), ("mcp_all", 156)):
        probe_path = evidence / "initial-overhead" / arm / "001-model-request.json"
        probe = read(probe_path)
        items = declarations(probe)
        expected = digest(mapping(items))
        assert len(items) == count
        row = {"tools": count, "calibration_request": str(probe_path.relative_to(evidence)),
               "calibration_request_file_sha256": hashlib.sha256(probe_path.read_bytes()).hexdigest(),
               "canonical_declaration_sha256": expected, "runs": []}
        for run in sorted((evidence / "runs").glob("*-" + arm)):
            request_path = sorted(run.glob("*-model-request.json"))[0]
            response_path = sorted(run.glob("*-model-response.json"))[0]
            request, response = read(request_path), read(response_path)["response"]
            saved = read(run / "gemini-declarations.json")
            actual = declarations(request)
            entry = {"run": run.name, "tools": len(actual),
                     "canonical_declaration_sha256": digest(mapping(actual)),
                     "matches_calibration_mapping": digest(mapping(actual)) == expected,
                     "matches_calibration_order": actual == items,
                     "saved_declarations_match_actual_request": saved == actual,
                     "first_response_prompt_tokens": response["usage_metadata"]["prompt_token_count"],
                     "returned_model_version": response["model_version"]}
            if original:
                old_run = original / "runs" / run.name
                old_request = read(sorted(old_run.glob("*-model-request.json"))[0])
                old_response_path = sorted(old_run.glob("*-model-response.json"))[0]
                old_response = read(old_response_path)["response"]
                entry.update({
                    "original_first_response_prompt_tokens": old_response["usage_metadata"]["prompt_token_count"],
                    "original_first_response_file_sha256": hashlib.sha256(old_response_path.read_bytes()).hexdigest(),
                    "first_input_counts_match_original": response["usage_metadata"]["prompt_token_count"] == old_response["usage_metadata"]["prompt_token_count"],
                    "first_request_matches_original": request == old_request,
                    "returned_model_matches_original": response["model_version"] == old_response["model_version"],
                })
            assert entry["matches_calibration_mapping"] and entry["matches_calibration_order"]
            assert entry["saved_declarations_match_actual_request"]
            assert entry["returned_model_version"] == probe["model"] == "gemini-4-neon"
            if original:
                assert entry["first_input_counts_match_original"] and entry["first_request_matches_original"] and entry["returned_model_matches_original"]
            row["runs"].append(entry)
        assert len(row["runs"]) == 5
        output["arms"][arm] = row
    output["passed"] = True
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--original-evidence", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    report = validate(args.evidence, args.original_evidence)
    if args.write:
        (args.evidence / "calibration-reuse-validation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
