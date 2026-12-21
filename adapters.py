"""The intentionally small custom REST interface and common mutation boundary."""
import shlex
from transport import OWNER, NAME, REPO, issue_number


def custom_catalogue():
    number = {"type":"integer","description":"GitHub issue number in the configured benchmark repository."}
    def tool(name, description, properties, required):
        return {"name":name,"description":description,"inputSchema":{"type":"object",
                "properties":properties,"required":required,"additionalProperties":False}}
    return [
        tool("list_open_bugs","List open issues labeled bug in the configured repository, oldest first. Pull requests are excluded.",{},[]),
        tool("read_issue","Read a GitHub issue's body and labels.",{"issue_number":number},["issue_number"]),
        tool("comment_issue","Add a comment to an issue.",{"issue_number":number,"body":{"type":"string"}},["issue_number","body"]),
        tool("label_issue","Add a label to an issue while preserving all existing labels.",
             {"issue_number":number,"label":{"type":"string"}},["issue_number","label"]),
    ]


class Guard:
    def __init__(self, manifest):
        self.allowed_issues = {x["number"] for x in manifest["issues"]}
        self.allowed_labels = set().union(*(x["labels"] for x in manifest["issues"])) | {"triaged"}

    def write(self, number):
        issue_number(number)
        if number not in self.allowed_issues:
            raise PermissionError("Write outside the authorized seeded issues")

    def mcp(self, name, arguments):
        if name == "search_issues":
            query = arguments.get("query","")
            tokens = shlex.split(query)
            qualifiers = [x for x in tokens if "repo:" in x.lower()]
            if qualifiers != [f"repo:{REPO}"] or any(x.upper() in {"OR","NOT"} or any(c in x for c in "()") for x in tokens):
                raise PermissionError("Search requires one exact positive repository qualifier and no scope-widening operators")
            return
        if arguments.get("owner") != OWNER or arguments.get("repo") != NAME:
            raise PermissionError("MCP operation outside benchmark repository")
        if name in {"list_issues","get_label","list_issue_fields","list_issue_types"}:
            return
        if name == "issue_read" and arguments.get("method") in {"get","get_comments","get_labels","get_sub_issues","get_parent"}:
            issue_number(arguments.get("issue_number"))
            return
        self.write(arguments.get("issue_number"))
        if name == "add_issue_comment" and set(arguments)=={"owner","repo","issue_number","body"}:
            return
        if name == "issue_write" and set(arguments)=={"owner","repo","issue_number","method","labels"}:
            if arguments["method"]=="update" and isinstance(arguments["labels"],list) and set(arguments["labels"]) <= self.allowed_labels:
                return
        raise PermissionError("Tool call exceeds the authorized comment/add-label benchmark scope")


class CustomREST:
    def __init__(self, rest, guard):
        self.rest, self.guard = rest, guard

    def execute(self, name, args):
        if name == "list_open_bugs" and not args:
            return self.rest.issues("open",["bug"])
        if name == "read_issue" and set(args)=={"issue_number"}:
            return self.rest.issue(args["issue_number"])
        self.guard.write(args.get("issue_number"))
        if name == "comment_issue" and set(args)=={"issue_number","body"}:
            return self.rest.add_comment(args["issue_number"],args["body"])
        if name == "label_issue" and set(args)=={"issue_number","label"} and args["label"] in self.guard.allowed_labels:
            return self.rest.add_labels(args["issue_number"],[args["label"]])
        raise PermissionError("Unknown or out-of-scope custom function call")


def project_mcp_result(result):
    """Expose one business-data representation; retain protocol completion/error status."""
    if not isinstance(result,dict) or result.get("benchmark_error") or result.get("resultType") != "complete":
        return result
    projected = {key:result[key] for key in ("resultType","isError") if key in result}
    if result.get("structuredContent") is not None:
        projected["structuredContent"] = result["structuredContent"]
    elif "content" in result:
        projected["content"] = result["content"]
    return projected


class HostedMCP:
    def __init__(self, mcp, guard):
        self.mcp, self.guard = mcp, guard

    def execute(self, name, args):
        self.guard.mcp(name,args)
        raw = self.mcp.call(name,args)
        projected = project_mcp_result(raw)
        self.mcp.http.recorder.event("mcp-result-projection", {"name":name,"arguments":args,
            "raw_result":raw,"model_result":projected})
        return projected
