"""Exercise Step 4.1's CLI using a temporary batch and an in-memory GitCode transport."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import issue_gitcode
import publish_issue as pub


TARGETS = {"torchnpu": "Ascend/pytorch", "opplugin": "Ascend/op-plugin"}


class IssuePublication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.batch = self.root / "data/run_data/batch-one"
        self.batch.mkdir(parents=True)
        self.checkout = self.root / "data/source_code/torch_npu/third_party/op-plugin"
        self.checkout.mkdir(parents=True)
        self.git("init", "-q")
        self.git("remote", "add", "origin", "https://gitcode.com/personal/op-plugin.git")
        self.git("remote", "add", "upstream", "git@gitcode.com:Ascend/op-plugin.git")
        self.basic = {"preparation_config": {"torch_npu_repo": "https://gitcode.com/Ascend/pytorch.git"},
                      "op_plugin_source": self.checkout.relative_to(self.root).as_posix()}
        pub.save(self.batch / "basic_information.json", self.basic)
        for slot in TARGETS:
            folder = self.batch / slot
            folder.mkdir()
            self.draft(folder, slot)
        self.issues = {repo: {} for repo in TARGETS.values()}
        self.posts = []
        self.indexed = True
        mock = patch.object(issue_gitcode, "invoke", side_effect=self.gitcode)
        mock.start()
        self.addCleanup(mock.stop)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.checkout), *args], check=True, capture_output=True)

    def draft(self, folder, label):
        (folder / "issue-title.txt").write_text(f"torch.sample {label}", encoding="utf-8")
        (folder / "issue-body.md").write_text(f"Verification for {label}\n", encoding="utf-8")

    def item(self, repo, number, title, body):
        return {"number": number, "title": title, "body": body, "state": "open",
                "html_url": f"https://gitcode.com/{repo}/issues/{number}"}

    def gitcode(self, tool, entity, action, *args, **kwargs):
        self.assertEqual((tool, entity), ("gitcode", "issue"))
        repo = args[args.index("-R") + 1]
        issues = self.issues[repo]
        if action == "list":
            self.assertEqual(args[args.index("--state") + 1], "all")
            term = args[args.index("--search") + 1]
            value = [v for v in issues.values() if term in v["title"] or term in v["body"]]
            if not self.indexed or args[args.index("--page") + 1] != "1":
                value = []
        elif action == "view":
            value = issues[int(args[0])]
        elif action == "create":
            body = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
            self.posts.append(repo)
            number = max(issues, default=40) + 1
            title = args[args.index("--title") + 1]
            value = issues[number] = self.item(repo, number, title, body)
        elif action == "edit":
            value = issues[int(args[0])]
            value["body"] = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
        else:
            self.fail(f"Unexpected GitCode operation {action}")
        return subprocess.CompletedProcess(args, 0, json.dumps(value), "")

    def cli(self, slot, action, *args, ok=True):
        output = io.StringIO()
        with redirect_stdout(output):
            code = pub.main([action, "--run-dir", str(self.batch / slot), *args])
        result = json.loads(output.getvalue())
        self.assertEqual(code, 0 if ok else 1, result)
        return result

    def test_both_create_search_and_replay_with_same_issue_number(self):
        for slot, repo in TARGETS.items():
            with self.subTest(slot=slot):
                folder = self.batch / slot
                self.assertEqual(self.cli(slot, "search", "--keyword", "torch.sample")["issues"], [])
                self.assertFalse((folder / pub.STATE).exists())
                receipt = self.cli(slot, "create")
                self.assertEqual(receipt, pub.read(folder / "issue.json"))
                self.assertEqual((receipt["repository"], receipt["number"], receipt["run-id"]),
                                 (repo, 41, self.batch.name))
                self.assertEqual(receipt["body"], (folder / "issue-body.md").read_text())
                self.assertEqual(receipt["title"], (folder / "issue-title.txt").read_text())
                self.assertEqual(pub.read(folder / pub.STATE)["phase"], "confirmed")
                self.assertEqual(self.cli(slot, "search")["issues"][0]["html_url"], receipt["url"])
                self.assertEqual(self.cli(slot, "create"), receipt)
        self.assertEqual(self.posts, list(TARGETS.values()))
        for name in (pub.STATE, pub.SEARCH, "issue.json"):
            self.assertFalse((self.batch / name).exists())

    def test_both_reuse_and_explicit_update_stay_in_selected_repository(self):
        for slot, repo in TARGETS.items():
            self.issues[repo][7] = self.item(repo, 7, "Existing issue", f"Original {slot}")
        for slot, repo in TARGETS.items():
            item = self.issues[repo][7]
            self.cli(slot, "search", "--issue-url", item["html_url"])
            receipt = self.cli(slot, "reuse", "--number", "7")
            self.assertEqual((receipt["status"], receipt["body"]), ("reused", f"Original {slot}"))
            updated = self.cli(slot, "reuse", "--number", "7", "--update-body")
            self.assertEqual(updated["body"], (self.batch / slot / "issue-body.md").read_text())
            self.assertEqual(updated, pub.read(self.batch / slot / "issue.json"))
        self.assertEqual(self.posts, [])

    def test_legacy_records_recover_only_the_matching_repository(self):
        repo = TARGETS["torchnpu"]
        item = self.issues[repo][7] = self.item(repo, 7, "Legacy", "Remote")
        legacy = {"repository": repo, "number": 7, "url": item["html_url"]}
        pub.save(self.batch / "issue.json", legacy)
        self.assertEqual(self.cli("opplugin", "search")["issues"], [])
        self.assertEqual(self.cli("torchnpu", "search")["issues"][0]["number"], 7)
        self.cli("torchnpu", "reuse", "--number", "7")
        self.assertEqual(pub.read(self.batch / "issue.json"), legacy)
        pub.save(self.batch / "issue.json", dict(legacy, number=9))
        result = self.cli("torchnpu", "search", ok=False)
        self.assertIn("Conflicting issue numbers", result["message"])

    def test_legacy_cli_and_recovery_of_unconfirmed_post(self):
        self.batch = self.batch.with_name("legacy")
        self.batch.mkdir()
        pub.save(self.batch / "basic_information.json", self.basic)
        self.draft(self.batch, "legacy")
        self.cli(".", "search", "--keyword", "legacy")
        with patch.object(issue_gitcode, "create", return_value=(None, None)):
            self.assertEqual(self.cli(".", "create")["status"], "pending")
        original = (self.batch / pub.STATE).read_bytes()
        folder = self.batch / "torchnpu"
        folder.mkdir()
        self.draft(folder, "legacy")
        self.assertEqual(self.cli("torchnpu", "create")["status"], "pending")
        repo = TARGETS["torchnpu"]
        item = self.issues[repo][8] = self.item(repo, 8, "torch.sample legacy", "Verification for legacy\n")
        self.cli("torchnpu", "search", "--issue-url", item["html_url"])
        receipt = self.cli("torchnpu", "reuse", "--number", "8")
        self.assertEqual(receipt["run-id"], "legacy")
        self.assertEqual(original, (self.batch / pub.STATE).read_bytes())
        self.assertEqual(self.posts, [])

    def test_peer_lookup_and_unconfirmed_post_span_batches_and_layouts(self):
        self.indexed = False
        for slot, repo in TARGETS.items():
            other = self.batch.with_name("older-" + slot)
            folder = other if slot == "torchnpu" else other / slot
            folder.mkdir(parents=True)
            item = self.issues[repo][9] = self.item(repo, 9, "torch.sample", "Other batch")
            pub.save(folder / "issue.json", dict(item, repository=repo))
            search = self.cli(slot, "search", "--keyword", "torch.sample")
            self.assertEqual(search["issues"], [item])
            draft = self.batch / slot
            key = pub.content_key((draft / "issue-title.txt").read_text(), (draft / "issue-body.md").read_text())
            pub.save(folder / pub.STATE, {"repository": repo, "draft": key, "phase": "creating"})
            result = self.cli(slot, "create")
            self.assertEqual(result["status"], "pending")
            self.assertIn(other.name, result["message"])
        self.assertEqual(self.posts, [])

    def test_cross_batch_publish_lock_is_shared_only_for_the_same_repository(self):
        other_batch = self.batch.with_name("other")
        other_batch.mkdir()
        with pub.issue_lock(other_batch, "issue-publish:ascend/pytorch"):
            self.cli("torchnpu", "search", "--keyword", "torch.sample", ok=False)
            self.assertEqual(self.cli("opplugin", "search", "--keyword", "torch.sample")["status"], "searched")
        self.assertEqual(self.cli("torchnpu", "search", "--keyword", "torch.sample")["status"], "searched")

    def test_wrong_repo_link_and_missing_upstream_do_not_publish(self):
        for slot, foreign in (("torchnpu", "opplugin"), ("opplugin", "torchnpu")):
            result = self.cli(slot, "search", "--issue-url", f"https://gitcode.com/{TARGETS[foreign]}/issues/1", ok=False)
            self.assertIn("different repository", result["message"])
            self.assertFalse((self.batch / slot / pub.SEARCH).exists())
        self.assertIn("torchnpu or opplugin", self.cli(".", "create", ok=False)["message"])
        self.git("remote", "remove", "upstream")
        self.assertIn("no upstream", self.cli("opplugin", "create", ok=False)["message"])
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    unittest.main()
