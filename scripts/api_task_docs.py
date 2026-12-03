"""Keep version-matched official API pages inside an adaptation run."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urldefrag
from urllib.request import Request, urlopen

from extract_docs_inventory import BASE_URL, inventory_targets
from refresh_api_support_db import canonical, match_api_name, stage_output


def fetch_url(url):
    with urlopen(Request(url, headers={'User-Agent': 'AI_LOOP/API-docs'}), timeout=30) as response:
        return response.read(), response.geturl()


def save(path, data):
    temporary = stage_output(path, data)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def download_api_docs(run_dir, api_targets, version, *, fetch=None):
    """Map actual task API names to run-relative HTML files; never switch versions.

    api_targets contains canonical API names selected from the database and
    their verified representatives. Downloaded inventory and
    HTML remain available for retry, offline reuse, and subsequent stages.
    """
    if not api_targets:
        return {}
    if not re.fullmatch(r'main|[0-9]+\.[0-9]+', version):
        raise ValueError('Invalid API documentation version: ' + str(version))
    if any(not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', n, re.ASCII)
           for n in [*api_targets, *api_targets.values()]):
        raise ValueError('Invalid API documentation name')
    run = Path(run_dir).resolve()
    folder = run / 'api-docs' / version
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.resolve().is_relative_to(run):
        raise ValueError('api-docs must stay inside this run')
    fetch = fetch or fetch_url
    base = BASE_URL.format(version=version)
    inventory_url = base + '/objects.inv'
    manifest_path = folder / 'manifest.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    if manifest and (manifest.get('schema_version') != 1 or manifest.get('docs_version') != version
                     or manifest.get('inventory_url') != inventory_url):
        raise ValueError('API documentation cache belongs to a different version')
    inventory_path = folder / 'objects.inv'
    data = inventory_path.read_bytes() if inventory_path.is_file() else None
    if data is None or digest(data) != manifest.get('inventory_sha256'):
        data, final_url = fetch(inventory_url)
        if final_url != inventory_url:
            raise ValueError(f'API documentation inventory changed version or location: {final_url}')
        targets = inventory_targets(data, base)
        save(inventory_path, data)
        manifest = {'schema_version': 1, 'docs_version': version, 'inventory_url': inventory_url,
                    'inventory_sha256': digest(data), 'fetched_at_utc': datetime.now(timezone.utc).isoformat(),
                    'pages': {}, 'apis': {}}
    else:
        targets = inventory_targets(data, base)

    def persist():
        save(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))

    persist()
    result = {}
    for api, representative in api_targets.items():
        registered = match_api_name(canonical(representative), targets)
        if registered is None:
            registered = match_api_name(canonical(api), targets)
        if registered is None:
            raise ValueError(f'{api}: no official declaration in PyTorch {version} objects.inv; '
                             'API documentation is not ready')
        url = targets[registered]
        page_url, anchor = urldefrag(url)
        cached = manifest['pages'].get(page_url, {})
        relative = cached.get('path', '')
        path = run / relative if relative else None
        content = None
        if (path is not None and path.resolve().is_relative_to(folder.resolve())
                and path.is_file() and not path.is_symlink()):
            candidate = path.read_bytes()
            if digest(candidate) == cached.get('sha256'):
                content = candidate
        if content is None:
            try:
                content, final_url = fetch(page_url)
            except Exception as error:
                raise ValueError(f'{api}: cannot download PyTorch {version} API document {page_url}: {error}') from error
            if not final_url.startswith(base + '/'):
                raise ValueError(f'{api}: document redirected outside PyTorch {version}: {final_url}')
            if not re.search(rb'<!doctype\s+html|<html\b', content[:8192], re.I):
                raise ValueError(f'{api}: API documentation response is not HTML: {page_url}')
            filename = canonical(representative) + '-' + digest(page_url.encode('utf-8'))[:12] + '.html'
            path = folder / filename
            save(path, content)
            relative = path.relative_to(run).as_posix()
            manifest['pages'][page_url] = {'path': relative, 'sha256': digest(content),
                                         'bytes': len(content), 'downloaded_url': final_url}
        manifest['apis'][api] = {'canonical_api': representative, 'inventory_api': registered,
                                 'url': url, 'anchor': anchor, 'path': relative,
                                 'sha256': digest(content)}
        result[api] = relative
        persist()
    return result
