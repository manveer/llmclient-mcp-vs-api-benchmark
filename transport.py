"""Credential-safe GitHub HTTP and MCP transports for the comparison benchmark."""
import json
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote

import httpx

REPO = "manveer/llmclient-mcp-vs-api-benchmark"
OWNER, NAME = REPO.split("/")
MCP_URL = "https://api.githubcopilot.com/mcp/"
VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"


def github_token():
    completed = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True)
    return completed.stdout.strip()


def safe_headers(headers):
    hidden = {"authorization", "cookie", "set-cookie", "mcp-session-id"}
    return {k: ("[REDACTED]" if k.lower() in hidden else v) for k, v in headers.items()}


def issue_number(value):
    if type(value) is not int or value <= 0:
        raise PermissionError("Issue number must be a positive integer")
    return value


class Recorder:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.sequence = 0

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")

    def event(self, name, value):
        self.sequence += 1
        self.write(f"{self.sequence:03d}-{name}.json", value)


class HTTP:
    def __init__(self, token, recorder):
        self.token, self.recorder = token, recorder
        self.client = httpx.Client(timeout=90, follow_redirects=False)
        self.calls = 0

    def request(self, method, url, body=None, headers=None, params=None):
        request_headers = {"Authorization": "Bearer " + self.token,
                           "User-Agent": "llmclient-mcp-vs-api-benchmark", **(headers or {})}
        began = time.perf_counter()
        self.calls += 1
        try:
            response = self.client.request(method, url, headers=request_headers, json=body, params=params)
        except Exception as error:
            self.recorder.event("http-error", {"method": method, "url": url,
                "request_headers": safe_headers(request_headers), "request_body": body,
                "elapsed_seconds": time.perf_counter()-began, "exception": type(error).__name__})
            raise
        self.recorder.event("http", {"method": method, "url": str(response.request.url),
            "request_headers": safe_headers(response.request.headers), "request_body": body,
            "status": response.status_code, "response_headers": safe_headers(response.headers),
            "response_body": response.text, "elapsed_seconds": time.perf_counter()-began})
        return response


class REST:
    def __init__(self, http):
        self.http = http

    def call(self, method, path, body=None, params=None):
        if not path.startswith(f"/repos/{REPO}/") and path != f"/repos/{REPO}":
            raise PermissionError("REST path outside benchmark repository")
        if any(x in {".",".."} for x in unquote(path).split("/")) or any(x in path for x in ("?","#","\\")):
            raise PermissionError("REST path contains traversal or URL control syntax")
        response = self.http.request(method, "https://api.github.com" + path, body,
            {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}, params)
        if response.status_code >= 400:
            raise RuntimeError(f"GitHub HTTP {response.status_code}; see recorded response")
        return response.json() if response.content else None

    def issues(self, state="open", labels=None):
        params = {"state": state, "sort": "created", "direction": "asc", "per_page": 100}
        if labels:
            params["labels"] = ",".join(labels)
        data = self.call("GET", f"/repos/{REPO}/issues", params=params)
        if len(data) >= 100:
            raise RuntimeError("Fixture exceeds one page; pagination must be implemented before proceeding")
        return [x for x in data if "pull_request" not in x]

    def issue(self, number):
        issue_number(number)
        return self.call("GET", f"/repos/{REPO}/issues/{number}")

    def comments(self, number):
        issue_number(number)
        return self.call("GET", f"/repos/{REPO}/issues/{number}/comments", params={"per_page":100})

    def add_comment(self, number, body):
        issue_number(number)
        return self.call("POST", f"/repos/{REPO}/issues/{number}/comments", {"body":body})

    def add_labels(self, number, labels):
        issue_number(number)
        return self.call("POST", f"/repos/{REPO}/issues/{number}/labels", {"labels":labels})


class MCP:
    def __init__(self, http, toolset):
        self.http, self.toolset = http, toolset
        self.version, self.session, self.modern = VERSION, None, True
        self.counter = 0
        self.handshake = None
        self.tool_schemas = {}

    def request(self, method, params=None, notification=False):
        self.counter += 1
        params = dict(params or {})
        if self.modern:
            params["_meta"] = {PREFIX + "protocolVersion": self.version,
                PREFIX + "clientInfo": {"name":"llmclient-comparison","version":"1.0.0"},
                PREFIX + "clientCapabilities": {}}
        request = {"jsonrpc":"2.0", "method":method, "params":params}
        if not notification:
            request["id"] = self.counter
        headers = {"Accept":"application/json, text/event-stream", "Content-Type":"application/json",
                   "X-MCP-Toolsets":self.toolset, "MCP-Protocol-Version":self.version}
        if self.modern:
            headers["Mcp-Method"] = method
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
                properties = self.tool_schemas.get(params["name"],{}).get("properties",{})
                for key, schema in properties.items():
                    if "x-mcp-header" in schema and key in params["arguments"]:
                        headers["Mcp-Param-" + schema["x-mcp-header"]] = str(params["arguments"][key])
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        response = self.http.request("POST", MCP_URL, request, headers)
        if response.headers.get("mcp-session-id"):
            self.session = response.headers["mcp-session-id"]
        if not response.content:
            payload = None
        elif "text/event-stream" in response.headers.get("content-type", ""):
            events = [json.loads(line[5:].strip()) for line in response.text.splitlines() if line.startswith("data:")]
            matches = [x for x in events if x.get("id") == request.get("id")]
            payload = matches[-1] if matches else {"events":events}
        else:
            try:
                payload = response.json()
            except ValueError:
                payload = {"non_json": response.text}
        return response.status_code, payload

    def connect(self):
        began = time.perf_counter()
        status, discovery = self.request("server/discover")
        attempts = [{"mode":"july_discover", "status":status, "response":discovery}]
        if status == 200 and isinstance(discovery,dict) and discovery.get("result",{}).get("resultType") == "complete":
            if self.version not in discovery["result"].get("supportedVersions",[]):
                self.http.recorder.write("mcp-negotiation.json", {"mode":"failed","attempts":attempts})
                raise RuntimeError("MCP discovery did not confirm the requested protocol revision")
            self.handshake = {"wire_revision":self.version,"mode":"stateless_discover", "attempts":attempts}
        else:
            error_code = discovery.get("error",{}).get("code") if isinstance(discovery,dict) else None
            if status in {401,403} or error_code == -32022:
                self.http.recorder.write("mcp-negotiation.json", {"mode":"failed","attempts":attempts})
                raise RuntimeError("MCP authentication or modern version negotiation failed; no legacy fallback")
            self.modern, self.version, self.session = False, "2025-11-25", None
            status, initialized = self.request("initialize", {"protocolVersion":self.version,
                "capabilities":{},"clientInfo":{"name":"llmclient-comparison","version":"1.0.0"}})
            attempts.append({"mode":"legacy_initialize", "status":status, "response":initialized})
            if status != 200 or not initialized or "result" not in initialized:
                self.handshake = {"mode":"failed", "attempts":attempts}
                self.http.recorder.write("mcp-negotiation.json", self.handshake)
                raise RuntimeError("MCP protocol discovery and legacy initialization both failed")
            self.version = initialized["result"]["protocolVersion"]
            self.request("notifications/initialized", notification=True)
            self.handshake = {"wire_revision":self.version,"mode":"legacy_initialize", "attempts":attempts}
        tools, cursor = [], None
        while True:
            status, response = self.request("tools/list", {"cursor":cursor} if cursor else {})
            if status != 200 or not response or "result" not in response:
                raise RuntimeError("MCP tools/list failed; see captures")
            tools.extend(response["result"]["tools"])
            cursor = response["result"].get("nextCursor")
            if not cursor:
                break
        self.handshake["discovery_seconds"] = time.perf_counter()-began
        self.handshake["toolset"] = self.toolset
        self.handshake["tool_count"] = len(tools)
        self.tool_schemas = {x["name"]:x["inputSchema"] for x in tools}
        self.http.recorder.write("mcp-negotiation.json", self.handshake)
        self.http.recorder.write("mcp-tool-catalogue.json", tools)
        return tools

    def call(self, name, arguments):
        status, payload = self.request("tools/call", {"name":name,"arguments":arguments})
        if status >= 400 or not payload or "error" in payload:
            return {"transport_status":status,"mcp_response":payload,"benchmark_error":True}
        return payload["result"]
