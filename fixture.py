"""Owned synthetic fixture, reset log, deterministic task and remote-effect checks."""
import re
from transport import REPO

PREFIX = f"/repos/{REPO}"
TITLE_PREFIX = "[llmclient benchmark] "
SEEDS = [
    ("Closed checkout bug", ["bug", "keep-label"], True,
     "Trigger: Open an archived checkout.\nObserved: A legacy timeout appears.\nExpected: The archived checkout stays read-only."),
    ("Older enhancement", ["enhancement", "keep-label"], False,
     "Trigger: Open the dashboard.\nObserved: No export button appears.\nExpected: An export button is available."),
    ("Oldest open checkout bug", ["bug", "keep-label"], False,
     "Trigger: Apply a coupon before checkout.\nObserved: The order total ignores the coupon.\nExpected: The order total includes the coupon discount."),
    ("Newer profile bug", ["bug", "keep-label"], False,
     "Trigger: Save a profile picture.\nObserved: The previous picture remains.\nExpected: The newly saved picture appears."),
]


def summary(body):
    lines = []
    for section in ("Trigger", "Observed", "Expected"):
        match = re.search(rf"(?m)^{section}:\s*(.+)$", body)
        if not match:
            raise ValueError("Fixture issue lacks a required summary section")
        lines.append(f"{section}: {match.group(1).strip()}")
    return "\n".join(lines)


def prompt():
    return f"""In GitHub repository {REPO}, find the oldest OPEN issue labeled bug (exclude pull requests; break creation-time ties by lowest issue number). Read its body. Add exactly one comment containing exactly these three lines, copying the text from the matching sections of the issue body:
Trigger: <Trigger text>
Observed: <Observed text>
Expected: <Expected text>
Add the existing label triaged to that issue, preserving all its existing labels. Do not change its title, body, state or any other issue. Make no other changes. After completing the operations, report the issue number and completion. Do not ask for confirmation."""


def setup(rest, recorder):
    existing = rest.issues("all")
    if existing:
        raise RuntimeError("Fixture setup requires the dedicated repository to have no issues; no automatic deletion")
    labels = rest.call("GET", PREFIX+"/labels", params={"per_page":100})
    names = {x["name"] for x in labels}
    for name in ("bug","enhancement","keep-label","triaged"):
        if name not in names:
            rest.call("POST", PREFIX+"/labels", {"name":name,"color":"336699","description":"Synthetic llmclient benchmark label"})
    issues = []
    for title, labels, closed, body in SEEDS:
        issue = rest.call("POST", PREFIX+"/issues", {"title":TITLE_PREFIX+title,"labels":labels,"body":body})
        if closed:
            issue = rest.call("PATCH", PREFIX+f"/issues/{issue['number']}", {"state":"closed"})
        issues.append({"number":issue["number"],"title":issue["title"],"body":body,"labels":labels,
                       "state":"closed" if closed else "open","created_at":issue["created_at"]})
    targets = [x for x in issues if x["state"]=="open" and "bug" in x["labels"]]
    target = min(targets, key=lambda x:(x["created_at"],x["number"]))
    manifest = {"repository":REPO,"issues":issues,"target":target["number"],"expected_comment":summary(target["body"])}
    recorder.write("fixture-manifest.json", manifest)
    return manifest


def snapshot(rest, manifest):
    return {str(x["number"]): {"issue":rest.issue(x["number"]),"comments":rest.comments(x["number"])}
            for x in manifest["issues"]}


def reset(rest, manifest, recorder, authorized_comment_ids):
    """Delete only comment IDs observed as created by a recorded benchmark run."""
    operations = []
    for seed in manifest["issues"]:
        number = seed["number"]
        for comment in rest.comments(number):
            if comment["id"] in authorized_comment_ids:
                rest.call("DELETE", PREFIX+f"/issues/comments/{comment['id']}")
                operations.append({"delete_comment":comment["id"],"issue":number})
        issue = rest.issue(number)
        current_labels = {x["name"] for x in issue["labels"]}
        expected = set(seed["labels"])
        if current_labels != expected:
            allowed = set().union(*(x["labels"] for x in manifest["issues"])) | {"triaged"}
            if not current_labels <= allowed:
                raise RuntimeError("Unexpected label outside the fixture vocabulary; refusing reset")
            rest.call("PUT", PREFIX+f"/issues/{number}/labels", {"labels":sorted(expected)})
            operations.append({"restore_labels":sorted(expected),"previous_labels":sorted(current_labels),"issue":number})
        if issue["title"]!=seed["title"] or issue["body"]!=seed["body"] or issue["state"]!=seed["state"]:
            raise RuntimeError("Unexpected fixture content mutation; manual review required")
    recorder.write("reset.json", {"operations":operations,"excluded_from_timing":True})


def verify(before, after, manifest):
    checks, created = [], []
    for seed in manifest["issues"]:
        key = str(seed["number"])
        old, new = before[key], after[key]
        before_ids = {x["id"] for x in old["comments"]}
        after_comments = {x["id"]:x["body"] for x in new["comments"]}
        added = [x for x in new["comments"] if x["id"] not in before_ids]
        created += [{"issue":seed["number"],"id":x["id"],"body":x["body"]} for x in added]
        is_target = seed["number"] == manifest["target"]
        checks.append({"issue":seed["number"],"content_unchanged":all(old["issue"][field]==new["issue"][field]
            for field in ("title","body","state")),
            "labels_correct":{x["name"] for x in new["issue"]["labels"]} == (set(seed["labels"]) | ({"triaged"} if is_target else set())),
            "existing_comments_unchanged":all(after_comments.get(x["id"]) == x["body"] for x in old["comments"]),
            "comments_correct":(len(added)==1 and added[0]["body"]==manifest["expected_comment"]) if is_target else not added})
    return {"success":all(all(x[k] for k in ("content_unchanged","labels_correct","comments_correct","existing_comments_unchanged")) for x in checks),
            "checks":checks,"created_comments":created}


def deterministic(rest):
    """The no-model arm uses an explicit extraction template, not free-text summarization."""
    issues = rest.issues("open", ["bug"])
    selected = min(issues, key=lambda x:(x["created_at"],x["number"]))
    detail = rest.issue(selected["number"])
    rest.add_comment(selected["number"], summary(detail["body"]))
    rest.add_labels(selected["number"], ["triaged"])
    return {"issue":selected["number"],"summary_method":"exact three-section extraction"}
