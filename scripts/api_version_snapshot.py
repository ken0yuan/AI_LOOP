"""Snapshot the previous API release when the nightly source version changes."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

TABLE = 'API支持数据'
COLUMN = 'api首次出现版本'


def release(value):
    match = re.fullmatch(r'(\d+)\.(\d+)(?:\.\d+[a-zA-Z0-9.+-]*)?', value or '')
    if not match:
        raise ValueError(f'Invalid PyTorch version: {value!r}')
    return tuple(map(int, match.groups()))


def snapshot_table(conn, version):
    """Clone schema and rows through this release; existing snapshots stay intact."""
    cutoff = release(version)
    target = TABLE + '_' + '.'.join(map(str, cutoff))
    if conn.execute('SELECT 1 FROM sqlite_master WHERE name=?', (target,)).fetchone():
        return {'table': target, 'created': False,
                'rows': conn.execute(f'SELECT count(*) FROM "{target}"').fetchone()[0]}
    schema = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone()
    if schema is None:
        raise ValueError(f'Missing source table: {TABLE}')
    columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{TABLE}")')}
    if COLUMN not in columns:
        raise ValueError(f'Missing version column: {COLUMN}')
    names = [(name,) for name, first_seen in conn.execute(f'SELECT "API名称","{COLUMN}" FROM "{TABLE}"')
             if release(first_seen) <= cutoff]
    conn.execute(f'CREATE TABLE "{target}" ' + schema[0][schema[0].index('('):])
    conn.executemany(f'INSERT INTO "{target}" SELECT * FROM "{TABLE}" WHERE "API名称"=?', names)
    return {'table': target, 'created': True, 'rows': len(names)}


def check_version(database, version_file, *, snapshot_version=None):
    """Commit a snapshot before updating the baseline, making retries harmless."""
    database, version_file = Path(database).resolve(), Path(version_file).resolve()
    if not database.is_file():
        raise ValueError(f'Existing API database missing: {database}')
    current = version_file.read_text(encoding='utf-8').strip()
    current_release = release(current)
    state = database.parent / 'api-version-state.json'
    previous = json.loads(state.read_text(encoding='utf-8'))['version'] if state.exists() else None
    previous_release = release(previous) if previous is not None else None
    changed = previous is not None and previous != current
    target = snapshot_version
    if target is None and previous_release is not None and previous_release != current_release:
        target = '.'.join(map(str, previous_release))
    if snapshot_version is not None and release(snapshot_version) > current_release:
        raise ValueError('Cannot snapshot a future PyTorch release')
    result = {'previous_version': previous, 'current_version': current, 'version_changed': changed,
              'table': None, 'created': False}
    if target is not None:
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            result.update(snapshot_table(conn, target))
    if previous != current:
        fd, name = tempfile.mkstemp(prefix='.api-version-', suffix='.tmp', dir=state.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump({'version': current, 'version_file': str(version_file)}, stream, ensure_ascii=False)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, state)
        finally:
            temporary.unlink(missing_ok=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--version-file', required=True, type=Path)
    parser.add_argument('--snapshot-version', help='Explicitly backfill an earlier release table')
    args = parser.parse_args()
    print(json.dumps(check_version(args.database, args.version_file,
                                   snapshot_version=args.snapshot_version), ensure_ascii=False))


if __name__ == '__main__':
    main()
