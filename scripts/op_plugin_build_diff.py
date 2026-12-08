"""Save the plugin inputs of a wheel and remove only that build's Git-visible output."""
import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from pr_tracking import file_lock, save


def git(repo, *args, index=None, data=None):
    env = os.environ.copy()
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
    return subprocess.run(['git', '--literal-pathspecs', '-C', str(repo), *args],
                          input=data, stdout=subprocess.PIPE, env=env, check=True).stdout


def tree(repo, index=None):
    return git(repo, 'write-tree', index=index).decode().strip()


def working_tree(repo):
    # Include untracked source files and staged additions without changing the real index.
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / 'index'
        git(repo, 'read-tree', tree(repo), index=index)
        git(repo, 'add', '-A', '--', '.', index=index)
        return tree(repo, index)


def patch(repo, start, end, paths=()):
    return git(repo, 'diff', '--binary', '--full-index', '--no-renames', '--no-color',
               '--no-ext-diff', '--no-textconv', '--src-prefix=a/', '--dst-prefix=b/',
               start, end, '--', *paths)


def changed(repo, start, end):
    names = git(repo, 'diff', '--no-renames', '--name-only', '-z', start, end, '--')
    return {os.fsdecode(name) for name in names.split(b'\0') if name}


def entries(repo, revision, paths):
    result = {}
    if paths:
        for item in git(repo, 'ls-tree', '-r', '-z', revision, '--', *sorted(paths)).split(b'\0'):
            if item:
                entry, name = item.split(b'\t', 1)
                result[os.fsdecode(name)] = entry.decode('ascii')
    return result


def checked_patch(run, source, filename, digest):
    folder = (run / source['path']).parent.resolve()
    if folder.parent != (run / 'opplugin/build-diffs').resolve():
        raise ValueError('插件补丁位置与本次 run 不符')
    path = folder / filename
    if path.resolve() != path or source['path'] != (folder / 'source.patch').relative_to(run).as_posix():
        raise ValueError('插件补丁路径无效')
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f'插件补丁校验失败：{path}')
    return content


def saved_trees(repo, run, source, generated=None):
    # Reconstruct from the archived patches even after git gc has pruned temporary trees.
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / 'index'
        git(repo, 'read-tree', source['base'], index=index)
        def apply_file(name, digest):
            data = checked_patch(run, source, name, digest)
            if data:
                git(repo, 'apply', '--cached', '--whitespace=nowarn', '-', index=index, data=data)
            return tree(repo, index)
        before = apply_file('source.patch', source['sha256'])
        after = apply_file('generated.patch', generated) if generated else before
        return before, after


def reviewed_tree(repo, base, source_tree, pr_parent):
    if pr_parent == base:
        return source_tree
    # The publication branch can be consolidated onto newer upstream code.
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / 'index'
        git(repo, 'read-tree', pr_parent, index=index)
        delta = patch(repo, base, source_tree)
        if delta:
            git(repo, 'apply', '--cached', '--3way', '--whitespace=nowarn', '-', index=index, data=delta)
        return tree(repo, index)


def line_edits(repo, start_blob, end_blob, end_lines):
    """Git hunk coordinates are ranges in the same post-build blob for both sides."""
    diff = git(repo, 'diff', '--text', '--no-color', '--no-ext-diff', '--no-textconv',
               '--unified=0', '--inter-hunk-context=0', start_blob, end_blob, '--')
    for old, removed, new, added in re.findall(rb'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', diff, re.M):
        removed, added = int(removed or 1), int(added or 1)
        start, pos = int(old) - bool(removed), int(new) - bool(added)
        yield start, start + removed, end_lines[pos:pos + added]


def rebuild_tree(repo, before, after, current, paths):
    """Undo generation and retain later API edits on disjoint lines, including adjacent lines."""
    snapshots = [entries(repo, rev, paths) for rev in (before, after, current)]
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / 'index'
        git(repo, 'read-tree', before, index=index)
        for path in sorted(paths):
            items = [snapshot.get(path, '').split() for snapshot in snapshots]
            if any(not item or item[0] not in ('100644', '100755') for item in items):
                raise ValueError(f'构建后新增、删除或替换的文件又有修改，已保留：{path}')
            src, built, edited = [item[2] for item in items]
            blobs = [git(repo, 'cat-file', 'blob', sha) for sha in (src, built, edited)]
            if any(b'\0' in blob for blob in blobs):
                raise ValueError(f'构建后的二进制文件又有修改，已保留：{path}')
            source_lines, built_lines, edited_lines = [io.BytesIO(blob).readlines() for blob in blobs]
            changes = list(line_edits(repo, built, src, source_lines))
            changes.extend(line_edits(repo, built, edited, edited_lines))
            result = []
            cursor = 0
            previous = None
            for start, end, lines in sorted(changes, key=lambda edit: edit[:2]):
                if previous == (start, end, lines):
                    continue
                if start < cursor or (previous and previous[:2] == (start, end)):
                    raise ValueError(f'新的源码改动与上次构建改动重叠，已保留：{path}')
                result.extend(built_lines[cursor:start])
                result.extend(lines)
                cursor = end
                previous = start, end, lines
            result.extend(built_lines[cursor:])
            if any(not line.endswith(b'\n') for line in result[:-1]):
                raise ValueError(f'新的源码改动与上次构建的行尾改动重叠，已保留：{path}')
            blob = git(repo, 'hash-object', '-w', '--stdin', data=b''.join(result)).decode().strip()
            mode = items[0][0] if items[0][0] != items[1][0] else items[2][0]
            git(repo, 'update-index', '--add', '--cacheinfo', f'{mode},{blob},{path}', index=index)
        return tree(repo, index)


def cleanup_pending(run, repo, *, rebuilding=False):
    state = run / 'opplugin/pending-build.json'
    if not state.exists():
        return
    pending = json.loads(state.read_bytes())
    if (git(repo, 'branch', '--show-current').decode().strip() != pending['branch']
            or git(repo, 'rev-parse', 'HEAD').decode().strip() != pending['head']):
        raise ValueError('插件分支或 HEAD 已变化，请核对构建时的工作区')
    if 'generated' not in pending:
        raise ValueError('上次编译中断，未记录编译结束时的内容；请对照 source.patch 核对现场')
    before, after = saved_trees(repo, run, pending['source'], pending['generated'])
    generated = changed(repo, before, after)
    if generated:
        current = working_tree(repo)
        restore = generated & changed(repo, before, current)
        conflicts = restore & changed(repo, after, current)
        target = before
        if conflicts:
            if not rebuilding:
                raise ValueError('构建后文件又有修改，已保留：' + ', '.join(sorted(conflicts)))
            target = rebuild_tree(repo, before, after, current, conflicts)
        staged = entries(repo, tree(repo), generated)
        source_entries = entries(repo, before, generated)
        target_entries = entries(repo, target, conflicts)
        unsafe = [p for p in sorted(generated)
                  if staged.get(p) not in (pending['original_index'].get(p), source_entries.get(p))
                  and not (p in conflicts and staged.get(p) == target_entries.get(p))]
        if unsafe:
            raise ValueError('暂存区含有未经核对的构建差异，已保留：' + ', '.join(unsafe))
        if restore:
            undo = patch(repo, current, target, sorted(restore))
            if undo:
                git(repo, 'apply', '--check', '--whitespace=nowarn', '-', data=undo)
                git(repo, 'apply', '--whitespace=nowarn', '-', data=undo)
    state.unlink()


@contextmanager
def capture(run, repo, branch, head, base):
    root = run / 'opplugin/build-diffs'
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='build-', dir=root))
    initial_index = tree(repo)
    before = working_tree(repo)
    source_patch = patch(repo, base, before)
    path = folder / 'source.patch'
    path.write_bytes(source_patch)
    source = {'path': path.relative_to(run).as_posix(), 'base': base,
              'sha256': hashlib.sha256(source_patch).hexdigest()}
    state = run / 'opplugin/pending-build.json'
    pending = {'source': source, 'branch': branch, 'head': head}
    save(state, pending)
    try:
        yield source
    finally:
        if (git(repo, 'rev-parse', 'HEAD').decode().strip() != head
                or git(repo, 'branch', '--show-current').decode().strip() != branch):
            raise ValueError('构建期间插件分支或 HEAD 发生变化，已保留现场')
        after = working_tree(repo)
        generated = patch(repo, before, after)
        (folder / 'generated.patch').write_bytes(generated)
        save(state, dict(pending, generated=hashlib.sha256(generated).hexdigest(),
                         original_index=entries(repo, initial_index, changed(repo, before, after))))


def prepare(run):
    run = run.resolve()
    with file_lock(run / '.op-plugin-build.lock', wait=True):
        basic = json.loads((run / 'basic_information.json').read_bytes())
        if not basic.get('op_plugin_source'):
            return
        root = run.parent.parent.parent
        repo = (root / basic['op_plugin_source']).resolve()
        if (repo != (root / basic['torch_npu_latest_source'] / 'third_party/op-plugin').resolve()
                or Path(os.fsdecode(git(repo, 'rev-parse', '--show-toplevel')).strip()).resolve() != repo):
            raise ValueError('op_plugin_source 与本批插件源码目录不符')
        record = basic.get('last-torchnpu-wheel-sources', {}).get('opplugin', {})
        source = record.get('source_diff')
        if source:
            adapt = json.loads((run / 'adapt-information.json').read_bytes())
            branch = adapt['development-branch']
            if git(repo, 'branch', '--show-current').decode().strip() != branch:
                released = adapt.get('git-control', {}).get('op-plugin', {}).get('released-commit')
                if (released == source['base'] and not (run / 'opplugin/pending-build.json').exists()
                        and git(repo, 'branch', '--list', branch, '--format=%(objectname)').decode().strip() in ('', released)
                        and not checked_patch(run, source, 'source.patch', source['sha256'])):
                    return run / source['path']
                raise ValueError('当前插件分支与本批开发分支不符')
            if source['base'] != adapt.get('git-control', {}).get('op-plugin-commit', source['base']):
                raise ValueError('插件补丁起点与本批 Step 3 不符')
        cleanup_pending(run, repo)
        if source:
            expected, _ = saved_trees(repo, run, source)
            current = working_tree(repo)
            if current != expected:
                # A retry may run after Step 4.2 already consolidated the reviewed commit.
                parents = git(repo, 'rev-list', '--parents', '-n', '1', 'HEAD').decode().split()
                if (len(parents) != 2 or current != git(repo, 'rev-parse', 'HEAD^{tree}').decode().strip()
                        or current != reviewed_tree(repo, source['base'], expected, parents[1])):
                    raise ValueError('插件工作区与本批 wheel 的编译前 diff 不符，请核对源码并复测')
            return run / source['path']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', required=True, type=Path)
    args = parser.parse_args()
    try:
        source_path = prepare(args.run_dir)
        if source_path:
            print(source_path)
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'提交前清理失败：{error}\n')
