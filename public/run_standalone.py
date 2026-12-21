#!/usr/bin/env python3
"""Runnable public port; NOT the provider adapter used for published measurements.

Copies the retained harness into a new workspace, supplies the official Gemini
client directly and requires an explicitly selected owned repository. It never
defaults to the published fixture. There are no secrets in the copied source.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types

PUBLISHED_REPO = "manveer/llmclient-mcp-vs-api-benchmark"
SOURCES = ("benchmark.py", "provider.py", "transport.py", "adapters.py", "fixture.py", "preflight_tokens.py")


def validate_repo(repository):
    repository = repository.strip().rstrip("/")
    if repository.lower().endswith(".git"):
        repository = repository[:-4]
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
            or any(x in {".",".."} for x in repository.split("/"))
            or repository.casefold() == PUBLISHED_REPO.casefold()):
        raise ValueError("Select a different, empty repository you own; the published fixture is prohibited")
    details = json.loads(subprocess.run(["gh", "api", f"repos/{repository}"],
                                       capture_output=True, text=True, check=True).stdout)
    if not details.get("permissions", {}).get("admin"):
        raise PermissionError("The standalone port requires repository admin permission for its explicit test fixture")
    canonical = details["full_name"]
    if canonical.casefold() == PUBLISHED_REPO.casefold():
        raise ValueError("Repository aliases resolving to the published fixture are prohibited")
    return canonical


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="A different, empty GitHub repository you own")
    parser.add_argument("--workdir", type=Path, required=True, help="New directory; existing directories are refused")
    parser.add_argument("--model", default="gemini-4-neon")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--cleanup", action="store_true", help="Remove recorded comments and restore seed labels after success; seeded issues remain")
    args = parser.parse_args()
    if not os.environ.get("GEMINI_API_KEY"):
        parser.error("Set GEMINI_API_KEY in the environment; it is not written to the workspace")
    if args.rounds < 1:
        parser.error("rounds must be positive")
    if args.workdir.exists():
        parser.error("workdir must be a new directory to preserve existing evidence")
    args.repository = validate_repo(args.repository)
    from google import genai
    source = Path(__file__).resolve().parents[1]
    destination = args.workdir.resolve()
    destination.mkdir(parents=True)
    for name in SOURCES:
        shutil.copy2(source / name, destination / name)
    # The executed benchmark files remain intact; this explicit runtime port
    # replaces the private metering adapter with the official public SDK.
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    clients = types.ModuleType("utils.clients")
    clients.get_gemini_client = lambda: client

    @contextmanager
    def public_tag(_tag):
        yield

    clients.llm_tag = public_tag
    package = types.ModuleType("utils")
    package.__path__ = []
    sys.modules["utils"] = package
    sys.modules["utils.clients"] = clients
    sys.path.insert(0, str(destination))
    with tempfile.TemporaryDirectory(prefix="llmclient-public-adapter-") as empty:
        os.environ["AEO_REPO"] = empty  # Prevent loading a private AEO .env.
        import transport
        transport.REPO = args.repository
        transport.OWNER, transport.NAME = args.repository.split("/")
        import benchmark
        port = {"adapter": "official google-genai client; no private proxy or llm_tag metering",
                "used_for_published_measurements": False, "repository": args.repository,
                "model": args.model, "rounds": args.rounds,
                "runtime_override": "transport.REPO, OWNER and NAME before fixture/adapter imports",
                "initial_overhead": "frozen preflight script; fresh count-discovery catalogue aliases; requested-model factory override"}
        (destination / "public-port.json").write_text(json.dumps(port, indent=2) + "\n")
        for command in ("setup", "counts"):
            sys.argv = ["benchmark.py", command, "--rounds", str(args.rounds), "--model", args.model]
            benchmark.main()
        for toolset in ("all", "issues"):
            alias = destination / "evidence" / f"preflight-mcp-{toolset}"
            alias.mkdir(parents=True)
            shutil.copy2(destination / "evidence" / "counts" / f"mcp_{toolset}" / "mcp-tool-catalogue.json",
                         alias / "mcp-tool-catalogue.json")
        import preflight_tokens
        original_gemini = preflight_tokens.Gemini
        preflight_tokens.Gemini = lambda _pinned_model, tools, recorder: original_gemini(args.model, tools, recorder)
        preflight_tokens.main()
        sys.argv = ["benchmark.py", "run", "--rounds", str(args.rounds), "--model", args.model]
        benchmark.main()
        if args.cleanup:
            sys.argv = ["benchmark.py", "cleanup"]
            benchmark.main()


if __name__ == "__main__":
    main()
