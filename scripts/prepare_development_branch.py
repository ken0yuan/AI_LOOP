#!/usr/bin/env python3
"""Resolve adaptation task identifiers to one development branch and merge its existing work."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import uuid
from branch_mapping import branch_group, grouped_mapping

from preparation_state import locked, write_json

ROOT = Path(__file__).resolve().parents[1]
OP_PLUGIN = Path('third_party/op-plugin')
PENDING = {'PREPARING', 'MERGE_CONFLICT', 'MERGE_PENDING', 'FAILED'}
READY = {'BRANCH_READY', 'EXISTING_BRANCHES_READY'}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def read_object(path):
    result = json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=unique_object)
    if not isinstance(result, dict):
        raise ValueError(str(path) + ' must contain a JSON object')
    return result


def git(repo, *args, check=True):
    result = subprocess.run(
        ['git', '-C', str(repo), '-c', 'merge.autoStash=false', '-c', 'submodule.recurse=false', *args],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        env=dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_MERGE_AUTOEDIT='no'), timeout=900)
    if check and result.returncode:
        raise RuntimeError('git ' + ' '.join(args) + ': ' + (result.stderr or result.stdout).strip()[-3000:])
    return result


def refs(repo):
    prefixes = ['refs/heads/', 'refs/remotes/upstream/']
    output = git(repo, 'for-each-ref', '--format=%(refname) %(objectname)',
                 *prefixes).stdout
    return dict(line.split(' ', 1) for line in output.splitlines())


def has_local_branch(available, branch):
    return 'refs/heads/' + branch in available


def ancestor(repo, commit):
    result = git(repo, 'merge-base', '--is-ancestor', commit, 'HEAD', check=False)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip() or 'Cannot check commit ancestry')
    return result.returncode == 0


def current_branch(repo):
    result = git(repo, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip())
    return result.stdout.strip()


def operation_paths(repo):
    directory = Path(git(repo, 'rev-parse', '--absolute-git-dir').stdout.strip())
    return {name for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD',
                             'rebase-merge', 'rebase-apply', 'sequencer')
            if (directory / name).exists()}


def require_clean(repo, *, parent=False):
    # A different checked-out plugin commit is expected. A staged gitlink change is user work.
    args = ['status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none']
    if parent:
        args.extend(['--', '.', f':(exclude){OP_PLUGIN}'])
        if git(repo, 'diff', '--cached', '--quiet', '--ignore-submodules=none', '--', OP_PLUGIN.as_posix(),
               check=False).returncode:
            raise ValueError('torch_npu has a staged or conflicted op-plugin pointer; preserving it')
        entry = git(repo, 'ls-files', '--stage', '--', OP_PLUGIN.as_posix()).stdout
        if not entry.startswith('160000 ') or not entry.rstrip().endswith(' 0\t' + OP_PLUGIN.as_posix()):
            raise ValueError('torch_npu does not track op-plugin as a submodule')
    if git(repo, *args).stdout:
        raise ValueError(f'{repo.name} has uncommitted/untracked changes; preserve and finish them first')


def plugin_repository(root, parent, basic):
    plugin = parent / OP_PLUGIN
    source = basic.get('op_plugin_source')
    if (not isinstance(source, str) or not source or (root / source).resolve() != plugin
            or not (plugin / '.git').exists()
            or Path(git(plugin, 'rev-parse', '--show-toplevel').stdout.strip()).resolve() != plugin):
        raise ValueError(f'op-plugin repository is missing or differs from the Step 0 source: {plugin}')
    return plugin


def prepared_mainline(repo, available):
    prefix = 'refs/remotes/upstream/'
    head = git(repo, 'symbolic-ref', '--quiet', prefix + 'HEAD', check=False).stdout.strip()
    if head.startswith(prefix):
        branch = head[len(prefix):]
    else:
        # Older Step 0 checkouts may only have the fetched default branch.
        candidates = [name[len(prefix):] for name in available if name.startswith(prefix)
                      and has_local_branch(available, name[len(prefix):])]
        if len(candidates) != 1:
            raise ValueError(f'{repo.name}: cannot identify the local upstream default branch; rerun Step 0')
        branch = candidates[0]
    baseline = available.get('refs/heads/' + branch)
    if not baseline or baseline != available.get(prefix + branch):
        raise ValueError(f'{repo.name}: local {branch} differs from the Step 0 mainline; preserving local commits')
    return branch, baseline


def require_sources(repo, sources, available):
    for branch in sources:
        if not has_local_branch(available, branch):
            raise ValueError(f'{repo.name}: mapped development branch is missing: {branch}')


def plugin_source_refs(repo, path, sources, available):
    refs_by_branch = {name: 'refs/heads/' + name for name in sources if has_local_branch(available, name)}
    missing = set(sources) - refs_by_branch.keys()
    if missing:
        for record in path.parent.parent.glob('*/adapt-information.json'):
            prior = read_object(record)
            control = prior.get('git-control', {})
            name = prior.get('development-branch') or control.get('branch')
            if name not in missing:
                continue
            progress = control.get('op-plugin', {})
            receipt = record.parent / 'opplugin/pr.json'
            if receipt.is_file():
                published = read_object(receipt)
                if published.get('head') != name:
                    raise ValueError(f'{name}: plugin PR receipt belongs to a different branch')
                commit = published['commit']
            elif progress.get('released-commit'):
                commit = progress['released-commit']
            elif progress.get('head-commit') and progress['head-commit'] != control.get('op-plugin-commit'):
                commit = progress['head-commit']
            elif control.get('op-plugin-commit') or progress.get('checkout-done'):
                raise ValueError(f'{repo.name}: mapped development branch is missing: {name}')
            else:
                continue  # The old batch only prepared torch_npu.
            if (not re.fullmatch('[0-9a-f]{40}', commit)
                    or git(repo, 'cat-file', '-e', commit + '^{commit}', check=False).returncode):
                raise ValueError(f'{name}: recorded op-plugin commit is unavailable: {commit}')
            if refs_by_branch.setdefault(name, commit) != commit:
                raise ValueError(f'{name}: conflicting recorded op-plugin commits')
        for name in missing - refs_by_branch.keys():
            remote = 'refs/remotes/origin/' + name
            if git(repo, 'show-ref', '--verify', '--quiet', remote, check=False).returncode == 0:
                refs_by_branch[name] = remote
    return list(dict.fromkeys(refs_by_branch[name] for name in sources if name in refs_by_branch))


def normalize_task_branches(value, *, allow_empty=False):
    # Legacy objects used task labels as keys; only their values identify work.
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list) or (not value and not allow_empty):
        raise ValueError('task-branches must be a nonempty task-identifier array')
    if any(not isinstance(identifier, str) or not identifier.strip() for identifier in value):
        raise ValueError('task-branches requires nonempty task identifiers')
    if len(set(value)) != len(value):
        raise ValueError('task-branches must contain unique task identifiers')
    return list(value)


def validate_request(adapt):
    return normalize_task_branches(adapt.get('task-branches'))


def load_mapping(path, repo, group):
    groups = grouped_mapping(read_object(path) if path.exists() else {})
    mapping = groups.setdefault(group, {})
    for branch in set(mapping.values()):
        if branch == 'master':
            raise ValueError('A task development branch cannot be master')
        git(repo, 'check-ref-format', '--branch', branch)
    return groups


def plan(request, mapping, branch_refs, group):
    sources, existing, remaining = [], [], []
    for alias in request:
        branch = mapping.get(alias)
        if branch is not None:
            if branch not in sources:
                sources.append(branch)
            existing.append(alias)
        else:
            remaining.append(alias)
    aliases = sorted(set(request) | {alias for alias, branch in mapping.items() if branch in sources})
    if not remaining:
        return {
            'status': 'PREPARING', 'action': 'STOP', 'workflow-version': 2,
            'mode': 'EXISTING_ONLY', 'requested-branches': list(request),
            'existing-branches': existing, 'remaining-branches': [],
            'source-branches': sources,
            'original-mappings': {alias: mapping.get(alias) for alias in aliases},
        }
    while True:
        target = f'adapt-{group}-set-' + uuid.uuid4().hex[:12]
        if target not in mapping.values() and all(not has_local_branch(refs_by_repo, target)
                                                  for refs_by_repo in branch_refs.values()):
            break
    action = 'CREATE' if not sources else 'EXTEND'
    return {
        'status': 'PREPARING', 'branch': target, 'action': action,
        'workflow-version': 2,
        'mode': 'HAS_NEW_TASKS' if remaining else 'EXISTING_ONLY',
        'requested-branches': list(request),
        'existing-branches': existing, 'remaining-branches': remaining,
        'source-branches': sources,
        'original-mappings': {alias: mapping.get(alias) for alias in aliases},
        'checkout-done': False,
    }


def validate_mapping_snapshot(state, mapping):
    target = state['branch']
    for alias, original in state['original-mappings'].items():
        if original in state['source-branches'] and mapping.get(alias) is None:
            continue
        if mapping.get(alias) not in (original, target):
            raise ValueError('Task-to-development-branch mapping changed during preparation: ' + alias)
    inherited = {alias for alias, branch in mapping.items() if branch in state['source-branches']}
    if not inherited <= set(state['original-mappings']):
        raise ValueError('Source branch acquired new task mappings; finish or reconcile the pending preparation')


def save_state(path, adapt, state):
    adapt['git-control'] = state
    adapt.pop('development-branch', None)
    adapt.pop('adapt-plan', None)
    adapt.pop('dispatcher', None)
    write_json(path, adapt)


def pending_merge(repo, path, adapt, state):
    conflicts = git(repo, 'diff', '--name-only', '--diff-filter=U').stdout.splitlines()
    state['status'] = 'MERGE_CONFLICT' if conflicts else 'MERGE_PENDING'
    state['conflict-files'] = conflicts
    state['conflict-repository'] = repo.name
    save_state(path, adapt, state)
    return {'status': state['status'], 'development-branch': state['branch'],
            'conflict-files': conflicts, 'conflict-repository': repo.name,
            'message': 'Resolve and complete the merge on this branch, then rerun the same command'}


def normalize_checkpoint(state):
    # Preserve checkpoints written before tasks were generalized beyond APIs.
    # The original mapping snapshot already contains the complete related scope.
    # Retire redundant task-list aliases from older checkpoints.
    state.pop('api-branches', None)
    state.pop('task-branches', None)
    state.pop('source-commits', None)
    state.pop('track-origin', None)
    if state.get('mode') == 'HAS_NEW_APIS':
        state['mode'] = 'HAS_NEW_TASKS'
    for field in ('dependency-tests', 'mapping-refreshed', 'mapping-refresh-plan', 'deferred-actions'):
        state.pop(field, None)
    for field in ('requested-branches', 'existing-branches', 'remaining-branches'):
        if field in state:
            state[field] = normalize_task_branches(state[field], allow_empty=True)
    return state


def result_from_state(state):
    result = {
        'status': state['status'], 'stop-task': state['stop-task'],
        'task-branches': list(state['requested-branches'] if state['stop-task'] else state['remaining-branches']),
        'message': state['message'],
    }
    if not state['stop-task']:
        result['development-branch'] = state['branch']
    return result


def stop_existing_tasks(path, adapt, state):
    # Case one is a lookup-only exit: no development branch is selected.
    for key in ('branch', 'checkout-base', 'checkout-done', 'head-commit', 'error', 'conflict-files'):
        state.pop(key, None)
    state.update(
        status='EXISTING_BRANCHES_READY', action='STOP',
        **{'stop-task': True,
           'message': '全部任务已有对应本地分支，当前直接结束。未来再补充合并、测试检验、必要开发和映射刷新；本次均不执行。'})
    adapt['git-control'] = state
    adapt.pop('development-branch', None)
    adapt.pop('adapt-plan', None)
    adapt.pop('dispatcher', None)
    write_json(path, adapt)
    return result_from_state(state)


def prepare_tree(repo, mainline, source_refs, progress, path, adapt, state):
    branch = state['branch']
    if 'MERGE_HEAD' in operation_paths(repo):
        return pending_merge(repo, path, adapt, state)
    base = source_refs[0] if source_refs else 'refs/heads/' + mainline
    progress['checkout-base'] = base
    if current_branch(repo) != branch:
        if progress.get('released-commit') and not has_local_branch(refs(repo), branch):
            git(repo, 'checkout', '--no-track', '-b', branch, progress['released-commit'])
        elif progress.get('checkout-done'):
            git(repo, 'checkout', branch)
        else:
            git(repo, 'checkout', '--no-track', '-b', branch, base)
    if not progress.get('checkout-done'):
        progress['checkout-done'] = True
        save_state(path, adapt, state)

    for ref in ['refs/heads/' + mainline, *source_refs]:
        if ancestor(repo, ref):
            continue
        result = git(repo, 'merge', '--no-edit', ref, check=False)
        if result.returncode:
            if 'MERGE_HEAD' in operation_paths(repo):
                return pending_merge(repo, path, adapt, state)
            raise RuntimeError(f'{repo.name}: ' + (result.stderr or result.stdout).strip()[-3000:])


def execute(repo, plugin, path, adapt, state, mapping_path, mapping, branch_refs):
    branch = state.get('branch')
    sources = state['source-branches']
    lookup_only = state['mode'] == 'EXISTING_ONLY'
    trees = ((repo, state), (plugin, state.setdefault('op-plugin', {})))
    source_refs = {}
    # Validate both worktrees before changing either one.
    for tree, progress in trees:
        available = branch_refs[tree]
        mainline, baseline = prepared_mainline(tree, available)
        if mainline in sources or branch == mainline:
            raise ValueError(f'{tree.name}: the mainline cannot be a task branch')
        if tree == plugin:
            source_refs[tree] = plugin_source_refs(tree, path, sources, available)
        else:
            require_sources(tree, sources, available)
            source_refs[tree] = ['refs/heads/' + name for name in sources]
        if branch and (progress.get('checkout-done') or branch in mapping.values()):
            if tree != plugin or not progress.get('released-commit'):
                require_sources(tree, [branch], available)
            if branch in mapping.values():
                progress['checkout-done'] = True
        ops = operation_paths(tree)
        if ops:
            if not (ops == {'MERGE_HEAD'} and branch and progress.get('checkout-done')
                    and current_branch(tree) == branch):
                raise ValueError(f'{tree.name}: finish the existing Git operation before preparing a branch')
        else:
            require_clean(tree, parent=(tree == repo))
        progress.update({'mainline': mainline, 'base-commit': baseline})

    if lookup_only:
        return stop_existing_tasks(path, adapt, state)
    validate_mapping_snapshot(state, mapping)
    for tree, progress in trees:
        result = prepare_tree(tree, progress['mainline'], source_refs[tree], progress, path, adapt, state)
        if result is not None:
            return result

    heads = {}
    for tree, progress in trees:
        require_clean(tree, parent=(tree == repo))
        if operation_paths(tree) or current_branch(tree) != branch:
            raise ValueError(f'{tree.name}: checkout is not ready on {branch}')
        for ref in ['refs/heads/' + progress['mainline'], *source_refs[tree]]:
            if not ancestor(tree, ref):
                raise ValueError(f'{tree.name}: {branch} does not include {ref}')
        heads[tree] = git(tree, 'rev-parse', 'HEAD').stdout.strip()

    # Read again before publication; preserve unrelated task mappings.
    group = state['branch-group']
    groups = load_mapping(mapping_path, repo, group)
    mapping = groups[group]
    validate_mapping_snapshot(state, mapping)
    state['stop-task'] = False
    mapping.update({task: branch for task in state['remaining-branches']})
    write_json(mapping_path, groups)
    # Keep the original selection so retry cannot misclassify newly assigned tasks.
    adapt['task-branches'] = list(state['remaining-branches'])
    state['status'] = 'BRANCH_READY'
    state['message'] = ('已准备本次开发分支，刷新映射并从task-branches移除原已对应项。'
                        '依赖分支PR中的测试按要求暂不执行，移除不代表测试通过；剩余项交给后续开发。')
    state['head-commit'] = heads[repo]
    # Step 4 compares against the prepared branch before this batch's first edit.
    state.setdefault('op-plugin-commit', heads[plugin])
    state['op-plugin']['head-commit'] = heads[plugin]
    state['op-plugin'].pop('released-commit', None)
    state.pop('conflict-repository', None)
    state.pop('error', None)
    state.pop('conflict-files', None)
    adapt['git-control'] = state
    adapt['development-branch'] = branch
    adapt.pop('adapt-plan', None)
    adapt.pop('dispatcher', None)
    write_json(path, adapt)
    return result_from_state(state)


def prepare(basic_information, *, root=ROOT):
    root = Path(root).resolve()
    basic_path = Path(basic_information)
    if not basic_path.is_absolute():
        basic_path = root / basic_path
    basic_path = basic_path.resolve()
    runs = root / 'data/run_data'
    if (basic_path.name != 'basic_information.json' or basic_path.parent == runs
            or not basic_path.is_relative_to(runs)):
        raise ValueError('basic_information.json must belong to data/run_data/<run-id>')
    basic = read_object(basic_path)
    source = basic.get('torch_npu_latest_source')
    if not isinstance(source, str) or not source:
        raise ValueError('basic_information.json requires torch_npu_latest_source')
    repo = (root / source).resolve()
    if repo != root / 'data/source_code/torch_npu' or not (repo / '.git').exists():
        raise ValueError('Use the existing fixed data/source_code/torch_npu repository from Step 0')
    path = basic_path.parent / 'adapt-information.json'
    mapping_path = root / 'data/branch-mapping.json'
    with locked(root / 'data/source_code/.torchnpu-source.lock'):
        if Path(git(repo, 'rev-parse', '--show-toplevel').stdout.strip()).resolve() != repo:
            raise ValueError('Source path is not the repository root')
        adapt = read_object(path)
        if adapt.get('withdrawing-api'):
            raise ValueError('Resume the incomplete API withdrawal first')
        if adapt.get('withdrawn-apis') and adapt.get('task-branches') == []:
            return {'status': 'NO_ADAPTATION_REQUIRED', 'task-branches': []}
        request = validate_request(adapt)
        adapt['task-branches'] = list(request)
        group = branch_group(basic, root)
        mapping = load_mapping(mapping_path, repo, group)[group]
        previous = adapt.get('git-control')
        resumable = (isinstance(previous, dict) and previous.get('workflow-version') == 2
                     and previous.get('status') in PENDING | READY)
        if resumable:
            state = normalize_checkpoint(previous)
            if state.setdefault('branch-group', 'nightly') != group:
                raise ValueError('Step 0 environment group differs from the saved branch preparation')
            if request not in (state['requested-branches'], state['remaining-branches']):
                raise ValueError('Task selection changed during a pending preparation; finish the original operation first')
        elif isinstance(previous, dict) and previous.get('status') in PENDING:
            raise ValueError('This pending preparation uses the previous workflow; preserve and reconcile it before restarting')
        else:
            state = None
        try:
            plugin = plugin_repository(root, repo, basic)
            branch_refs = {tree: refs(tree) for tree in (repo, plugin)}
            if state is None or (state['mode'] == 'EXISTING_ONLY' and
                                 any(mapping.get(task) != state['original-mappings'].get(task) for task in request)):
                state = plan(request, mapping, branch_refs, group)
                state['branch-group'] = group
                save_state(path, adapt, state)
            return execute(repo, plugin, path, adapt, state, mapping_path, mapping, branch_refs)
        except Exception as error:
            if state is not None:
                state['status'] = 'FAILED'
                state['error'] = str(error)
                save_state(path, adapt, state)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--basic-information', required=True, type=Path)
    args = parser.parse_args()
    try:
        result = prepare(args.basic_information)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result['status'] in READY else 2
    except Exception as error:
        print(json.dumps({'status': 'BRANCH_PREPARATION_FAILED', 'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
