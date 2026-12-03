#!/usr/bin/env python3
"""Prepare an adaptation task identifier array from APIs in the problem description."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from api_refresh_runtime import locked
from api_task_docs import download_api_docs

from refresh_api_support_db import NIGHTLY_TABLE, ROOT, OFFLINE_STATES, match_api_name, read_json, resolve, stage_output, support_table

TOKENS = re.compile(r'(?<![A-Za-z0-9_.])[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*')
QUOTED_API = re.compile(r'`\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\s*`')


def extract_apis(description, rows):
    """Match complete identifiers, never a parent prefix of a longer API name."""
    description = re.sub(r'https?://[^\s`<>]+', ' ', description)
    explicit_bare = {m.group(1) for m in QUOTED_API.finditer(description)}
    api_label = re.compile(r'\bAPI\b\s*[:：]?\s*`?([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)', re.I)
    labelled = {m.group(1) for m in api_label.finditer(description)}
    explicit_bare.update(labelled)
    if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', description.strip()):
        explicit_bare.add(description.strip())
    names, missing = [], []
    for token in TOKENS.finditer(description):
        query = token.group()
        if '.' not in query and query not in explicit_bare:
            continue
        name = match_api_name(query, rows)
        if name is not None:
            if name not in names:
                names.append(name)
        elif query.startswith(('torch.', 'torch_npu.', 'Tensor.')) or query in explicit_bare:
            if query not in missing:
                missing.append(query)
    if missing:
        raise ValueError('APIs not registered in database: ' + ', '.join(missing))
    if not names:
        raise ValueError('No registered API found in problem-description; use explicit full API names')
    return names


def prepare(basic_information, database=None, *, root=ROOT):
    with locked(Path(root) / 'data/source_code/.torchnpu-source.lock'):
        return _prepare(basic_information, database, root=root)


def _prepare(basic_information, database, *, root):
    root = Path(root).resolve()
    basic_path = resolve(basic_information, root)
    basic = read_json(basic_path)
    description = basic.get('problem-description') if isinstance(basic, dict) else None
    if not isinstance(description, str) or not description.strip():
        raise ValueError('basic_information.json requires a nonempty problem-description')
    table = support_table(basic, root)
    new_apis = description.strip() == 'New API needs adaptation'
    if new_apis and table != NIGHTLY_TABLE:
        raise ValueError(f'{table}: fixed-version tasks require explicit API names')
    database = resolve(database or 'data/api-support.sqlite3', root)
    if not database.is_file():
        raise ValueError(f'Existing API database missing: {database}')
    output = basic_path.parent / 'adapt-information.json'
    if output.resolve() in {database.resolve(), basic_path.resolve()} or output.resolve().parent != basic_path.parent.resolve():
        raise ValueError('adapt-information.json must be inside this run directory')
    conn = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            raise ValueError(f'API support table missing: {table}')
        columns = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
        needed = {'API名称', '本地是否适配', '是否对外', '是否支持', 'API真正名字', '适配策略'}
        if not needed <= columns:
            raise ValueError(f'{table}: missing columns: ' + ', '.join(sorted(needed - columns)))
        conn.row_factory = sqlite3.Row
        records = conn.execute(f'SELECT "API名称","本地是否适配","是否对外","是否支持","API真正名字","适配策略" FROM "{table}"').fetchall()
    finally:
        conn.close()
    rows = {row['API名称']: dict(row) for row in records}
    if len(rows) != len(records):
        raise ValueError('API名称 must be unique in the support database')
    deferred_path = basic_path.parent / 'log/api-refresh/deferred-apis.json'
    deferred = set()
    if table == NIGHTLY_TABLE and deferred_path.is_file():
        pending = read_json(deferred_path)
        if not isinstance(pending, list) or not all(isinstance(n, str) and n for n in pending):
            raise ValueError('Invalid current-run deferred API names')
        deferred = {match_api_name(n, rows) or n for n in pending}
    if new_apis:
        names = read_json(basic_path.parent / 'api-refresh/added-apis.json')
        if not isinstance(names, list) or not all(isinstance(name, str) and name for name in names):
            raise ValueError('added-apis.json must be an API name array from this run refresh')
        missing = [name for name in names if name not in rows]
        if missing:
            raise ValueError('APIs not registered in database: ' + ', '.join(missing))
        names = list(dict.fromkeys(names))
    else:
        try:
            names = extract_apis(description, set(rows) | deferred)
        except ValueError as error:
            raise ValueError(f'{table}: {error}') from error
    branches, skipped, reasons, resolved = [], [], {}, {}
    doc_targets = {}
    result = read_json(output) if output.exists() else {}
    if not isinstance(result, dict):
        raise ValueError('Existing adapt-information.json must be a JSON object')
    if result.get('withdrawing-api'):
        raise ValueError('Resume the incomplete API withdrawal first')
    withdrawn = set(result.get('withdrawn-apis', []))
    unavailable = False
    for name in names:
        if name in deferred:
            skipped.append(name)
            reasons[name] = '本轮文档与wheel尚未同步，暂缓适配'
            unavailable = True
            continue
        row = rows[name]
        if row['是否对外'] != '是' or row['是否支持'] in OFFLINE_STATES:
            skipped.append(name)
            reasons[name] = '原名称不是可用的对外API'
            unavailable = True
            continue
        target = row['API真正名字'] or name
        if target in deferred:
            skipped.append(name)
            reasons[name] = '正名本轮文档与wheel尚未同步，暂缓适配'
            unavailable = True
            continue
        if name in withdrawn or target in withdrawn:
            skipped.append(name)
            reasons[name] = '本批已撤回'
            continue
        representative = rows.get(target)
        if representative is None or representative['API真正名字']:
            raise ValueError(f'{name}: invalid API真正名字; repair the representative relationship')
        if representative['是否对外'] != '是' or representative['是否支持'] in OFFLINE_STATES:
            skipped.append(name)
            reasons[name] = '正名不是可用的对外API'
            unavailable = True
            continue
        resolved[name] = target
        if representative['适配策略'] == '已支持':
            skipped.append(name)
            reasons[name] = '正名的适配策略已支持'
            unavailable = True
            continue
        if representative['本地是否适配'] == '是':
            branch = 'adapt-' + target
            if branch not in branches:
                branches.append(branch)
                doc_targets[branch[len('adapt-'):]] = target
        elif representative['本地是否适配'] == '否':
            skipped.append(name)
            reasons[name] = '正名的本地是否适配为否'
        else:
            raise ValueError(f'{name}: 本地是否适配 must be 是 or 否')
    summary = {'matched': len(names), 'skipped_apis': skipped, 'skip_reasons': reasons,
               'resolved_apis': resolved}
    if not branches and not output.exists():
        return {'status': 'NO_ADAPTATION_REQUIRED', **summary}
    previous = result.get('git-control')
    original_request = (previous.get('requested-branches') if isinstance(previous, dict)
                        and previous.get('workflow-version') == 2 else None)
    current_request = result.get('task-branches')
    if isinstance(current_request, dict):
        current_request = list(current_request.values())
    if isinstance(original_request, dict):
        original_request = list(original_request.values())
    if current_request != branches and original_request != branches:
        pending = isinstance(previous, dict) and previous.get('status') in {
            'PREPARING', 'MERGE_CONFLICT', 'MERGE_PENDING', 'FAILED'}
        if pending and branches and not unavailable:
            raise ValueError('Finish the pending Step 3 preparation before changing the API selection')
        if branches and not pending:
            result.pop('development-branch', None)
            result.pop('git-control', None)
            result.pop('api-status', None)
    if current_request != branches or not branches:
        result.pop('adapt-plan', None)
        result.pop('dispatcher', None)
    if not branches:
        result.pop('api-status', None)
    if branches:
        version = 'main' if table == NIGHTLY_TABLE else table.removeprefix(NIGHTLY_TABLE + '_')
        result['api-docs'] = download_api_docs(basic_path.parent, doc_targets, version)
    else:
        result.pop('api-docs', None)
    result['task-branches'] = branches
    content = (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    temporary = stage_output(output, content)
    try:
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return {'status': 'ADAPT_INFORMATION_READY' if branches else 'NO_ADAPTATION_REQUIRED',
            **summary, 'branches': len(branches), 'output': str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--basic-information', required=True, type=Path)
    parser.add_argument('--database', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.basic_information, args.database), ensure_ascii=False))
        return 0
    except Exception as error:
        print('ADAPT_INFORMATION_FAILED: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
