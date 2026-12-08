"""Step 0 downloads sources; the source switcher only switches the existing repository."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import fetch_latest_sources as fetch
import fetch_latest_sources as source


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='.source-test-', dir=source.DATA/'run_data')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.origin, self.cache = self.root/'upstream', self.root/'cache'
        self.data = self.root/'data'
        self.log = self.root/'test.log'
        self.parent_fork = str(self.root / 'parent-fork.git')
        self.plugin_fork = str(self.root / 'plugin-fork.git')
        for path in (self.parent_fork, self.plugin_fork):
            self.call('git', 'init', '--bare', path)
        self.call('git','init','-b','master',self.origin)
        (self.origin/'torch_npu').mkdir()
        (self.origin/'torch_npu/__init__.py').write_text('# fixture\n')
        self.first = self.commit('first')
        self.latest = self.commit('latest')

    def call(self, *args):
        result = subprocess.run([str(x) for x in args], capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return result.stdout.strip()

    def commit(self, value, repo=None):
        repo = repo or self.origin
        (repo/'change.txt').write_text(value)
        self.call('git','-C',repo,'add','.')
        self.call('git','-C',repo,'-c','user.name=Fixture','-c','user.email=test@example.invalid','commit','-m',value)
        return self.call('git','-C',repo,'rev-parse','HEAD')

    def refresh_parent(self):
        return fetch.refresh_torchnpu(self.origin.as_uri(), self.log, data_root=self.data,
                                     fork_remote=self.parent_fork)

    def complete_wheel(self, wheel, *, result_path=None, fork=None):
        return source.complete_wheel_sources(wheel, self.log, data_root=self.data,
                                             result_path=result_path, op_plugin_fork=fork or self.plugin_fork)

    def clone(self):
        self.call('git','clone','--single-branch','--branch','master',self.origin.as_uri(),self.cache)

    def prepare(self):
        return source.switch_torchnpu_version(self.cache,'1.0.0',self.first,None,self.first,self.log)

    def test_step0_clones_missing_repository_then_updates_same_directory_after_switch(self):
        result = self.refresh_parent()
        repo = self.data/'source_code/torch_npu'
        self.assertTrue((repo/'.git').exists())
        self.assertEqual(result['main_branch'],'master')
        self.assertEqual(result['commit'],self.latest)
        source.switch_torchnpu_version(repo,'1.0.0',self.first,None,self.first,self.log)
        newer = self.commit('advance master')
        updated = self.refresh_parent()
        self.assertEqual(self.call('git', '-C', self.parent_fork, 'rev-parse', 'refs/heads/master'), newer)
        self.assertEqual(updated['path'],result['path'])
        self.assertEqual(self.call('git','-C',repo,'rev-parse','HEAD'),newer)
        self.assertEqual(self.call('git','-C',repo,'branch','--show-current'),'master')

    def test_source_switch_never_clones_missing_repository(self):
        with patch.object(source,'command',side_effect=AssertionError('must not run clone')):
            with self.assertRaisesRegex(ValueError,'repository is missing'):
                self.prepare()
        self.assertFalse(self.cache.exists())

    def test_local_switch_works_with_remote_offline_and_does_not_update_master(self):
        self.clone()
        self.commit('new remote commit')
        self.origin.rename(self.root/'offline-upstream')
        with patch.object(source,'command',wraps=source.command) as commands:
            result = self.prepare()
        self.assertEqual(result['commit'],self.first)
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','master'),self.latest)
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','HEAD'),self.first)
        forbidden={'clone','fetch','pull','ls-remote','merge'}
        self.assertTrue(all(not forbidden.intersection(map(str,call.args[0])) for call in commands.call_args_list))

    def test_dirty_worktree_is_preserved(self):
        self.clone();self.prepare()
        work=self.cache/'user-work.txt';work.write_text('keep')
        with self.assertRaisesRegex(ValueError,'uncommitted'):
            self.prepare()
        self.assertEqual(work.read_text(),'keep')
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','HEAD'),self.first)

    def test_switch_from_adaptation_branch_returns_to_master_before_wheel_commit(self):
        self.clone()
        self.call('git','-C',self.cache,'checkout','-b','adapt-torch.add')
        adapted=self.commit('adaptation work',self.cache)
        with patch.object(source,'command',wraps=source.command) as commands:
            result=self.prepare()
        checkouts=[list(map(str,call.args[0]))[3:] for call in commands.call_args_list
                   if len(call.args[0])>3 and call.args[0][3]=='checkout']
        self.assertEqual(checkouts, [['checkout', '--no-recurse-submodules', 'master'],
                                     ['checkout', '--no-recurse-submodules', '--detach', self.first]])
        self.assertEqual(result['commit'],self.first)
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','HEAD'),self.first)
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','adapt-torch.add'),adapted)

    def test_local_branch_commits_remain_unchanged(self):
        self.clone()
        local=self.commit('local branch commit',self.cache)
        self.prepare()
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','master'),local)
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','HEAD'),self.first)

    def test_conflicting_wheel_identity_is_rejected_before_checkout(self):
        self.clone()
        with self.assertRaisesRegex(ValueError,'does not match'):
            source.switch_torchnpu_version(self.cache,'1.0.0',self.first,None,self.latest,self.log)
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','HEAD'),self.latest)

    def test_exact_existing_local_tag_when_wheel_has_no_commit(self):
        self.call('git','-C',self.origin,'tag','v1.0.0',self.first)
        self.clone()
        result=source.switch_torchnpu_version(self.cache,'1.0.0',None,None,None,self.log)
        self.assertEqual(result['commit'],self.first)

    def test_missing_commit_is_rejected_without_fetch_or_checkout(self):
        self.clone()
        with patch.object(source,'command',wraps=source.command) as commands:
            with self.assertRaisesRegex(ValueError,'missing locally'):
                source.switch_torchnpu_version(self.cache,'1.0.0','c'*40,None,'c'*40,self.log)
        self.assertTrue(all('fetch' not in call.args[0] for call in commands.call_args_list))
        self.assertEqual(self.call('git','-C',self.cache,'rev-parse','HEAD'),self.latest)

    def test_step0_downloads_wheel_commit_outside_main_history_before_local_switch(self):
        self.call('git','-C',self.origin,'checkout','-b','wheel-build')
        wheel_commit=self.commit('wheel branch only')
        self.call('git','-C',self.origin,'checkout','master')
        self.refresh_parent()
        repo=self.data/'source_code/torch_npu'
        probe=subprocess.run(['git','-C',str(repo),'cat-file','-e',wheel_commit+'^{commit}'],capture_output=True)
        self.assertNotEqual(probe.returncode,0)
        fetch.ensure_torchnpu_commit(wheel_commit,self.log,data_root=self.data)
        self.assertEqual(self.call('git','-C',repo,'rev-parse','HEAD'),self.latest)
        result=source.switch_torchnpu_version(repo,'1.0.0',wheel_commit,None,wheel_commit,self.log)
        self.assertEqual(result['commit'],wheel_commit)

    def op_plugin_wheel_commits(self, *, mainline='master'):
        origin_plugin = self.root/'op-plugin'
        self.call('git', 'init', '-b', mainline, origin_plugin)
        fixed_plugin = self.commit('fixed plugin', origin_plugin)
        self.call('git', '-C', self.origin, '-c', 'protocol.file.allow=always',
                  'submodule', 'add', origin_plugin, source.OP_PLUGIN_PATH)
        self.call('git', '-C', self.origin, 'config', '-f', '.gitmodules',
                  'submodule.third_party/op-plugin.ignore', 'dirty')
        fixed_parent = self.commit('fixed parent')
        nightly_plugin = self.commit('nightly plugin', origin_plugin)
        plugin = self.origin/source.OP_PLUGIN_PATH
        self.call('git', '-C', plugin, 'fetch', 'origin')
        self.call('git', '-C', plugin, 'checkout', '--detach', nightly_plugin)
        nightly_parent = self.commit('nightly parent')
        return (fixed_parent, fixed_plugin), (nightly_parent, nightly_plugin)

    def test_preparation_aligns_op_plugin_across_nightly_fixed_nightly(self):
        fixed, nightly = self.op_plugin_wheel_commits()
        record = self.data/'run_data/adapt-torch.add-261109/log/step0-source.json'
        repo = self.data/'source_code/torch_npu'
        with patch.object(source, 'ROOT', self.root), patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            for version, (parent, plugin) in [('2.16.0.dev1', nightly), ('2.15.0', fixed), ('2.16.0.dev1', nightly)]:
                with self.subTest(version=version):
                    self.refresh_parent()
                    result = self.complete_wheel({'version':version, 'commit':parent}, result_path=record)
                    self.assertEqual(result, json.loads(record.read_text()))
                    self.assertEqual(result['status'], 'SOURCE_READY')
                    self.assertEqual(result['path'], 'data/source_code/torch_npu')
                    self.assertEqual(result['commit'], self.call('git', '-C', repo, 'rev-parse', 'HEAD'))
                    self.assertEqual(result['commit'], parent)
                    self.assertEqual(result['op_plugin_source'], 'data/source_code/torch_npu/third_party/op-plugin')
                    self.assertEqual(result['op_plugin_commit'], plugin)
                    self.assertEqual(self.call('git', '-C', repo/source.OP_PLUGIN_PATH, 'rev-parse', 'HEAD'), plugin)

    def test_dirty_plugin_is_preserved_even_when_parent_ignores_plugin_changes(self):
        _, (parent, _) = self.op_plugin_wheel_commits()
        self.refresh_parent()
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel({'version':'2.16.0.dev1', 'commit':parent})
        repo = self.data/'source_code/torch_npu'
        work = repo/source.OP_PLUGIN_PATH/'user-work.txt'
        work.write_text('preserve')
        self.assertEqual(self.call('git', '-C', repo, 'status', '--porcelain'), '')
        with self.assertRaisesRegex(ValueError, 'op-plugin has uncommitted/untracked changes'):
            self.refresh_parent()
        self.assertEqual(work.read_text(), 'preserve')

    def test_existing_op_plugin_fork_is_preserved_on_conflict(self):
        _, (parent, _) = self.op_plugin_wheel_commits()
        self.refresh_parent()
        wheel = {'version':'2.16.0.dev1', 'commit':parent}
        plugin = self.data/'source_code/torch_npu'/source.OP_PLUGIN_PATH
        existing = self.plugin_fork
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel(wheel, fork=existing)
            with self.assertRaisesRegex(ValueError, 'Existing op-plugin fork origin differs'):
                self.complete_wheel(wheel, fork='https://example.invalid/other/op-plugin.git')
        self.assertEqual(self.call('git', '-C', plugin, 'remote', 'get-url', 'origin'), existing)

    def test_missing_plugin_commit_is_fetched_from_upstream(self):
        _, (parent, _) = self.op_plugin_wheel_commits()
        self.refresh_parent()
        fork = self.plugin_fork
        wheel = {'version':'2.16.0.dev1', 'commit':parent}
        plugin = self.data/'source_code/torch_npu'/source.OP_PLUGIN_PATH
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel(wheel, fork=fork)
            expected = self.commit('new upstream plugin', self.root/'op-plugin')
            origin_plugin = self.origin/source.OP_PLUGIN_PATH
            self.call('git', '-C', origin_plugin, 'fetch', 'origin')
            self.call('git', '-C', origin_plugin, 'checkout', '--detach', expected)
            wheel['commit'] = self.commit('new parent pointer')
            self.refresh_parent()
            with self.assertRaises(RuntimeError):
                self.call('git', '-C', plugin, 'cat-file', '-e', expected + '^{commit}')
            result = self.complete_wheel(wheel, fork=fork)
        self.assertEqual(result['op_plugin_commit'], expected)
        self.assertEqual(self.call('git', '-C', plugin, 'remote', 'get-url', 'origin'), fork)
        self.assertEqual(self.call('git', '-C', plugin, 'remote', 'get-url', 'upstream'),
                         str(self.root/'op-plugin'))

    def test_plugin_mainline_advances_while_wheel_checkout_stays_pinned(self):
        (parent, pinned), _ = self.op_plugin_wheel_commits(mainline='main')
        self.refresh_parent()
        wheel = {'version':'2.15.0', 'commit':parent}
        plugin = self.data/'source_code/torch_npu'/source.OP_PLUGIN_PATH
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel(wheel)
            latest = self.commit('new mainline beyond the wheel', self.root/'op-plugin')
            result = self.complete_wheel(wheel)
        self.assertEqual(result['op_plugin_commit'], pinned)
        self.assertEqual(self.call('git', '-C', plugin, 'rev-parse', 'HEAD'), pinned)
        self.assertEqual(self.call('git', '-C', plugin, 'branch', '--show-current'), '')
        self.assertEqual(self.call('git', '-C', plugin, 'rev-parse', 'main'), latest)
        self.assertEqual(self.call('git', '-C', plugin, 'rev-parse', 'upstream/main'), latest)
        self.assertEqual(self.call('git', '-C', self.plugin_fork, 'rev-parse', 'refs/heads/main'), latest)

    def test_diverged_plugin_fork_blocks_ready_until_fast_forward_is_possible(self):
        (parent, pinned), (_, initial) = self.op_plugin_wheel_commits(mainline='main')
        self.refresh_parent()
        wheel = {'version': '2.15.0', 'commit': parent}
        receipt = self.data / 'step0-source.json'
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel(wheel, result_path=receipt)
            work = self.root / 'personal-work'
            self.call('git', 'clone', '--branch', 'main', self.plugin_fork, work)
            private = self.commit('personal work', work)
            self.call('git', '-C', work, 'push', 'origin', 'main', 'main:refs/heads/dev-keep')
            upstream = self.root / 'op-plugin'
            self.commit('upstream advance', upstream)
            with self.assertRaises(RuntimeError):
                self.complete_wheel(wheel, result_path=receipt)
            self.assertEqual(json.loads(receipt.read_text())['status'], 'FAILED')
            self.assertEqual(self.call('git', '-C', self.plugin_fork, 'rev-parse', 'main'), private)
            # Reconcile the two histories in the fixture, then repeat the same preparation.
            self.call('git', '-C', upstream, 'fetch', self.plugin_fork, 'main')
            self.call('git', '-C', upstream, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                      'merge', '--no-edit', '-s', 'ours', 'FETCH_HEAD')
            latest = self.call('git', '-C', upstream, 'rev-parse', 'HEAD')
            self.assertNotEqual(latest, initial)
            self.complete_wheel(wheel, result_path=receipt)
        self.assertEqual(json.loads(receipt.read_text())['op_plugin_commit'], pinned)
        self.assertEqual(self.call('git', '-C', self.plugin_fork, 'rev-parse', 'main'), latest)
        self.assertEqual(self.call('git', '-C', self.plugin_fork, 'rev-parse', 'dev-keep'), private)

    def test_parent_rejects_extra_origin_push_destination(self):
        repo = Path(self.refresh_parent()['path'])
        other = str(self.root / 'extra.git')
        self.call('git', 'init', '--bare', other)
        for dest in (self.parent_fork, other):
            self.call('git', '-C', repo, 'config', '--add', 'remote.origin.pushurl', dest)
        self.commit('new upstream parent')
        with self.assertRaisesRegex(ValueError, 'fork origin differs'):
            self.refresh_parent()
        self.assertEqual(self.call('git', '-C', self.parent_fork, 'rev-parse', 'master'), self.latest)
        self.assertEqual(self.call('git', '-C', other, 'for-each-ref', 'refs/heads'), '')

    def test_op_plugin_checks_out_wheel_commit_outside_upstream_mainline(self):
        _, (parent, _) = self.op_plugin_wheel_commits()
        self.refresh_parent()
        origin = self.root/'op-plugin'
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel({'version':'2.16.0.dev1', 'commit':parent})
            self.call('git', '-C', origin, 'checkout', '-b', 'wheel-build')
            expected = self.commit('build only', origin)
            origin_plugin = self.origin/source.OP_PLUGIN_PATH
            self.call('git', '-C', origin_plugin, 'fetch', 'origin', 'wheel-build')
            self.call('git', '-C', origin_plugin, 'checkout', '--detach', expected)
            wheel_commit = self.commit('wheel-only plugin pointer')
            self.refresh_parent()
            result = self.complete_wheel({'version':'2.16.0.dev1', 'commit':wheel_commit})
        self.assertEqual(result['op_plugin_commit'], expected)

    def test_partial_plugin_sync_can_be_retried(self):
        (parent, plugin), (nightly_parent, _) = self.op_plugin_wheel_commits()
        record = self.data/'run_data/adapt-torch.add-261109/log/step0-source.json'
        repo = self.data/'source_code/torch_npu'
        self.refresh_parent()
        with patch.dict(os.environ, {'GIT_ALLOW_PROTOCOL': 'file'}):
            self.complete_wheel({'version':'2.16.0.dev1', 'commit':nightly_parent}, result_path=record)
            wheel = {'version':'2.15.0', 'commit':parent}
            with patch.object(source, 'checkout_op_plugin', side_effect=RuntimeError('fixture interrupted sync')):
                with self.assertRaisesRegex(RuntimeError, 'interrupted sync'):
                    self.complete_wheel(wheel, result_path=record)
            self.assertEqual(json.loads(record.read_text())['status'], 'FAILED')
            self.assertEqual(self.call('git', '-C', repo, 'rev-parse', 'HEAD'), parent)
            self.refresh_parent()
            result = self.complete_wheel(wheel, result_path=record)
        self.assertEqual(result['op_plugin_commit'], plugin)
        self.assertEqual(json.loads(record.read_text())['status'], 'SOURCE_READY')


if __name__=='__main__':
    unittest.main(verbosity=2)
