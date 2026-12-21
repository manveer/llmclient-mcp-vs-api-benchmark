#!/usr/bin/env python3
"""Create a labeled public copy without altering private measurement originals."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess

SOURCE_FILES = ("README.md", "benchmark.py", "provider.py", "transport.py", "adapters.py", "fixture.py", "preflight_tokens.py")
SIGNATURE_KEYS = {"thought_signature", "thoughtSignature"}
SAFE_PROVIDER_HEADERS = {"date", "content-type", "x-litellm-attempted-retries", "x-litellm-attempted-fallbacks"}


def redact(value, counts):
    if isinstance(value, list):
        return [redact(x, counts) for x in value]
    if not isinstance(value, dict):
        return value
    output = {}
    for key, item in value.items():
        if key in SIGNATURE_KEYS:
            counts["opaque_provider_signatures"] += 1
            output[key] = "[REDACTED: opaque provider signature]"
        elif key == "text" and value.get("thought") is True:
            counts["thought_text_fields"] += 1
            output[key] = "[REDACTED: provider thought text]"
        elif key == "sdk_http_response" and isinstance(item, dict):
            headers = item.get("headers", {})
            counts["private_provider_headers"] += sum(k.lower() not in SAFE_PROVIDER_HEADERS for k in headers)
            output[key] = {**item, "headers": {k: v for k, v in headers.items() if k.lower() in SAFE_PROVIDER_HEADERS}}
        else:
            output[key] = redact(item, counts)
    return output


def secret_values():
    values = {v for k, v in os.environ.items() if any(x in k.upper() for x in ("KEY", "TOKEN", "SECRET")) and len(v) >= 12}
    token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    if token:
        values.add(token)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1]
    target = args.destination.resolve()
    if target.exists():
        parser.error("destination must not already exist")
    # Secret values stay in memory. Fail closed before creating a publishable tree.
    secrets = secret_values()
    files = [source / name for name in SOURCE_FILES]
    files += [x for x in (source / "public").rglob("*") if x.is_file() and "__pycache__" not in x.parts]
    files += [x for x in (source / "evidence").rglob("*") if x.is_file() and "__pycache__" not in x.parts]
    files = [x for x in files if "superseded-raw-projection" not in x.parts or x.name == "provenance.json"]
    for path in files:
        data = path.read_bytes()
        if any(secret.encode() in data for secret in secrets):
            raise RuntimeError(f"Credential scan failed in {path.relative_to(source)}; original retained privately")
    counts = Counter()
    for path in files:
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".json":
            destination.write_text(json.dumps(redact(json.loads(path.read_text()), counts), indent=2, ensure_ascii=False) + "\n")
        else:
            shutil.copy2(path, destination)
    note = "> Public evidence copy: authorization/session headers were redacted during capture; provider thought text, opaque signatures and private proxy/account headers are redacted in this export. Private originals remain unchanged. Usage metrics, model versions, method/status, tool arguments and results are preserved. Exported model histories cannot be replayed verbatim because opaque signatures were removed.\n\n"
    readme = target / "README.md"
    readme.write_text(note + readme.read_text())
    (target / ".gitignore").write_text(".env\n.venv/\n__pycache__/\n.ai_cache/\n.embeddings_cache/\n")
    manifest = {"classification": "redacted public export", "private_originals_modified": False,
                "files_copied": len(files), "redactions": dict(counts), "credential_scan": "passed",
                "preserved": ["executed Python source", "usage metadata", "model versions", "HTTP method/status", "tool arguments/results", "remote verification"],
                "provider_response_headers_retained": sorted(SAFE_PROVIDER_HEADERS)}
    (target / "PUBLIC-EXPORT.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
