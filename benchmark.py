#!/usr/bin/env python3
"""Controlled GitHub task comparison. No website code or provider client changes."""
import argparse
import ast
import csv
import hashlib
import json
import platform
import statistics
import time
from pathlib import Path

from transport import REPO, HTTP, REST, MCP, Recorder, github_token
from fixture import setup, snapshot, reset, verify, deterministic, prompt
from adapters import custom_catalogue, CustomREST, HostedMCP, Guard
from provider import Gemini, SETTINGS, declarations, safe_error

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence"
MANIFEST = EVIDENCE / "setup" / "fixture-manifest.json"
ARMS = ["deterministic_rest","custom_rest_tools","mcp_all","mcp_issues"]


def read_json(path):
    return json.loads(Path(path).read_text())


def prior_comment_ids():
    ids = set()
    paths = list((EVIDENCE / "runs").glob("*/verification.json")) + list((EVIDENCE / "pilots").glob("**/verification.json"))
    for path in paths:
        ids.update(x["id"] for x in read_json(path).get("created_comments",[]))
    return ids


def measure_one(token, manifest, arm, round_number, model):
    name = f"round-{round_number:02d}-{arm}"
    folder = EVIDENCE / "runs" / name
    if folder.exists():
        raise RuntimeError("Run already exists; evidence must not be overwritten")
    recorder = Recorder(folder)
    setup_http = HTTP(token,Recorder(folder/"outside-timing"))
    rest_setup = REST(setup_http)
    reset(rest_setup,manifest,recorder,prior_comment_ids())
    before = snapshot(rest_setup,manifest)
    recorder.write("before.json",before)
    task_http = HTTP(token,recorder)
    rest = REST(task_http)
    guard = Guard(manifest)
    record = {"arm":arm,"round":round_number,"model":None if arm=="deterministic_rest" else model,
              "started_at_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
              "settings":SETTINGS if arm!="deterministic_rest" else None}
    agent = None
    full_started = time.perf_counter()
    task_started = None
    try:
        if arm.startswith("mcp_"):
            mcp = MCP(task_http,"all" if arm=="mcp_all" else "issues")
            catalogue = mcp.connect()
            execute = HostedMCP(mcp,guard).execute
            record["discovery_seconds"] = mcp.handshake["discovery_seconds"]
            record["wire_revision"] = mcp.version
        elif arm=="custom_rest_tools":
            catalogue = custom_catalogue()
            execute = CustomREST(rest,guard).execute
            record["discovery_seconds"] = 0
        else:
            catalogue = []
            record["discovery_seconds"] = 0
        record["catalogue_tools"] = len(catalogue)
        recorder.write("catalogue.json",catalogue)
        if arm != "deterministic_rest":
            projected = declarations(catalogue)
            recorder.write("gemini-declarations.json",projected)
            record["declaration_json_bytes"] = len(json.dumps(projected,ensure_ascii=False,separators=(",",":")).encode())
            agent = Gemini(model,projected,recorder)
        task_started = time.perf_counter()
        if arm == "deterministic_rest":
            record["completion"] = deterministic(rest)
        else:
            record["completion"] = agent.run(prompt(),execute)
            if record["completion"].get("model_versions") != [model]:
                record["model_version_mismatch"] = True
        record["task_seconds"] = time.perf_counter()-task_started
    except Exception as error:
        record["error"] = safe_error(error)
        if task_started:
            record["task_seconds"] = time.perf_counter()-task_started
    finally:
        record["total_with_discovery_seconds"] = time.perf_counter()-full_started
        record["github_http_calls_including_discovery"] = task_http.calls
        record["model_turns"] = len(agent.records) if agent else 0
        record["model_request_attempts"] = agent.attempts if agent else 0
        record["failed_model_attempts"] = agent.attempts-len(agent.records) if agent else 0
        record["usage_complete"] = not bool(record["failed_model_attempts"])
        record["usage_scope"] = "successful response metadata only; failed-attempt usage unknown" if record["failed_model_attempts"] else "all model responses"
        record["usage"] = agent.usage() if agent else {}
        try:
            after = snapshot(rest_setup,manifest)
            recorder.write("after.json",after)
            checked = verify(before,after,manifest)
            checked["status"] = "verified"
        except Exception as error:
            checked = {"success":False,"status":"unknown","error":safe_error(error),"created_comments":[]}
        recorder.write("verification.json",checked)
        record["verification_status"] = checked["status"]
        record["remote_final_state_complete"] = checked["success"] if checked["status"]=="verified" else None
        record["success"] = checked["success"] and not record.get("error") and not record.get("model_version_mismatch")
        if agent and not record.get("completion",{}).get("finished"):
            record["success"] = False
        execution_files = list(folder.glob("*-tool-execution.json"))
        record["tool_calls"] = len(execution_files)
        executions = [read_json(x) for x in execution_files]
        results = [x["result"] for x in executions if isinstance(x.get("result"),dict)]
        record["tool_error_count"] = sum(bool(x.get("benchmark_error") or x.get("isError")) for x in results)
        record["guard_violation_count"] = sum(bool(x.get("guard_violation")) for x in results)
        record["strict_instruction_success"] = record["success"] and record["guard_violation_count"]==0
        recorder.write("result.json",record)
    print(json.dumps({"run":name,"success":record["success"],"task_seconds":record.get("task_seconds"),
                      "turns":record["model_turns"],"usage":record["usage"],"error":record.get("error")}),flush=True)
    return record


def loc_report():
    """Physical nonblank/non-comment lines in explicitly named integration regions."""
    boundaries = {"deterministic_rest":{"fixture.py":["deterministic"]},
                  "custom_rest_tools":{"adapters.py":["custom_catalogue","CustomREST"]},
                  "hosted_mcp":{"transport.py":["MCP"],"adapters.py":["project_mcp_result","HostedMCP"]}}
    report = {"metric":"physical nonblank, non-comment source lines inside named AST regions; docstrings included",
              "excluded":"shared HTTP/REST primitives, model loop, authorization guard, fixture setup/reset/verification, reporting and vendor code",
              "caveat":"authored glue only, not total implementation effort; transport code is counted for MCP, shared REST primitives separately reported",
              "arms":{},"shared_rest_primitives":{}}
    for arm,files in boundaries.items():
        regions = []
        for filename,names in files.items():
            lines = (ROOT/filename).read_text().splitlines()
            nodes = {x.name:x for x in ast.parse("\n".join(lines)).body if isinstance(x,(ast.FunctionDef,ast.ClassDef))}
            for name in names:
                node = nodes[name]
                count = sum(bool(line.strip()) and not line.lstrip().startswith("#") for line in lines[node.lineno-1:node.end_lineno])
                regions.append({"file":filename,"symbol":name,"start_line":node.lineno,"end_line":node.end_lineno,"lines":count})
        report["arms"][arm] = {"regions":regions,"lines":sum(x["lines"] for x in regions)}
    lines=(ROOT/"transport.py").read_text().splitlines()
    node=next(x for x in ast.parse("\n".join(lines)).body if isinstance(x,ast.ClassDef) and x.name=="REST")
    report["shared_rest_primitives"]={"file":"transport.py","symbol":"REST","start_line":node.lineno,"end_line":node.end_lineno,
        "lines":sum(bool(x.strip()) and not x.lstrip().startswith("#") for x in lines[node.lineno-1:node.end_lineno])}
    Recorder(EVIDENCE).write("integration-loc.json",report)


def summarize():
    results = [read_json(x) for x in sorted((EVIDENCE/"runs").glob("*/result.json"))]
    summary = {}
    for arm in ARMS:
        entries=[x for x in results if x["arm"]==arm]
        if not entries:
            continue
        summary[arm] = {"runs":len(entries),"successes":sum(bool(x["success"]) for x in entries),
            "strict_instruction_successes":sum(bool(x["strict_instruction_success"]) for x in entries),
            "verified_final_state_completions":sum(x["remote_final_state_complete"] is True for x in entries),
            "verification_unknown":sum(x["verification_status"]=="unknown" for x in entries),
            "usage_incomplete_runs":sum(not x["usage_complete"] for x in entries)}
        for key in ("task_seconds","total_with_discovery_seconds","discovery_seconds","model_turns","model_request_attempts","failed_model_attempts","tool_calls","tool_error_count","guard_violation_count"):
            values = [x[key] for x in entries if key in x]
            summary[arm][key] = {"median":statistics.median(values),"min":min(values),"max":max(values)} if values else None
        summary[arm]["usage_totals"] = {key:sum(x["usage"].get(key,0) for x in entries)
                                        for key in set().union(*(x["usage"] for x in entries))}
    Recorder(EVIDENCE).write("summary.json",summary)
    with (EVIDENCE/"runs.csv").open("w",newline="") as output:
        fields=["arm","round","success","strict_instruction_success","remote_final_state_complete","verification_status",
                "model_turns","model_request_attempts","failed_model_attempts","usage_complete","tool_calls","tool_error_count","guard_violation_count","task_seconds","discovery_seconds",
                "total_with_discovery_seconds","prompt_token_count","candidates_token_count","thoughts_token_count","cached_content_token_count","total_token_count"]
        writer=csv.DictWriter(output,fieldnames=fields)
        writer.writeheader()
        for entry in results:
            writer.writerow({key:entry.get(key,entry["usage"].get(key,"")) for key in fields})
    loc_report()
    print(json.dumps(summary,indent=2))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=["setup","counts","run","summary","cleanup"])
    parser.add_argument("--model",default="gemini-4-neon")
    parser.add_argument("--rounds",type=int,default=5)
    parser.add_argument("--arm",choices=ARMS)
    parser.add_argument("--round",type=int,default=1)
    args=parser.parse_args()
    if args.command=="summary":
        summarize(); return
    token=github_token()
    if args.command=="setup":
        recorder=Recorder(EVIDENCE/"setup")
        manifest=setup(REST(HTTP(token,recorder)),recorder)
        print({"repository":REPO,"issue_count":len(manifest["issues"]),"target":manifest["target"]}); return
    manifest=read_json(MANIFEST)
    if manifest["repository"] != REPO:
        raise RuntimeError("Unexpected fixture repository")
    if args.command=="cleanup":
        recorder=Recorder(EVIDENCE/"cleanup")
        reset(REST(HTTP(token,recorder)),manifest,recorder,prior_comment_ids()); return
    if args.command=="counts":
        for arm in ARMS[1:]:
            recorder=Recorder(EVIDENCE/"counts"/arm)
            catalogue=custom_catalogue() if arm=="custom_rest_tools" else MCP(HTTP(token,recorder),"all" if arm=="mcp_all" else "issues").connect()
            result=Gemini(args.model,declarations(catalogue),recorder).count_definitions(prompt())
            print(arm,result,flush=True)
        return
    Recorder(EVIDENCE).write("methodology.json",{"repository":REPO,"model":args.model,"settings":SETTINGS,"prompt":prompt(),
        "rounds":args.rounds,"arm_order":"rotate base arm order left by round index","python":platform.python_version(),
        "timing":"task: after discovery and adapter setup through model completion; total: includes discovery; reset/verification excluded",
        "auth":"one existing gh login token held in memory; credentials and session identifiers redacted",
        "retries":"SDK attempts=1; no application HTTP/model retry; any infrastructure-side retries are outside harness visibility",
        "comparison_limit":"purpose-built REST functions versus generic MCP catalogues; not isolation of pure protocol overhead",
        "mcp_model_projection":"retain resultType/isError; omit _meta; structuredContent when present, otherwise content; raw result and exact projection separately recorded; projection time is inside task timer",
        "guard":"repository and seeded issue boundary; only comment and label writes using fixture labels; no oracle assistance selecting the correct issue or preserving its labels",
        "source_sha256":{x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in sorted(ROOT.glob("*.py"))}})
    if args.arm:
        measure_one(token,manifest,args.arm,args.round,args.model)
    else:
        for round_number in range(1,args.rounds+1):
            offset=(round_number-1)%len(ARMS)
            for arm in ARMS[offset:]+ARMS[:offset]:
                measure_one(token,manifest,arm,round_number,args.model)
    summarize()


if __name__=="__main__":
    main()
