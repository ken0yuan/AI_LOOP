import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pr_tracking
import publish_pr as pub
from op_plugin_build_diff import capture, prepare


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


class RepositoryPublication(unittest.TestCase):
    """Real local repos and forks, with GitCode requests served in memory."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "data/run_data/batch"
        self.torch = self.root / "torch_npu"
        self.plugin = self.torch / "third_party/op-plugin"
        self.torch.mkdir()
        self.plugin.mkdir(parents=True)
        self.branch = "adapt-shared"
        self.remotes = {}
        self.heads = {}
        self.prs = {}
        self.linked = set()
        self.creates = []
        self.lost_response = False
        self.issue = {slot: f"https://gitcode.com/org/{slot}/issues/7" for slot in pub.ISSUE_DIRS}
        for slot, repo, base in (("opplugin", self.plugin, "main"), ("torchnpu", self.torch, "master")):
            git(repo, "init", "-q", "-b", base)
            git(repo, "config", "user.name", "Test")
            git(repo, "config", "user.email", "test@example.com")
            git(repo, "config", "commit.gpgsign", "false")
            for remote, owner in (("upstream", "org"), ("origin", "dev")):
                bare = self.root / (slot + "-" + remote + ".git")
                git(self.root, "init", "-q", "--bare", "-b", base, str(bare))
                url = f"https://gitcode.com/{owner}/{slot}"
                git(repo, "config", "url." + bare.as_uri() + ".insteadOf", url)
                git(repo, "remote", "add", remote, url)
                self.remotes[slot, remote] = bare
            if slot == "torchnpu":
                git(repo, "update-index", "--add", "--cacheinfo", f"160000,{self.baseline},third_party/op-plugin")
            git(repo, "commit", "-qm", "base", "--allow-empty")
            git(repo, "push", "-q", "upstream", base)
            git(repo, "symbolic-ref", "refs/remotes/upstream/HEAD", "refs/remotes/upstream/" + base)
            git(repo, "checkout", "-qb", self.branch)
            if slot == "opplugin":
                self.baseline = git(repo, "rev-parse", "HEAD")
            filename = "kernel.cpp" if slot == "opplugin" else "test.py"
            (repo / filename).write_text("new\n")
            git(repo, "add", filename)
            git(repo, "commit", "-qm", "batch")
            self.heads[slot] = git(repo, "rev-parse", "HEAD")
            folder = self.run / slot
            folder.mkdir(parents=True)
            pub.save(folder / "issue.json", {"number": 7, "repository": "org/" + slot, "url": self.issue[slot]})
            (folder / "pr-title.txt").write_text(slot + " changes")
            (folder / "pr-body.md").write_text(self.body(slot), encoding="utf-8")
        pub.save(self.run / "basic_information.json", {
            "torch_npu_latest_source": "torch_npu", "op_plugin_source": "torch_npu/third_party/op-plugin",
            "preparation_config": {"torch_npu_repo": "https://gitcode.com/org/torchnpu",
                                   "torch_npu_fork_repo": "https://gitcode.com/dev/torchnpu",
                                   "op_plugin_fork_repo": "https://gitcode.com/dev/opplugin"}})
        pub.save(self.run / "adapt-information.json", {
            "development-branch": self.branch, "git-control": {"op-plugin-commit": self.baseline},
            "adapt-plan": {"step1": {"agentname": "other"}}, "task-branches": ["adapt-A", "adapt-B"],
            "api-status": {"A": "支持", "B": "支持"}})
        (self.run / "api-loop").mkdir()
        self.result = self.run / "api-loop/result.json"
        pub.save(self.result, {"results": [dict(api=n, status="支持", next_step="step4", execution="pass",
                                               test_files=["test.py"] if n == "B" else []) for n in ("A", "B")]})
        self.comments = {slot: [] for slot in pub.REPOSITORY_DIRS}
        self.original_invoke = pub.invoke
        mock = patch.object(pub, "invoke", side_effect=self.invoke)
        mock.start()
        self.addCleanup(mock.stop)

    def body(self, slot):
        if slot == "torchnpu":
            return "# 【合入来源】\n" + self.issue[slot] + "\n# 【功能验证】\n| GPU RTX | 待验证 |"
        template = (Path(pub.__file__).resolve().parents[1] / "templates/pr-template.md").read_text(encoding="utf-8")
        parts = template.split("# 【")[1:]
        sections = []
        for section in parts:
            heading, content = section.split("】", 1)
            text = "\n".join(s for s in content.splitlines() if s.startswith("- ["))
            if heading == "合入来源":
                text += "\n" + self.issue[slot]
            elif heading == "功能验证":
                text = "GPU 待验证"
            sections.append("# 【" + heading + "】\n" + (text or "已核对") + "\n")
        return "\n".join(sections)

    def invoke(self, tool, *args, **kwargs):
        if tool != "gitcode":
            return self.original_invoke(tool, *args, **kwargs)
        value = None
        if args[0] == "auth":
            pass
        elif args[0] == "api":
            _, _, slot, kind, number, query = args[1].split("/")
            if query.startswith("comments?"):
                value = self.comments[slot]
            elif query == "pull_requests":
                value = [{"number": 20}] if slot in self.linked else []
            elif query == "issues":
                if "--method" in args:
                    self.assertEqual(json.loads(kwargs["stdin"]), [7])
                    self.linked.add(slot)
                value = [{"number": 7}] if slot in self.linked else []
            else:
                self.assertTrue(query.startswith("files?"))
                value = [{"filename": "kernel.cpp" if slot == "opplugin" else "test.py"}]
        else:
            slot = args[args.index("-R") + 1].split("/")[1]
            if args[:2] == ("pr", "list"):
                value = [{"number": 20}] if slot in self.prs else []
            elif args[:2] == ("pr", "create"):
                self.creates.append(slot)
                self.prs[slot] = dict(number=20, state="open", changed_files=1,
                    head={"repo": {"full_name": "dev/" + slot}, "ref": self.branch,
                          "sha": git(self.remotes[slot, "origin"], "rev-parse", self.branch)},
                    base={"repo": {"full_name": "org/" + slot}, "ref": args[args.index("--base") + 1]},
                    html_url=f"https://gitcode.com/org/{slot}/merge_requests/20",
                    title=args[args.index("--title") + 1],
                    body=Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8"))
                if self.lost_response:
                    raise OSError("simulated interruption after remote create")
                value = self.prs[slot]
            elif args[:2] == ("pr", "view"):
                self.prs[slot]["head"]["sha"] = git(self.remotes[slot, "origin"], "rev-parse", self.branch)
                value = self.prs[slot]
            elif args[:2] == ("pr", "edit"):
                self.prs[slot]["body"] = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
                if "--title" in args:
                    self.prs[slot]["title"] = args[args.index("--title") + 1]
            elif args[:2] == ("pr", "comment"):
                note = {"id": len(self.comments[slot]) + 1, "body": args[args.index("--body") + 1]}
                self.comments[slot].append(note)
                value = note
            else:
                self.fail(args)
        return subprocess.CompletedProcess(args, 0, json.dumps(value), "")

    def publish(self, slot, apis=None, expected=None):
        return pub.publish(SimpleNamespace(run_dir=self.run / slot, source=None, base=None,
            commit=self.heads[slot], verification="api-loop/result.json", api=apis, expected_head=expected))

    def test_publication_checks_the_tested_source_patch_before_push(self):
        kernel = self.plugin / "kernel.cpp"
        original = kernel.read_bytes()
        generated = original + b"// generated\n"
        with capture(self.run, self.plugin, self.branch, self.heads["opplugin"], self.baseline) as source:
            kernel.write_bytes(generated)
        wheel = "a" * 64
        basic = pub.read(self.run / "basic_information.json")
        basic.update({"last-torchnpu-wheel": f"wheels/{wheel}/torch_npu.whl",
                      "last-torchnpu-wheel-sources": {"opplugin": {"source_diff": source}}})
        pub.save(self.run / "basic_information.json", basic)
        snap = self.run / "api-loop/snapshot.json"
        pub.save(snap, {"api": "B", "build": {"sha256": wheel, "repositories": {"opplugin": {"source_diff": source}}}})
        name = snap.relative_to(self.run).as_posix()
        results = pub.read(self.result)
        results["results"][1]["device_validation"] = {"npu": {"execution": "pass", "snapshot": name,
            "artifacts": {name: hashlib.sha256(snap.read_bytes()).hexdigest()}}}
        pub.save(self.result, results)
        with self.assertRaisesRegex(pub.PublishError, "before committing"):
            self.publish("torchnpu")
        prepare(self.run)
        self.publish("torchnpu")
        for content in (generated, original):
            kernel.write_bytes(content)
            git(self.plugin, "add", "kernel.cpp")
            git(self.plugin, "commit", "--amend", "--no-edit", "-q")
            self.heads["opplugin"] = git(self.plugin, "rev-parse", "HEAD")
            if content == generated:
                with self.assertRaisesRegex(pub.PublishError, "pre-build source.patch"):
                    self.publish("opplugin", ["B"])
                self.assertEqual(self.creates, ["torchnpu"])
                self.assertEqual(git(self.remotes["opplugin", "origin"], "branch", "--list"), "")
            else:
                self.publish("opplugin", ["B"])
        self.assertEqual(self.creates, ["torchnpu", "opplugin"])

    def test_final_wheel_required_for_both_apis_before_either_push(self):
        kernel = self.plugin / "kernel.cpp"
        kernel.write_text("int api_a() { return 10; }\nint api_b() { return 0; }\n")
        with capture(self.run, self.plugin, self.branch, self.heads["opplugin"], self.baseline) as first:
            pass
        prepare(self.run)
        kernel.write_text("int api_a() { return 10; }\nint api_b() { return 20; }\n")
        with capture(self.run, self.plugin, self.branch, self.heads["opplugin"], self.baseline) as final:
            pass
        basic_path = self.run / "basic_information.json"
        pub.save(basic_path, {**pub.read(basic_path), "last-torchnpu-wheel": f"wheels/{'b' * 64}/torch_npu.whl",
                              "last-torchnpu-wheel-sources": {"opplugin": {"source_diff": final}}})
        prepare(self.run)
        git(self.plugin, "add", "kernel.cpp")
        git(self.plugin, "commit", "--amend", "--no-edit", "-q")
        self.heads["opplugin"] = git(self.plugin, "rev-parse", "HEAD")
        plan_path = self.run / "adapt-information.json"
        plan = pub.read(plan_path)
        pub.save(plan_path, {**plan, "publish-repositories": ["torchnpu", "opplugin"]})
        results = pub.read(self.result)
        a, b = results["results"]
        a["adaptation"] = {"attempt": 1}

        def record(row, wheel, source):
            api = row["api"]
            name = f"api-loop/{api}-{wheel[0]}-{source['sha256'][:8]}.json"
            snap = self.run / name
            pub.save(snap, {"api": api, "build": {"sha256": wheel, "repositories": {"opplugin": {"source_diff": source}}}})
            row["device_validation"] = {"npu": {"execution": "pass", "snapshot": name,
                "artifacts": {name: hashlib.sha256(snap.read_bytes()).hexdigest()}}}
            pub.save(self.result, results)

        record(b, "b" * 64, final)
        record(a, "a" * 64, first)
        with self.assertRaisesRegex(pub.PublishError, "NPU 复测记录：A"):
            self.publish("torchnpu")
        pub.save(plan_path, {**plan, "publish-repositories": ["opplugin"]})
        for selected in (["A", "B"], ["B"]):
            with self.assertRaisesRegex(pub.PublishError, "NPU 复测记录：A"):
                self.publish("opplugin", selected)
        pub.save(plan_path, {**plan, "publish-repositories": ["torchnpu", "opplugin"]})
        # An incorrect patch or B's snapshot also cannot certify A.
        record(a, "a" * 64, final)
        with self.assertRaisesRegex(pub.PublishError, "NPU 复测记录：A"):
            self.publish("torchnpu")
        record(a, "b" * 64, first)
        with self.assertRaisesRegex(pub.PublishError, "NPU 复测记录：A"):
            self.publish("torchnpu")
        del a["device_validation"]
        pub.save(self.result, results)
        with self.assertRaisesRegex(pub.PublishError, "NPU 复测记录：A"):
            self.publish("torchnpu")
        a["device_validation"] = b["device_validation"]
        pub.save(self.result, results)
        with self.assertRaisesRegex(pub.PublishError, "NPU 复测记录：A"):
            self.publish("torchnpu")
        self.assertEqual(self.creates, [])
        for slot in ("torchnpu", "opplugin"):
            self.assertEqual(git(self.remotes[slot, "origin"], "branch", "--list"), "")
        record(a, "b" * 64, final)
        self.publish("torchnpu")
        self.publish("opplugin", ["A", "B"])
        self.assertEqual(self.creates, ["torchnpu", "opplugin"])

    def test_publish_pair_and_recover_plugin_after_remote_create(self):
        self.publish("torchnpu")
        torch_record = (self.run / "torchnpu/pr.json").read_bytes()
        self.prs["torchnpu"]["body"] += "\nmaintainer edit"
        self.lost_response = True
        with self.assertRaisesRegex(OSError, "interruption"):
            self.publish("opplugin", ["B"])
        self.assertTrue(pub.read(self.run / "opplugin/publish-state.json")["create_pending"])
        self.assertFalse((self.run / "opplugin/pr.json").exists())
        self.lost_response = False
        self.publish("opplugin")
        self.assertEqual(self.creates, ["torchnpu", "opplugin"])
        self.assertEqual(self.linked, set(pub.ISSUE_DIRS))
        self.assertEqual(torch_record, (self.run / "torchnpu/pr.json").read_bytes())
        for slot, base in (("torchnpu", "master"), ("opplugin", "main")):
            record = pub.read(self.run / slot / "pr.json")
            self.assertEqual((record["number"], record["issue-url"], record["base"], record["remote-sha"]),
                             (20, self.issue[slot], base, self.heads[slot]))
        self.assertEqual(pub.read(self.run / "opplugin/pr.json")["api-status"], {"B": "支持"})
        self.assertFalse((self.run / "pr.json").exists())
        data = self.run.parent.parent
        index = pr_tracking.load_index(data)
        self.assertEqual(set(index), {pr["html_url"] for pr in self.prs.values()})
        self.assertEqual({entry["run_data"] for entry in index.values()}, {"data/run_data/batch"})
        for slot, other in (("torchnpu","opplugin"), ("opplugin","torchnpu")):
            body = (self.run / slot / "pr-body.md").read_text(encoding="utf-8")
            self.assertIn(self.prs[other]["html_url"], body)
            self.assertEqual(body, self.prs[slot]["body"])
            self.assertEqual(len(self.comments[slot]), 1)
        self.assertIn("maintainer edit", self.prs["torchnpu"]["body"])
        self.publish("torchnpu")
        self.assertEqual(len(self.comments["torchnpu"]), 1)
        previous = self.heads["opplugin"]
        (self.plugin / "kernel.cpp").write_text("review fix\n")
        git(self.plugin, "commit", "-qa", "--amend", "--no-edit")
        self.heads["opplugin"] = git(self.plugin, "rev-parse", "HEAD")
        (self.run / "opplugin/pr-title.txt").write_text("plugin review fix")
        self.publish("opplugin", expected=previous)
        self.assertEqual(self.creates, ["torchnpu", "opplugin"])
        self.assertEqual(self.prs["opplugin"]["title"], "plugin review fix")
        self.assertEqual(pub.read(self.run / "opplugin/pr.json")["commit"], self.heads["opplugin"])
        self.assertEqual(torch_record, (self.run / "torchnpu/pr.json").read_bytes())
        self.assertEqual([len(self.comments[s]) for s in pub.REPOSITORY_DIRS], [1, 2])
        self.assertEqual([entry["head_sha"] for entry in pub.read(self.run / "opplugin/review-handling.json")["commands"]],
                         [previous, self.heads["opplugin"]])
        (data / "pr-tracking.json").unlink()
        self.assertEqual(set(pr_tracking.load_index(data)), set(index))

    def test_same_review_updates_both_commits_and_preserves_unpublished_draft(self):
        self.publish("torchnpu")
        self.publish("opplugin", ["B"])
        original = self.heads.copy()
        for slot, checkout, filename in (("torchnpu", self.torch, "test.py"), ("opplugin", self.plugin, "kernel.cpp")):
            (checkout / filename).write_text("cross-repository review fix\n")
            git(checkout, "add", filename)
            git(checkout, "commit", "-q", "--amend", "--no-edit")
            self.heads[slot] = git(checkout, "rev-parse", "HEAD")
        draft = self.run / "opplugin/pr-body.md"
        draft.write_text(draft.read_text(encoding="utf-8") + "\nplugin review details", encoding="utf-8")
        self.publish("torchnpu", expected=original["torchnpu"])
        self.assertIn("plugin review details", draft.read_text(encoding="utf-8"))
        self.publish("opplugin", expected=original["opplugin"])
        self.assertIn("plugin review details", self.prs["opplugin"]["body"])
        self.assertEqual([len(self.comments[s]) for s in pub.REPOSITORY_DIRS], [2, 2])
        self.assertEqual(self.creates, ["torchnpu", "opplugin"])
        # Resume a missing backlink with a different source checkout and later human edits.
        git(self.torch, "checkout", "-q", "master")
        target = self.prs["torchnpu"]
        target["body"] = self.body("torchnpu") + "\nlater edit"
        pub.sync_pr_links(self.run)
        self.assertIn("later edit", target["body"])
        self.assertIn(self.prs["opplugin"]["html_url"],target["body"])
        self.assertEqual([len(self.comments[s]) for s in pub.REPOSITORY_DIRS], [2, 2])

    def test_compile_response_lost_recovers_by_readback(self):
        original = pub.invoke
        def lose(tool, *args, **kwargs):
            result = original(tool, *args, **kwargs)
            if args[:2] == ("pr", "comment"):
                raise OSError("response lost")
            return result
        with patch.object(pub, "invoke", side_effect=lose), self.assertRaisesRegex(OSError, "response lost"):
            self.publish("torchnpu")
        self.publish("torchnpu")
        self.assertEqual(len(self.comments["torchnpu"]), 1)
        cmd = pub.read(self.run / "torchnpu/review-handling.json")["commands"][0]
        self.assertEqual((cmd["status"],cmd["comment_id"]), ("sent",1))

    def test_declared_pair_requires_first_receipt_and_respects_single_repo(self):
        path = self.run / "adapt-information.json"
        adapt = pub.read(path)
        pub.save(path, {**adapt, "publish-repositories":["torchnpu", "opplugin"]})
        with self.assertRaisesRegex(pub.PublishError, "before op-plugin"):
            self.publish("opplugin", ["B"])
        pub.save(path, {**adapt, "publish-repositories":["opplugin"]})
        with self.assertRaisesRegex(pub.PublishError, "outside"):
            self.publish("torchnpu")
        self.publish("opplugin", ["B"])
        self.assertEqual(self.creates, ["opplugin"])

    def test_torch_only_publish_releases_clean_plugin_after_readback(self):
        git(self.plugin, "checkout", "-qB", self.branch, self.baseline)
        path = self.run / "adapt-information.json"
        adapt = pub.read(path)
        adapt["git-control"].update(branch=self.branch, **{"op-plugin": {"checkout-done": True, "mainline": "main"}})
        adapt["publish-repositories"] = ["torchnpu"]
        pub.save(path, adapt)
        with capture(self.run, self.plugin, self.branch, self.baseline, self.baseline) as source:
            (self.plugin / "generated.cpp").write_text("generated")
        basic_path = self.run / "basic_information.json"
        pub.save(basic_path, {**pub.read(basic_path), "last-torchnpu-wheel": f"wheels/{'a' * 64}/torch_npu.whl",
                              "last-torchnpu-wheel-sources": {"opplugin": {"source_diff": source}}})
        with self.assertRaisesRegex(pub.PublishError, "before committing"):
            self.publish("torchnpu")
        prepare(self.run)
        self.lost_response = True
        with self.assertRaisesRegex(OSError, "interruption"):
            self.publish("torchnpu")
        self.assertEqual(git(self.plugin, "branch", "--show-current"), self.branch)
        self.lost_response = False
        self.publish("torchnpu")
        self.assertEqual(git(self.plugin, "branch", "--list", self.branch), "")
        self.assertEqual(git(self.plugin, "rev-parse", "HEAD"), self.baseline)
        self.assertEqual(pub.read(path)["git-control"]["op-plugin"]["released-commit"], self.baseline)
        self.assertEqual(git(self.torch, "branch", "--show-current"), self.branch)
        self.assertEqual(prepare(self.run), self.run / source["path"])
        self.publish("torchnpu")
        self.assertEqual(self.creates, ["torchnpu"])
        self.assertFalse((self.run / "opplugin/pr.json").exists())

    def test_torch_only_preserves_plugin_work_and_its_last_reference(self):
        path = self.run / "adapt-information.json"
        adapt = pub.read(path)
        control = adapt["git-control"]
        control.update(branch=self.branch, **{"op-plugin": {"checkout-done": True, "mainline": "main"}})
        adapt["publish-repositories"] = ["torchnpu"]
        pub.save(path, adapt)
        self.publish("torchnpu")
        self.assertEqual(git(self.plugin, "rev-parse", self.branch), self.heads["opplugin"])
        control["op-plugin-commit"] = self.heads["opplugin"]
        pub.save(path, adapt)
        self.publish("torchnpu")
        self.assertEqual(git(self.plugin, "branch", "--show-current"), self.branch)
        git(self.plugin, "branch", "dependency", self.branch)
        (self.plugin / "local-edit").write_text("keep")
        self.publish("torchnpu")
        self.assertEqual(git(self.plugin, "branch", "--show-current"), self.branch)
        self.assertEqual((self.plugin / "local-edit").read_text(), "keep")

    def test_unchanged_plugin_skips_without_materials(self):
        git(self.plugin, "checkout", "-qB", self.branch, self.baseline)
        self.heads["opplugin"] = self.baseline
        (self.run / "opplugin/issue.json").unlink()
        self.assertIn("跳过", self.publish("opplugin"))
        plan = self.run / "adapt-information.json"
        pub.save(plan, {**pub.read(plan), "publish-repositories":["opplugin"]})
        with self.assertRaisesRegex(pub.PublishError, "no plugin changes"):
            self.publish("opplugin")
        self.assertFalse((self.run / "opplugin/publish-state.json").exists())
        self.assertEqual(self.creates, [])

    def test_plugin_scope_and_cross_repo_evidence(self):
        with self.assertRaisesRegex(pub.PublishError, "--api"):
            self.publish("opplugin")
        with self.assertRaisesRegex(pub.PublishError, "范围"):
            self.publish("opplugin", ["unrelated"])
        body = self.run / "opplugin/pr-body.md"
        body.write_text(self.body("opplugin").replace("GPU 待验证", "GPU 已通过"), encoding="utf-8")
        with self.assertRaisesRegex(pub.PublishError, "test.py"):
            self.publish("opplugin", ["B"])
        self.assertEqual(self.creates, [])
        self.assertEqual(git(self.remotes["opplugin", "origin"], "branch", "--list", self.branch), "")

    def test_other_repository_issue_stops_before_push(self):
        pub.save(self.run / "opplugin/issue.json", pub.read(self.run / "torchnpu/issue.json"))
        with self.assertRaisesRegex(pub.PublishError, "different repository"):
            self.publish("opplugin", ["B"])
        self.assertEqual(git(self.remotes["opplugin", "origin"], "branch", "--list", self.branch), "")

    def test_inherited_edits_in_same_file(self):
        # The final single commit still includes the unsubmitted change made before Step 3.
        inherited = self.heads["opplugin"]
        path = self.plugin / "kernel.cpp"
        path.write_text("new\nbatch\n")
        git(self.plugin, "commit", "-qam", "batch after inherited change")
        work = git(self.plugin, "rev-parse", "HEAD")
        git(self.plugin, "reset", "--soft", self.baseline)
        git(self.plugin, "commit", "-qm", "both changes")
        combined = git(self.plugin, "rev-parse", "HEAD")
        with self.assertRaisesRegex(pub.PublishError, "differs from this batch"):
            pub.check_plugin_diff(self.plugin, inherited, self.baseline, combined, work)

    def test_isolated_patch_after_inheriting_changes_to_the_same_file(self):
        path = self.plugin / "kernel.cpp"
        upstream = self.heads["opplugin"]  # Contains "new".
        path.write_text("inherited\nnew\n")
        git(self.plugin, "commit", "-qam", "earlier task")
        inherited = git(self.plugin, "rev-parse", "HEAD")
        path.write_text("inherited\nnew\nbatch\n")
        git(self.plugin, "commit", "-qam", "current task")
        work = git(self.plugin, "rev-parse", "HEAD")
        git(self.plugin, "checkout", "-qb", "isolated", upstream)
        path.write_text("new\nbatch\n")
        git(self.plugin, "commit", "-qam", "only the current task")
        pub.check_plugin_diff(self.plugin, inherited, upstream, git(self.plugin, "rev-parse", "HEAD"), work)
