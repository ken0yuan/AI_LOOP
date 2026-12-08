#!/usr/bin/env python3
"""Publish the reviewed AI_LOOP commit and PR text to GitCode. Python 3.9+."""
import argparse
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from api_refresh_runtime import atomic_text
from render_gpu_result import unittest_gpu_evidence
from pr_body_format import api_template, validate_api_body, validate_layout

from pr_tracking import REPOSITORY_DIRS, file_lock, receipt_url, register_receipt, save
from preparation_state import locked
from prepare_development_branch import OP_PLUGIN, operation_paths, plugin_repository, require_clean
from op_plugin_build_diff import reviewed_tree, saved_trees


class PublishError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise PublishError(message)


def read(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(value, dict), f"Expected an object in {path.name}")
    return value


ISSUE_DIRS = REPOSITORY_DIRS


def issue_record(materials, batch, repo, filename="issue.json"):
    """Recover matching legacy records without writing back to the batch root."""
    path = materials / filename
    current = read(path) if path.is_file() else {}
    if current:
        require(str(current.get("repository", "")).casefold() == repo.casefold(),
                f"{path} belongs to a different repository.")
    if materials == batch:
        return current
    old_path = batch / filename
    legacy = read(old_path) if old_path.is_file() else {}
    if str(legacy.get("repository", "")).casefold() != repo.casefold():
        return current
    if current.get("number") and legacy.get("number"):
        require(str(current["number"]) == str(legacy["number"]),
                f"Conflicting {'issue' if filename.startswith('issue') else 'PR'} numbers in {path} and {old_path}. Reconcile them first.")
    return current or legacy


def issue_lock(run, issue):
    # All runs under this run_data share this issue lock; the OS releases it on exit.
    path = run.parent / (".publish-" + hashlib.sha256(issue.encode()).hexdigest() + ".lock")
    return file_lock(path)


def invoke(*args, check=True, timeout=90, stdin=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    proc = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=env, input=stdin)
    if check and proc.returncode:
        # Never echo credential-helper output, private payloads or full remote URLs.
        raise PublishError(f"{args[0]} failed (exit {proc.returncode}). Check authentication, access and connectivity.")
    return proc


def git(repo, *args, check=True):
    return invoke("git", "-C", str(repo), "-c", "credential.useHttpPath=true", *args, check=check)


def slug(url):
    m = re.fullmatch(r"(?:https://gitcode\.com/|ssh://git@gitcode\.com/|git@gitcode\.com:)"
                     r"([\w.-]+/[\w.-]+?)(?:\.git)?/?", url.strip(), re.I)
    require(m, "Expected a GitCode URL with a repository owner/name and no embedded credentials.")
    return m[1]


def rows(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("data", "items", "pull_requests", "files", "issues"):
            if isinstance(value.get(key), list):
                return value[key]
    raise PublishError("Unrecognized GitCode list response. Reconcile the remote result before retrying.")


def issue_urls(body):
    return {u.lower() for u in re.findall(
        r"https://gitcode\.com/[\w.-]+/[\w.-]+/issues/\d+(?![\w/])", body or "", re.I)}


def details(upstream, number):
    p = invoke("gitcode", "pr", "view", str(int(number)), "-R", upstream, "--json", check=False)
    obj = json.loads(p.stdout)
    require(isinstance(obj, dict) and str(obj.get("number")) == str(number)
            and obj.get("head") and obj.get("base") and obj.get("state")
            and isinstance(obj.get("body"), str), "Incomplete PR view response.")
    return obj


def identity(pr):
    return (pr["base"]["repo"]["full_name"].lower(), pr["base"]["ref"],
            pr["head"]["repo"]["full_name"].lower(), pr["head"]["ref"])


def find_pr(target, issue, known):
    upstream, base, fork, branch = target
    expected = (upstream.lower(), base, fork.lower(), branch)
    endpoint = f"repos/{upstream}/issues/{int(issue.rsplit('/', 1)[1])}/pull_requests"
    linked = {int(p["number"]) for p in rows(json.loads(invoke("gitcode", "api", endpoint).stdout))}
    known = int(known) if known else None
    # A push to the same fork/ref also updates open PRs targeting another base.
    listing = invoke("gitcode", "pr", "list", "-R", upstream, "--state", "all",
                     "--head", branch, "--paginate", "--json")
    listed = json.loads(listing.stdout)
    numbers = set(linked)
    if listed is not None:
        numbers.update(int(p["number"]) for p in rows(listed))
    if known is not None:
        numbers.add(known)
    matches = []
    for number in sorted(numbers):
        item = details(upstream, number)
        actual = identity(item)
        if actual != expected:
            require(number != known, "The saved PR belongs to a different branch or repository.")
            require(actual[2:] != expected[2:] or item["state"] not in ("open", "opened"),
                    "Another open PR uses the same fork branch. A push would also update it.")
            continue
        linked_in_text = issue_urls(item["body"])
        require(issue.lower() in linked_in_text or (number in linked and not linked_in_text),
                "Matching branch has a PR linked to a different or missing issue.")
        matches.append(item)
    if len(matches) > 1:
        # The platform can answer one create with two records for the same fork
        # branch. Keep the recorded or single open record; anything else still
        # needs manual reconciliation.
        preferred = [item for item in matches
                     if item["number"] == known or item["state"] in ("open", "opened")]
        require(len(preferred) == 1, "Multiple PRs matched this source and target. Resolve the ambiguity first.")
        matches = preferred
    if not matches:
        return None
    require(matches[0]["state"] in ("open", "opened") and not matches[0].get("merged"), "Existing PR is closed or merged.")
    return matches[0]


def remote_files(upstream, pr):
    expected_count = int(pr["changed_files"])
    require(expected_count > 0, "Expected a nonempty PR diff.")
    paths = set()
    page = 1
    while len(paths) < expected_count:
        endpoint = f"repos/{upstream}/pulls/{pr['number']}/files?page={page}&per_page=100"
        batch = rows(json.loads(invoke("gitcode", "api", endpoint).stdout))
        previous = len(paths)
        paths.update(item["filename"] for item in batch)
        require(previous < len(paths) <= expected_count, "Incomplete or inconsistent PR file listing.")
        page += 1
    return paths


def check_relation(upstream, pr_number, issue_number, *, establish=False):
    # POST takes a JSON array of issue numbers; GET is authoritative after a lost response.
    # https://docs.gitcode.com/docs/apis/post-api-v-5-repos-owner-repo-pulls-number-linked-issues/
    endpoint = f"repos/{upstream}/pulls/{pr_number}/issues"
    def read_numbers():
        data = rows(json.loads(invoke("gitcode", "api", endpoint).stdout))
        return {int(item["number"]) for item in data}
    links = read_numbers()
    require(not links or links == {issue_number}, "The PR already has a different linked issue.")
    if links or not establish:
        return
    try:
        invoke("gitcode", "api", endpoint, "--method", "POST", "-H", "Content-Type: application/json", "--input", "-",
               stdin=json.dumps([issue_number]), check=False)
    except subprocess.TimeoutExpired:
        pass
    require(read_numbers() == {issue_number},
            "Issue association is not confirmed. Reconcile the existing PR before completing publication.")


def ref_sha(repo, push_url, branch):
    lines = git(repo, "ls-remote", "--heads", push_url, f"refs/heads/{branch}").stdout.splitlines()
    if not lines:
        return None
    require(len(lines) == 1, "Ambiguous remote branch.")
    value, ref = lines[0].split()
    require(ref == f"refs/heads/{branch}", "Unexpected remote branch response.")
    return value


def check_single_commit(repo, base_sha, code):
    commits = git(repo, "rev-list", "--max-count=2", "--parents", f"{base_sha}..{code}").stdout.splitlines()
    require(len(commits) == 1 and len(commits[0].split()) == 2 and commits[0].split()[0] == code,
            "The PR must contain exactly one non-merge commit. Consolidate the task branch before review.")


def push_reviewed(repo, url, branch, code, pr, expected):
    ref = f"refs/heads/{branch}"
    remote = ref_sha(repo, url, branch)
    if expected is not None:
        require(pr and re.fullmatch("[0-9a-f]{40}", expected),
                "--expected-head must identify the original full SHA of an existing PR.")
    if remote == code:
        return
    options = []
    if pr:
        require(expected and remote == expected and pr["head"]["sha"] == expected,
                "PR head differs from the pre-edit SHA or --expected-head is missing. Reconcile before updating.")
        options = [f"--force-with-lease={ref}:{expected}"]
    elif remote is None:
        options = [f"--force-with-lease={ref}:"]
    git(repo, "-c", "push.followTags=false", "-c", "remote.origin.mirror=false", "push",
        *options, "origin", f"{code}:{ref}")


def delivery_status(run, adapt, *, selected=None):
    statuses = adapt.get("api-status", {})
    require(isinstance(statuses, dict), "Invalid api-status in adapt-information.json.")
    tasks = adapt.get("task-branches")
    result_path = run / "api-loop/result.json"
    api_plan = any(item.get("agentname") == "api-adaptation"
                   for item in (adapt.get("adapt-plan") or {}).values() if isinstance(item, dict))
    if tasks is None and not api_plan and not result_path.is_file():
        return statuses
    require(isinstance(tasks, list), "发布清单缺少 task-branches。")
    apis = [task.removeprefix("adapt-") for task in tasks if task.startswith("adapt-")]
    require(apis or not api_plan, "发布清单没有保留的 API。")
    retained = {task: statuses[task] for task in tasks if task in statuses and not task.startswith("adapt-")}
    if not apis:
        return retained

    require(result_path.is_file(), "缺少本批 API 逐项结果 api-loop/result.json。")
    rows = read(result_path).get("results")
    require(isinstance(rows, list), "api-loop/result.json 缺少 results 数组。")
    by_api = {}
    for row in rows:
        require(isinstance(row, dict), "无效的 API 结果记录。")
        by_api.setdefault(row.get("api"), []).append(row)

    if selected is not None:
        wanted = set(selected)
        matched = set()
        included = []
        for api in apis:
            names = {api} | {r.get("database_api") for r in by_api.get(api, [])}
            if names & wanted:
                matched.update(names & wanted)
                included.append(api)
        require(matched == wanted and included, f"插件 PR 的 API 范围与本批交付不一致: {wanted - matched}")
        apis = included
        retained = {}
    errors = []
    for api in apis:
        matches = by_api.get(api, [])
        if len(matches) != 1:
            errors.append(f"{api}: 对应 {len(matches)} 条结果，应有 1 条")
            continue
        row = matches[0]
        name = row.get("database_api") or api
        status = statuses.get(name)
        step, outcome, execution = row.get("next_step"), row.get("status"), row.get("execution")
        needs_test = row.get("strategy") in ("待适配", "补充testcase") or row.get("test_files") or row.get("adaptation")
        if (status != "支持" or outcome != "支持" or step != "step4"
                or (needs_test and execution != "pass")
                or execution in ("partial", "fail", "skip", "blocked")):
            errors.append(f"{api}: api-status={status}, status={outcome}, next_step={step}, execution={execution}")
        else:
            retained[name] = status
    require(not errors, "以下 API 未满足发布条件：\n" + "\n".join(errors))
    return retained


def check_gpu_evidence(run, repo, code, verification, changed_paths, body, *, selected=None):
    """Compare API test evidence with Git blobs before publishing any remote change."""
    supplemental = {p for p in changed_paths if p.startswith("test/api_supplement/")
                    and Path(p).match("test_*.py")}
    if selected is None and not supplemental and verification != (run / "api-loop/result.json").resolve():
        return
    handoff = read(verification) if verification.suffix.lower() == ".json" else {}
    entries = handoff.get("results", [])
    if selected is not None:
        entries = [row for row in entries if (row.get("database_api") or row.get("api")) in selected]
        require({row.get("database_api") or row.get("api") for row in entries} == set(selected),
                "Verification handoff is missing an API covered by the plugin PR.")
    if not supplemental and not any("test_files" in e for e in entries):
        return

    @lru_cache(maxsize=None)
    def digest(path):
        proc = subprocess.run(["git", "-C", str(repo), "cat-file", "blob", f"{code}:{path}"],
                              capture_output=True, timeout=90)
        require(proc.returncode == 0, f"Cannot read reviewed file {path} at {code}.")
        return hashlib.sha256(proc.stdout).hexdigest()

    @lru_cache(maxsize=None)
    def load_report(path):
        return read(path)

    @lru_cache(maxsize=None)
    def unittest_proof(path, helpers):
        return unittest_gpu_evidence(path, load_report(path), repo, helpers)[0]

    @lru_cache(maxsize=None)
    def manifest_files(path, expected_hash):
        if not path.is_file():
            return {}
        raw = path.read_bytes()
        return json.loads(raw).get("files", {}) if hashlib.sha256(raw).hexdigest() == expected_hash else {}

    paths = set(supplemental)
    for entry in entries:
        paths.update(entry.get("test_files", []))
        paths.update(((entry.get("device_validation") or {}).get("npu") or {}).get("handoff_files", {}))
    if not paths:
        return
    retained = set(git(repo, "--literal-pathspecs", "ls-tree", "-rz", "--name-only", code,
                       "--", *sorted(paths)).stdout.split("\0"))
    if selected is not None:
        require(not paths - retained, "Plugin verification files missing from the torch_npu commit: "
                + ", ".join(sorted(paths - retained)))
    unlisted = supplemental & retained
    missing = set()
    for entry in entries:
        tests = set(entry.get("test_files", [])) & retained
        if not tests:
            continue
        unlisted.difference_update(tests)
        devices = entry.get("device_validation", {})
        cuda = devices.get("cuda") or {}
        report_path = run / (cuda.get("report") or "")
        report = load_report(report_path) if report_path.is_file() and report_path.suffix == ".json" else {}
        helpers = set((devices.get("npu") or {}).get("handoff_files", {})) - set(entry.get("test_files", []))
        if report.get("device_kind") == "GPU":
            proof = unittest_proof(report_path, frozenset(helpers))
            if proof["helper_files"] - retained:
                retained.update(git(repo, "--literal-pathspecs", "ls-tree", "-rz", "--name-only", code,
                                    "--", *sorted(proof["helper_files"] - retained)).stdout.split("\0"))
            helpers = helpers | proof["helper_files"]
            files = {f: proof["file_hashes"].get(f) for f in proof["verified_files"]}
            if (cuda.get("execution") in {"blocked", "not_run"} or
                    (cuda.get("head_sha") and proof["head_sha"] != cuda["head_sha"]) or
                    (cuda.get("run_id") and proof.get("run_id") and str(proof["run_id"]) != str(cuda["run_id"])) or
                    any(p not in retained or proof["file_hashes"].get(p) != digest(p) for p in helpers)):
                files = {}
        else:
            api = cuda.get("api") or entry.get("api")
            evidence = next((item for item in report.get("results", []) if item.get("api") == api), {})
            if (report.get("device") != "cuda" or cuda.get("execution") in {"blocked", "not_run"}
                    or (cuda.get("run_id") and str(cuda["run_id"]) != str(report.get("run_id")))):
                evidence = {}
            files = {f["file"]: f.get("sha256") for f in evidence.get("files", [])
                     if f.get("execution") in {"pass", "partial", "fail", "skip"}}
            if helpers:
                manifest = manifest_files(report_path.parent.parent / "manifest.json", report.get("manifest_sha256"))
                if any(p not in retained or manifest.get(p) != digest(p) for p in helpers):
                    files = {}
        missing.update(p for p in tests if files.get(p) != digest(p))
    missing.update(unlisted)
    if missing:
        # Only the final-result cell of a GPU device row can declare partial coverage.
        gpu_results = []
        for line in body.splitlines():
            if line.lstrip().startswith("|"):
                cells = line.strip().strip("|").split("|")
                if re.match(r"^(GPU\b|CUDA\b|NVIDIA\b)", cells[0].strip(), re.I):
                    gpu_results.append(cells[-1])
        if selected is not None:
            gpu_results.extend(line for line in body.splitlines() if re.match(r"^\s*[-*]?\s*(GPU|CUDA)\b", line, re.I))
        require(any(re.search(r"待验证|待复测|pending|not verified", cell, re.I) for cell in gpu_results),
                "GPU evidence is missing or stale for: " + ", ".join(sorted(missing))
                + ". Run api-adaptation Step 1 for the affected files, or mark the GPU result 待验证 with its scope.")


def rejected_create(proc, response):
    """Recognize an explicit HTTP rejection, never a timeout, conflict or ambiguous error."""
    if not proc.returncode or (isinstance(response, dict) and response.get("number")):
        return None
    error_text = proc.stderr.strip()
    if isinstance(response, dict):
        error_text += "\n" + str(response.get("error") or response.get("message") or "")
    # A failed follow-up read cannot prove the earlier POST failed.
    if re.search(r"\b(?:GET|PATCH|HEAD|PUT|DELETE)\s+\S+", error_text):
        return None
    match = re.search(r"\bHTTP(?:/[\d.]+)?\s+(401|403|422)\b|"
                      r"(?:^|\n)\s*(?:Error:\s*)?(401 Unauthorized|403 Forbidden|422 Unprocessable (?:Entity|Content))\b",
                      error_text, re.I)
    return int((match[1] or match[2])[:3]) if match else None


def publication_paths(directory):
    if directory.name in ISSUE_DIRS and (directory.parent / "adapt-information.json").is_file():
        return directory.parent, directory, directory.name
    materials = directory / "torchnpu"
    if not materials.is_dir() and (directory / "pr-title.txt").is_file():
        materials = directory  # A pre-split torch_npu run resumes in its original layout.
    return directory, materials, "torchnpu"


def check_other_runs(run, slot, issue_url, fork, branch):
    for sibling in run.parent.iterdir():
        if sibling == run or not sibling.is_dir():
            continue
        for directory in (sibling, sibling / slot):
            for filename in ("publish-state.json", "pr.json"):
                path = directory / filename
                if not path.is_file():
                    continue
                record = read(path)
                if str(record.get("issue-url", "")).rstrip("/").lower() != issue_url.lower():
                    continue
                require(record.get("fork") and record.get("head"),
                        f"Cannot identify the fork branch managed by run {sibling.name}.")
                require((record["fork"].lower(), record["head"]) != (fork.lower(), branch),
                        f"This fork branch is already managed by run {sibling.name}. Resume that run.")


def source_path(run, basic, key):
    source = Path(basic[key])
    require(source.is_absolute() or (run.parent.name == "run_data" and run.parent.parent.name == "data"),
            f"Relative {key} requires the original data/run_data layout.")
    return (run.parent.parent.parent / source).resolve()


def npu_snapshot(run, npu):
    name = npu.get("snapshot")
    if not name:
        return {}
    path = (run / name).resolve()
    if not path.is_relative_to(run) or not path.is_file():
        return {}
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != npu.get("artifacts", {}).get(name):
        return {}
    try:
        snapshot = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return snapshot if isinstance(snapshot, dict) else {}


def tested_plugin_source(run, basic, selected=None, *, batch_apis=None, require_evidence=True):
    source = basic.get("last-torchnpu-wheel-sources", {}).get("opplugin", {}).get("source_diff")
    if not source:
        return None
    wheel_sha = Path(basic["last-torchnpu-wheel"]).parent.name
    unmatched = set(selected or ())
    stale = []
    seen = set()
    checked = 0
    for row in read(run / "api-loop/result.json")["results"]:
        api = row["api"]
        if batch_apis is not None and api not in batch_apis:
            continue
        require(api not in seen, f"本批有重复的 API 结果：{api}")
        seen.add(api)
        aliases = {api, row.get("database_api")}
        requested = aliases.intersection(selected or ())
        unmatched.difference_update(requested)
        npu = row.get("device_validation", {}).get("npu") or {}
        snapshot = npu_snapshot(run, npu)
        build = snapshot.get("build") or {}
        # --api scopes the plugin PR. Earlier implementations in the same wheel still need their own pass.
        if not (requested or row.get("adaptation") or build or (npu.get("snapshot") and not snapshot)):
            continue
        checked += 1
        tested = build.get("repositories", {}).get("opplugin", {}).get("source_diff") or {}
        if (row.get("execution") != "pass" or npu.get("execution") != "pass"
                or snapshot.get("api") != api or build.get("sha256") != wheel_sha
                or tested.get("base") != source["base"] or tested.get("sha256") != source["sha256"]):
            stale.append(api)
    missing = sorted(set(stale) | unmatched | ((batch_apis or set()) - seen))
    require(not missing, "以下 API 缺少最终 wheel 和插件补丁对应的 NPU 复测记录：" + "、".join(missing))
    require(checked or not require_evidence, "本批缺少最终 wheel 的 NPU 复测记录。")
    return source


def check_plugin_diff(repo, baseline, base_sha, code, work_commit=None, *, verified_tree=None):
    # When Step 3 inherited unpublished work, compare the actual batch patch
    # with the reviewed PR patch, including binary data and removed paths.
    ancestor = git(repo, "merge-base", "--is-ancestor", baseline, base_sha, check=False)
    require(ancestor.returncode in (0, 1), "Cannot resolve the Step 3 plugin baseline.")
    if not ancestor.returncode and not work_commit and not verified_tree:
        return
    if work_commit:
        require(re.fullmatch(r"[a-fA-F0-9]{40}", work_commit), "--work-commit requires a full op-plugin SHA.")
    parent = git(repo, "merge-base", base_sha, code).stdout.strip()
    if verified_tree:
        if work_commit:
            require(git(repo, "rev-parse", work_commit + "^{tree}").stdout.strip() == verified_tree,
                    "Original plugin work commit differs from the wheel's pre-build diff.")
        expected = reviewed_tree(repo, baseline, verified_tree, parent)
        require(git(repo, "rev-parse", code + "^{tree}").stdout.strip() == expected,
                "Plugin commit differs from the wheel's pre-build source.patch.")
        return
    if not work_commit:
        # A consolidated branch may have dropped inherited files outside the PR.
        paths = git(repo, "diff", "--no-renames", "--name-only", "-z", parent, code).stdout.rstrip("\0").split("\0")
        original = git(repo, "merge-base", baseline, base_sha).stdout.strip()
        if git(repo, "--literal-pathspecs", "diff", "--quiet", original, baseline, "--", *paths, check=False).returncode == 0:
            return
    def delta(start, end):
        diff = subprocess.run(["git", "-C", str(repo), "diff", "--no-color", "--no-ext-diff",
                               "--no-textconv", "--binary", "--no-renames", "--unified=0",
                               start, end, "--"], capture_output=True, timeout=90)
        require(diff.returncode == 0, "Cannot read the plugin commits used to verify the batch patch.")
        # Hunk positions and preimage blob IDs may differ after consolidating
        # onto upstream. Keep the file identity and the exact changed bytes.
        return [b"@@" if line.startswith(b"@@ ") else line for line in diff.stdout.split(b"\n")
                if not line.startswith(b"index ")]
    require(delta(baseline, work_commit or code) == delta(parent, code),
            "The reviewed op-plugin PR differs from this batch's changes. Isolate its patch; "
            "if consolidated onto upstream, pass the original Step 4 --work-commit.")


def live_receipt(record, *, opened=False, commit=None):
    url = receipt_url(record)
    pr = details(record["repository"], record["number"])
    expected = (record["repository"].lower(), record.get("base", "master"), record["fork"].lower(), record["head"])
    require(identity(pr) == expected and pr.get("html_url", "").lower() == url.lower(),
            "Remote PR identity differs from its receipt.")
    if opened:
        require(pr["state"] in ("open", "opened") and not pr.get("merged"), "PR is no longer open.")
    if commit:
        require(pr["head"]["sha"] == commit, "PR head changed; recheck the reviewed commit.")
    return pr


def compile_comments(repository, number):
    comments = {}
    page = 1
    while True:
        endpoint = f"repos/{repository}/pulls/{number}/comments?page={page}&per_page=100&direction=asc"
        notes = rows(json.loads(invoke("gitcode", "api", endpoint).stdout))
        ids = {str(note["id"]) for note in notes}
        require(not notes or ids.difference(comments), "PR comment pagination did not advance.")
        comments.update((str(note["id"]), note) for note in notes)
        if len(notes) < 100:
            return {key: note for key, note in comments.items()
                    if (note.get("body") or "").strip() == "compile" and not note.get("path")
                    and not note.get("position") and not note.get("in_reply_to_id")
                    and "diff" not in str(note.get("note_type") or note.get("comment_type")).lower()}
        page += 1


def ensure_compile(directory, receipt, sha, baseline):
    repository, number = receipt["repository"], receipt["number"]
    url = receipt_url(receipt)
    path = directory / "review-handling.json"
    ledger = read(path) if path.exists() else {}
    require(str(ledger.get("pr_url") or url).lower() == url.lower()
            and str(ledger.get("repository") or repository).lower() == repository.lower(),
            "Review ledger belongs to another PR.")
    commands = ledger.setdefault("commands", [])
    def matches(item):
        return (item.get("command") == "compile" and item.get("head_sha") == sha
                and (item.get("pr_url") or url).lower() == url.lower())
    live_receipt(receipt, opened=True, commit=sha)
    notes = compile_comments(repository, number)
    entries = [item for item in commands if matches(item)]
    for item in entries:
        if str(item.get("comment_id")) in notes:
            return
    if entries and "prior-comment-ids" in entries[-1]:
        baseline = entries[-1]["prior-comment-ids"]
    claimed = {str(c["comment_id"]) for c in commands if c.get("comment_id")}
    candidates = []
    ambiguous = []
    for key, note in notes.items():
        if key in claimed:
            continue
        revision = note.get("head_sha") or note.get("commit_id")
        if revision == sha or not revision and baseline is not None and key not in baseline:
            candidates.append(key)
        elif not revision and baseline is None:
            ambiguous.append(key)
    item = entries[-1] if entries else {"command": "compile", "pr_url": url, "head_sha": sha}
    if candidates:
        item.update(status="sent", comment_id=notes[candidates[-1]]["id"])
        if not entries:
            commands.append(item)
        save(path, ledger)
        return
    require(not ambiguous and not entries,
            "Cannot confirm which compile belongs to this head. Check the PR comments before sending again.")
    live_receipt(receipt, opened=True, commit=sha)
    item.update(status="pending", **{"prior-comment-ids": sorted(notes)})
    commands.append(item)
    save(path, ledger)
    response = invoke("gitcode", "pr", "comment", str(number), "-R", repository, "--body", "compile", "--json", check=False)
    try:
        result = json.loads(response.stdout)
    except ValueError:
        result = {}
    if rejected_create(response, result):
        commands.remove(item)
        save(path, ledger)
        raise PublishError("Compile comment rejected. Correct the error before retrying.")
    after = compile_comments(repository, number)
    sent = [note for key, note in after.items() if key not in notes]
    require(sent, "Compile was submitted but has not been read back. Resume this PR to verify it.")
    live_receipt(receipt, opened=True, commit=sha)
    comment_id = result.get("id") if isinstance(result, dict) else None
    if comment_id is not None:
        require(str(comment_id) in {str(note["id"]) for note in sent}, "Compile comment ID not visible on readback.")
    item.update(status="sent", comment_id=comment_id if comment_id is not None else sent[-1]["id"])
    save(path, ledger)


def companion_body(body, own_issue, companion, label):
    heading = re.search(r"(?m)^#{1,6}[ \t]*【合入来源】[ \t]*\r?$", body)
    require(heading, "PR body is missing the 合入来源 section.")
    end = re.search(r"(?m)^#{1,6}\s+【", body[heading.end():])
    stop = heading.end() + end.start() if end else len(body)
    section = body[heading.end():stop]
    require(own_issue.lower() in issue_urls(section), "合入来源 must contain this repository's issue.")
    if re.search(re.escape(companion) + r"(?![\w/-])", section, re.I):
        return body
    line = next(line for line in section.splitlines(True) if own_issue.lower() in line.lower())
    pos = heading.end() + section.index(line) + len(line.rstrip("\r\n"))
    return body[:pos] + "\n配套 " + label + " PR：" + companion + body[pos:]


def partner_materials(run, slot, repository):
    other = "torchnpu" if slot == "opplugin" else "opplugin"
    for directory in (run / other, run):
        path = directory / "pr.json"
        if not path.exists():
            continue
        record = read(path)
        if record["repository"].lower() != repository.lower():
            require(record.get("run-id", run.name) == run.name, "Companion receipt belongs to another run.")
            receipt_url(record)
            return directory, record
    return None, None


def sync_partner(directory, record, own_url, label, staging):
    pr = live_receipt(record)
    previous_body = pr["body"]
    updated = companion_body(pr["body"], record["issue-url"], own_url, label)
    if updated != pr["body"]:
        require(pr["state"] in ("open", "opened") and not pr.get("merged"), "Cannot edit the closed companion PR.")
        staged = Path(staging) / "companion.md"
        staged.write_bytes(updated.encode("utf-8"))
        invoke("gitcode", "pr", "edit", str(record["number"]), "-R", record["repository"],
               "--body-file", str(staged), "--json")
        pr = live_receipt(record)
        require(companion_body(pr["body"], record["issue-url"], own_url, label) == pr["body"],
                "Companion link missing after updating PR body.")
    path = directory / "publish-state.json"
    state = read(path) if path.exists() else {}
    draft = directory / "pr-body.md"
    local = draft.read_text(encoding="utf-8-sig") if draft.exists() else previous_body
    if body_hash(local) == state.get("body-sha256") or local == previous_body:
        local = pr["body"]
    else:
        # The other half of a review fix may already have a new, unpublished draft.
        local = companion_body(local, record["issue-url"], own_url, label)
    atomic_text(draft, local)
    if path.exists():
        state["body-sha256"] = body_hash(pr["body"])
        save(path, state)


def body_hash(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def sync_pr_links(run):
    with file_lock(run / ".publish-pr.lock", wait=True), TemporaryDirectory() as staging:
        branch = read(run / "adapt-information.json")["development-branch"]
        plugin_dir = run / "opplugin"
        plugin = read(plugin_dir / "pr.json")
        torch_dir, torch = partner_materials(run, "opplugin", plugin["repository"])
        require(torch and all(r["head"] == branch and r.get("run-id", run.name) == run.name
                              for r in (torch, plugin)), "Missing matching companion PR receipts.")
        live_receipt(torch)
        live_receipt(plugin)
        sync_partner(plugin_dir, plugin, receipt_url(torch), "torch_npu", staging)
        sync_partner(torch_dir, torch, receipt_url(plugin), "op-plugin", staging)


def release_unused_plugin_branch(run, parent, branch):
    if run.parent.name != "run_data" or run.parent.parent.name != "data":
        return
    root = run.parent.parent.parent
    with locked(root / "data/source_code/.torchnpu-source.lock"):
        path = run / "adapt-information.json"
        adapt = read(path)
        control = adapt.get("git-control", {})
        progress = control.get("op-plugin", {})
        baseline = control.get("op-plugin-commit", "")
        if (adapt.get("publish-repositories") != ["torchnpu"] or adapt.get("development-branch") != branch
                or adapt.get("withdrawing-api") or control.get("branch") != branch
                or not progress.get("checkout-done") or progress.get("mainline") in (None, branch)
                or not re.fullmatch("[0-9a-f]{40}", baseline)):
            return
        basic = read(run / "basic_information.json")
        if parent != source_path(run, basic, "torch_npu_latest_source"):
            return
        repo = plugin_repository(root, parent, basic)
        ref = "refs/heads/" + branch
        tip = git(repo, "rev-parse", "--verify", "--quiet", ref, check=False).stdout.strip()
        if tip != baseline:
            return
        current = git(repo, "branch", "--show-current").stdout.strip()
        retry = not current and progress.get("released-commit") == baseline
        if (current != branch and not retry) or operation_paths(repo):
            return
        if (git(repo, "rev-parse", "HEAD").stdout.strip() != baseline
                or git(repo, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none").stdout):
            return
        # An inherited merge may be reachable only through this batch's branch.
        anchors = git(repo, "for-each-ref", "--contains", baseline, "--format=%(refname)",
                      "refs/heads", "refs/remotes", "refs/tags").stdout.splitlines()
        if not any(other != ref for other in anchors):
            return
        # Save before detaching so an interrupted release can safely resume.
        progress["released-commit"] = baseline
        save(path, adapt)
        if current:
            git(repo, "checkout", "--detach", baseline)
        git(repo, "branch", "-d", "--", branch)


def publish(args):
    run, _, _ = publication_paths(args.run_dir.resolve())
    with file_lock(run / ".publish-pr.lock", wait=True), file_lock(run / ".op-plugin-build.lock", wait=True):
        require(not (run / "opplugin/pending-build.json").exists(),
                "Run op_plugin_build_diff.py --run-dir for this batch before committing and publishing.")
        return _publish(args)



def _publish(args):
    run, materials, target_repo = publication_paths(args.run_dir.resolve())
    adapt = read(run / "adapt-information.json")
    basic_file = run / "basic_information.json"
    basic = read(basic_file) if basic_file.exists() else {}
    if (args.run_dir.resolve() == run and args.source and basic.get("op_plugin_source")
            and (Path(basic["op_plugin_source"]).is_absolute() or run.parent.name == "run_data" and run.parent.parent.name == "data")
            and args.source.resolve() == source_path(run, basic, "op_plugin_source")):
        materials, target_repo = run / "opplugin", "opplugin"
    plan = adapt.get("publish-repositories")
    if plan is not None:
        require(isinstance(plan, list) and target_repo in plan and all(s in REPOSITORY_DIRS for s in plan),
                "Repository is outside this run's publish-repositories.")
    plugin = target_repo == "opplugin"
    repo = args.source.resolve() if args.source else source_path(
        run, basic, "op_plugin_source" if plugin else "torch_npu_latest_source")
    if plugin:
        require(Path(git(repo, "rev-parse", "--show-toplevel").stdout.strip()).resolve() == repo,
                "op_plugin_source must point to the plugin checkout itself.")
    upstream = slug(git(repo, "config", "--get", "remote.upstream.url").stdout)
    # Multiple configured push destinations can have side effects outside the fork.
    push_urls = git(repo, "config", "--get-all", "remote.origin.pushurl", check=False)
    require(push_urls.returncode in (0, 1), "Cannot read origin push URL.")
    urls = push_urls.stdout.splitlines() or git(repo, "config", "--get-all", "remote.origin.url").stdout.splitlines()
    require(len(urls) == 1, "Expected a single fork for origin.")
    fork = slug(urls[0])
    config = basic.get("preparation_config", {})
    configured_fork = config.get("op_plugin_fork_repo" if plugin else "torch_npu_fork_repo")
    if configured_fork:
        require(fork.lower() == slug(configured_fork).lower(), "Origin push target differs from the fork in the handoff.")
    require(fork.lower() != upstream.lower(), "origin must be the fork; upstream is the target.")
    if config.get("torch_npu_repo"):
        is_torch = slug(config["torch_npu_repo"]).casefold() == upstream.casefold()
        require(is_torch != plugin, "The selected checkout upstream differs from the target repository.")
    branch = adapt["development-branch"]
    base = args.base
    if not base:
        for filename in ("pr.json", "publish-state.json"):
            base = issue_record(materials, run, upstream, filename).get("base")
            if base:
                break
        if not base:
            default = git(repo, "symbolic-ref", "--quiet", "refs/remotes/upstream/HEAD", check=False).stdout.strip()
            require(default.startswith("refs/remotes/upstream/") or not plugin,
                    "Cannot identify the plugin target branch; specify --base.")
            base = default.removeprefix("refs/remotes/upstream/") or "master"
    for ref in (branch, base):
        git(repo, "check-ref-format", "--branch", ref)
    code = args.commit.lower()
    require(re.fullmatch("[a-f0-9]{40}", code), "Supply the full reviewed commit SHA.")
    require(git(repo, "branch", "--show-current").stdout.strip() == branch, "Checkout differs from the handoff branch.")
    require(git(repo, "rev-parse", "HEAD").stdout.strip() == code, "HEAD differs from the reviewed commit.")
    if not plugin and basic.get("op_plugin_source") and (repo / OP_PLUGIN / ".git").exists():
        require_clean(repo, parent=True)
    else:
        require(not git(repo, "status", "--porcelain=v1", "--untracked-files=all").stdout, "Commit reviewed task changes before publishing.")
    if plugin:
        baseline = adapt.get("git-control", {}).get("op-plugin-commit", "")
        require(re.fullmatch(r"[a-fA-F0-9]{40}", baseline), "Missing Step 3 git-control.op-plugin-commit.")
        changed = git(repo, "diff", "--quiet", baseline, code, "--", check=False)
        require(changed.returncode in (0, 1), "Cannot compare the reviewed plugin tree to its Step 3 baseline.")
        if changed.returncode == 0:
            require(not any(issue_record(materials, run, upstream, name) for name in ("publish-state.json", "pr.json")),
                    "This run already started a plugin publication. Resume with its reviewed commit.")
            require(plan is None, "publish-repositories includes opplugin but the reviewed tree has no plugin changes. "
                    "Recheck the Step 4 handoff before publishing.")
            return "本批没有 op-plugin 改动，跳过插件发布。"
    issue = issue_record(materials, run, upstream)
    require(issue, f"Missing issue receipt for {upstream} in {materials}/issue.json.")
    number = int(issue["number"])
    issue_url = issue["url"].rstrip("/")
    require(issue_url.lower() == f"https://gitcode.com/{upstream}/issues/{number}".lower()
            and upstream.lower() == issue["repository"].lower(), "Issue and upstream repository differ.")
    drafts = materials
    if (not plugin and args.run_dir.resolve() == run and not (materials / "pr-title.txt").exists()
            and not (materials / "pr-body.md").exists()):
        drafts = run  # An earlier run can have a scoped issue and both drafts at the root.
    title = (drafts / "pr-title.txt").read_text(encoding="utf-8-sig").strip()
    body_path = drafts / "pr-body.md"
    body = body_path.read_text(encoding="utf-8-sig")
    require(title and "\n" not in title and body.strip(), "Supply a one-line title and a nonempty PR body.")
    require(issue_url.lower() in issue_urls(body), "PR body must link the handoff issue using its full URL.")
    verification = (run / args.verification).resolve()
    require(verification.is_file(), "Missing verification handoff; supply --verification PATH if needed.")
    target = upstream, base, fork, branch
    state_path = materials / "publish-state.json"
    key = {"repository": upstream, "base": base, "fork": fork, "head": branch, "issue-url": issue_url}

    with issue_lock(run, issue_url.lower()), TemporaryDirectory() as staging:
        require(adapt == read(run / "adapt-information.json") and not adapt.get("withdrawing-api"),
                "Task scope changed; finish withdrawal and review the current handoff.")
        state = issue_record(materials, run, upstream, "publish-state.json")
        record = issue_record(materials, run, upstream, "pr.json")
        partner_dir, partner = partner_materials(run, target_repo, upstream)
        require(not (plan and plugin and "torchnpu" in plan and not partner),
                "Publish this batch's torch_npu PR before op-plugin.")
        if partner:
            require(partner["head"] == branch, "Companion branch differs from the handoff.")
            live_receipt(partner)
        tasks = adapt.get("task-branches")
        api_tasks = [t[6:] for t in tasks or () if t.startswith("adapt-")]
        selected = None
        if plugin:
            selected = getattr(args, "api", None) or state.get("apis") or (list(record.get("api-status", {})) if api_tasks else [])
            if not selected and api_tasks:
                require(len(api_tasks) == 1, "Specify --api for each API affected by the op-plugin changes.")
                selected = api_tasks
            require(not selected or api_tasks, "Plugin API scope is absent from this batch's task-branches.")
        retained = delivery_status(run, adapt, selected=selected or None)
        batch_apis = set(api_tasks) if tasks is not None else None
        source = tested_plugin_source(run, basic, selected, batch_apis=batch_apis,
                                      require_evidence=plugin or bool(plan and "opplugin" in plan))
        if adapt.get("withdrawn-apis"):
            require(retained, "No retained API status to publish after withdrawal.")
        check_other_runs(run, target_repo, issue_url, fork, branch)
        for prior in (state, record):
            if prior:
                require(all(prior.get(k) == v for k, v in key.items()), "Publication identity changed. Inspect the existing record.")
        known = state.get("number") or record.get("number")
        if state.get("number") and record.get("number"):
            require(int(state["number"]) == int(record["number"]), "Saved PR numbers disagree.")
        if state.get("create_pending") and not state.get("create_rejection_http"):
            require(state.get("commit") == code, "Recover the previous create before publishing a different commit.")
        invoke("gitcode", "auth", "status")
        pr = find_pr(target, issue_url, known)
        require(pr or not state.get("create_pending") or state.get("create_rejection_http") in (401, 403, 422),
                "Previous create is pending confirmation. Same search returned no PR. No second create was sent.")
        if pr and state.get("body-sha256") == body_hash(body):
            body = pr["body"]
        if partner:
            body = companion_body(body, issue_url, receipt_url(partner), "torch_npu" if plugin else "op-plugin")
        if pr:
            check_relation(upstream, pr["number"], number)
        git(repo, "fetch", "--no-tags", "upstream", f"refs/heads/{base}")
        base_sha = git(repo, "rev-parse", "FETCH_HEAD").stdout.strip()
        check_single_commit(repo, base_sha, code)
        filenames = set(git(repo, "diff", "--name-only", "-z", "--find-renames",
                            f"{base_sha}...{code}").stdout.rstrip("\0").split("\0"))
        require(filenames != {""}, "Reviewed commit has no changes against the target.")
        if plugin:
            verified_tree = None
            if source:
                require(source["base"] == baseline, "Plugin patch baseline differs from Step 3.")
                verified_tree, _ = saved_trees(repo, run, source)
            check_plugin_diff(repo, baseline, base_sha, code, getattr(args, "work_commit", None),
                              verified_tree=verified_tree)
        try:
            template = None if plugin else api_template(run, adapt, basic, verification)
            if plugin or template:
                upstream_template = git(repo, "show", f"{base_sha}:.gitcode/PULL_REQUEST_TEMPLATE.md", check=False)
                layout = upstream_template.stdout if upstream_template.returncode == 0 else None
                if plugin:
                    layout = layout or (Path(__file__).resolve().parents[1] / "templates/pr-template.md").read_text(encoding="utf-8")
                    sections = validate_layout(body, layout)
                    require(issue_url.lower() in issue_urls(sections["合入来源"]), "Missing plugin issue in 合入来源.")
                else:
                    validate_api_body(body, template, filenames, layout,
                                      Path(__file__).resolve().parents[1] / "data/api-support.sqlite3")
        except ValueError as error:
            raise PublishError(f"PR 草稿格式错误：{error}") from error
        # Always send the exact content checked here, even if another process edits the run draft.
        body_path = Path(staging) / "pr-body.md"
        body_path.write_bytes(body.encode("utf-8"))
        if plugin and selected:
            torch = source_path(run, basic, "torch_npu_latest_source")
            torch_commit = git(torch, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}").stdout.strip()
            check_gpu_evidence(run, torch, torch_commit, verification, set(),
                               sections["功能验证"], selected=retained)
            state["apis"] = list(selected)
        elif not plugin:
            check_gpu_evidence(run, repo, code, verification, filenames, body)
        if (state.get("compile-head") != code
                or pr and pr["head"]["sha"] != code and ref_sha(repo, urls[0], branch) != code):
            if not pr:
                before = []
            elif pr["head"]["sha"] != code:
                before = sorted(compile_comments(upstream, pr["number"]))
            else:
                before = None  # Existing head from an earlier publisher, without a push boundary.
            state.update({"compile-head": code, "compile-before": before})
        state.update(key, commit=code)
        save(state_path, state)
        push_reviewed(repo, urls[0], branch, code, pr, getattr(args, "expected_head", None))
        require(ref_sha(repo, urls[0], branch) == code, "Remote fork does not point to the reviewed commit.")
        if not pr:
            state["create_pending"] = True
            state.pop("create_rejection_http", None)
            save(state_path, state)
            rejection = None
            try:
                p = invoke("gitcode", "pr", "create", "-R", upstream, "--fork", fork, "--head", branch,
                           "--base", base, "--title", title, "--body-file", str(body_path), "--json", check=False)
                try:
                    response = json.loads(p.stdout)
                except ValueError:
                    response = {}
                rejection = rejected_create(p, response)
                if rejection:
                    state["create_rejection_http"] = rejection
                    save(state_path, state)
                if isinstance(response, dict) and str(response.get("number", "")).isdigit():
                    state["number"] = int(response["number"])
                    save(state_path, state)
            except subprocess.TimeoutExpired:
                pass  # The server may already have created it.
            pr = find_pr(target, issue_url, state.get("number"))
            if not pr and rejection:
                state.update(create_pending=False, create_rejection_http=rejection)
                save(state_path, state)
                raise PublishError(f"Create rejected (HTTP {rejection}); no matching PR found. Correct the rejection and retry.")
            require(pr, "Create result is uncertain. Run again to reconcile; a retry will not create a duplicate.")
        state.update(number=int(pr["number"]), create_pending=False)
        save(state_path, state)
        pr = find_pr(target, issue_url, state["number"])
        require(pr and pr["head"]["sha"] == code,
                "PR head has not reached the reviewed commit; retry after the platform updates.")
        if pr.get("title") != title or pr["body"].strip() != body.strip():
            invoke("gitcode", "pr", "edit", str(pr["number"]), "-R", upstream, "--title", title,
                   "--body-file", str(body_path), "--json")
        pr = find_pr(target, issue_url, state["number"])
        require(pr["head"]["sha"] == code and pr["title"] == title and pr["body"].strip() == body.strip(),
                "PR readback differs from reviewed commit, title or body.")
        check_relation(upstream, pr["number"], number, establish=True)
        require(remote_files(upstream, pr) == filenames, "PR file list differs from reviewed diff.")
        url = pr["html_url"]
        require(isinstance(url, str) and url.lower() == f"https://gitcode.com/{upstream}/merge_requests/{pr['number']}".lower(),
                "PR URL does not match the target repository and number.")
        receipt = dict(record, **key)
        receipt.update({"status": "created", "number": int(pr["number"]), "url": url, "commit": code,
                        "remote-sha": code, "run-id": run.name, "verification": str(args.verification),
                        "api-status": retained})
        register_receipt(run, receipt, directory=materials)
        atomic_text(drafts / "pr-body.md", pr["body"])
        state["body-sha256"] = body_hash(pr["body"])
        save(state_path, state)
        ensure_compile(materials, receipt, code, state.get("compile-before"))
        if partner:
            sync_partner(partner_dir, partner, url, "op-plugin" if plugin else "torch_npu", staging)
    if not plugin and plan == ["torchnpu"] and not partner and not (run / "opplugin/publish-state.json").exists():
        release_unused_plugin_branch(run, repo, branch)
    return url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sync-pr-links", type=Path, metavar="RUN_DIR",
                      help="Resume body cross-links using two published receipts.")
    mode.add_argument("--ensure-compile", type=Path, metavar="PR_JSON",
                      help="Recover the initial compile for the verified --expected-head.")
    mode.add_argument("--run-dir", type=Path,
                        help="Step 4 repository materials: RUN_DIR/torchnpu or RUN_DIR/opplugin. Batch root defaults to torch_npu.")
    parser.add_argument("--commit", help="Full SHA recorded when the development changes were reviewed.")
    parser.add_argument("--expected-head", help="Full remote PR head SHA verified before starting this update.")
    parser.add_argument("--base", help="Target branch (default: the selected upstream's default branch).")
    parser.add_argument("--api", action="append", help="API in the Step 4 op-plugin handoff; repeat for each affected API.")
    parser.add_argument("--work-commit", help="Original plugin work SHA before consolidating inherited changes, if needed.")
    parser.add_argument("--source", type=Path, help="Source checkout if handoff paths moved.")
    parser.add_argument("--verification", type=Path, default=Path("api-loop/result.json"),
                        help="Existing verification record, relative to --run-dir or absolute.")
    args = parser.parse_args()
    try:
        if args.sync_pr_links:
            sync_pr_links(args.sync_pr_links.resolve())
        elif args.ensure_compile:
            path = args.ensure_compile.resolve()
            if path.name != "pr.json" or not re.fullmatch("[a-fA-F0-9]{40}", args.expected_head or ""):
                parser.error("--ensure-compile requires pr.json and the verified --expected-head SHA")
            run, _, _ = publication_paths(path.parent)
            with file_lock(run / ".publish-pr.lock", wait=True):
                state_path = path.with_name("publish-state.json")
                state = read(state_path) if state_path.exists() else {}
                sha = args.expected_head.lower()
                before = state.get("compile-before") if state.get("compile-head") == sha else None
                ensure_compile(path.parent, read(path), sha, before)
        else:
            if not args.commit:
                parser.error("publication requires --commit")
            print(publish(args))
    except (PublishError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        message = "Command timed out; retry to check remote state." if isinstance(error, subprocess.TimeoutExpired) else str(error)
        parser.exit(1, message + "\n")


if __name__ == "__main__":
    main()
