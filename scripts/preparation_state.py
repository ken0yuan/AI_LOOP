"""The basic_information.json contract shared by Step 0 producers."""
from contextlib import contextmanager
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

ENVIRONMENT = ('python_version', 'chip_type', 'os', 'architecture')
SOURCE_FIELDS = ('pytorch_source', 'torch_npu_latest_source', 'pytorch_source_commit', 'torch_npu_main_commit')
OP_PLUGIN_FIELDS = ('op_plugin_source', 'op_plugin_commit')
WHEEL_FIELDS = ('pytorch_version', 'pytorch_wheel', 'torch_npu_version', 'torch_npu_wheel')


# Includes obsolete version-result fields so older task files are cleaned on rewrite.
ENVIRONMENT_RESULT_FIELDS = ('python', 'venv', 'activate', 'installed_pytorch_version',
    'installed_torch_npu_version', 'environment_reused', 'environment_completed_at', 'environment_error')


def reset_environment(basic, status='NOT_READY'):
    updated = dict(basic)
    for key in ENVIRONMENT_RESULT_FIELDS:
        updated.pop(key, None)
    updated['environment_status'] = status
    return updated


def reset_source_preparation(basic):
    updated = reset_environment(basic)
    for key in OP_PLUGIN_FIELDS:
        updated.pop(key, None)
    updated['preparation_status'] = 'BASIC_READY'
    return updated


def relative_path(path, root):
    """Serialize a filesystem path relative to the AI_LOOP project root."""
    return Path(os.path.relpath(Path(path).absolute(), Path(root).absolute())).as_posix()


def relative_metadata(value, root):
    """Keep project paths portable while leaving URLs and identities intact."""
    path_keys = {'path', 'archive', 'preparation_record', 'defaults_path',
                 'requirements_defaults_path', 'pytorch_source', 'torch_npu_latest_source', 'op_plugin_source',
                 'pytorch_wheel', 'torch_npu_wheel', 'last-torchnpu-wheel', 'torch_npu_source', 'basic_information', 'bin',
                 'npu_smi_log', 'cann_version_file'}
    if isinstance(value, dict):
        return {key: relative_path(item, root) if key in path_keys and isinstance(item, str)
                and Path(item).is_absolute() else relative_metadata(item, root)
                for key, item in value.items()}
    if isinstance(value, list):
        return [relative_metadata(item, root) for item in value]
    return value


def write_json(path, value):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.'+path.name, delete=False) as out:
        tmp = Path(out.name)
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write('\n')
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def locked(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def target_profile(config):
    if not re.fullmatch(r'3\.\d+\.\d+', config['python_version']):
        raise ValueError('python_version must be a full CPython 3.x.y version')
    matches = [p for p in config['wheel_profiles']
               if all(p.get(k) == config.get(k) for k in ('os', 'architecture'))]
    if len(matches) != 1:
        raise ValueError('No unique wheel profile for os + architecture')
    return matches[0]


def config_snapshot(config):
    # Keep transport settings, never authentication material.
    if any(k in config for k in ('infrastructure_root', 'infrastructure_settings')):
        raise ValueError('Legacy infrastructure_* settings are unsupported; configure AI_LOOP obs directly')
    def obs_snapshot(obs):
        transport = obs.get('downloader') or {}
        return {'bucket': obs['bucket'], 'downloader': {k: transport[k] for k in
                ('type', 'bin', 'regional_proxy_endpoint', 'endpoint') if k in transport}}
    result = {'pytorch_repo': config['pytorch_repo'], 'torch_npu_repo': config['torch_npu_repo'],
            'torch_npu_fork_repo': config.get('torch_npu_fork_repo'),
            'op_plugin_fork_repo': config.get('op_plugin_fork_repo'),
            'obs_prefix': config['obs_prefix'], 'wheel_profiles': copy.deepcopy(config['wheel_profiles']),
            'obs': obs_snapshot(config['obs'])}
    if config.get('pytorch_source_obs_prefix'):
        result['pytorch_source_obs_prefix'] = config['pytorch_source_obs_prefix']
        if config.get('pytorch_source_obs'):
            result['pytorch_source_obs'] = obs_snapshot(config['pytorch_source_obs'])
    return result


def load_basic(path, data_root):
    path = Path(path).resolve()
    parent = (Path(data_root) / 'run_data').resolve()
    if path.name != 'basic_information.json' or path.parent == parent or not path.parent.is_relative_to(parent):
        raise ValueError('basic_information.json must belong to a task under data/run_data')
    basic = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(basic, dict):
        raise ValueError('basic_information.json must be a JSON object')
    for key in ENVIRONMENT:
        if not basic.get(key):
            raise ValueError('Missing target field in basic_information.json: ' + key)
    if not isinstance(basic.get('preparation_config'), dict):
        raise ValueError('basic_information.json has no preparation_config; initialize it with prepare_api_inputs.py')
    return path, basic


def task_config(basic):
    config = copy.deepcopy(basic['preparation_config'])
    config.update({k: basic[k] for k in ENVIRONMENT})
    target_profile(config)
    return config


def fixed_torch_release(path, basic):
    """Read active exact release pins, including included requirement/constraint files."""
    from pip._internal.network.session import PipSession
    from pip._internal.req.req_file import parse_requirements
    from pip._vendor.packaging.markers import default_environment
    from pip._vendor.packaging.requirements import Requirement, InvalidRequirement
    from pip._vendor.packaging.version import Version
    requirements = Path(path).parent/'requirements.txt'
    if not requirements.is_file():
        return None
    env = default_environment()
    full = basic['python_version']
    env.update(python_full_version=full, python_version='.'.join(full.split('.')[:2]),
               platform_machine=basic.get('architecture', env['platform_machine']))
    pins = set()
    specs = []
    with PipSession() as session:
        for entry in parse_requirements(str(requirements), session=session):
            try:
                req = Requirement(entry.requirement)
            except InvalidRequirement:
                continue
            if req.name.lower() != 'torch' or req.marker and not req.marker.evaluate(env):
                continue
            specs.append(req.specifier)
            for spec in req.specifier:
                if spec.operator == '==' and '*' not in spec.version:
                    version = Version(spec.version)
                    if not version.is_prerelease:
                        pins.add(version)
    if len(pins) > 1 or (pins and not all(s.contains(next(iter(pins))) for s in specs)):
        raise ValueError('Conflicting torch pins in requirements.txt')
    return next(iter(pins), None)


def require_nightly_task(path, basic):
    if fixed_torch_release(path, basic) is not None:
        raise ValueError('Fixed torch version: use scripts/prepare_fixed_wheels.py --basic-information '+str(path))


def state(basic, *, fixed_release=False):
    fields = (('pytorch_source', 'torch_npu_latest_source', 'torch_npu_main_commit', 'torch_npu_commit')
              if fixed_release else SOURCE_FIELDS)
    sources = all(basic.get(k) for k in fields)
    wheels = all(basic.get(k) for k in WHEEL_FIELDS)
    if sources and wheels and basic.get('torch_npu_commit') and all(basic.get(key) for key in OP_PLUGIN_FIELDS):
        return 'INPUTS_READY'
    return 'SOURCES_READY' if sources else 'WHEELS_READY' if wheels else 'BASIC_READY'


def publish(path, basic, updates, record_updates, *, root=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    updated = dict(basic, **updates)
    # Follow the initial wheel until this batch records a build of its own.
    last = basic.get('last-torchnpu-wheel')
    if 'torch_npu_wheel' in updates and (not last or last == basic.get('torch_npu_wheel')):
        updated['last-torchnpu-wheel'] = updates['torch_npu_wheel']
    updated.pop('api_names', None)
    updated = reset_environment(updated)
    updated = relative_metadata(updated, root)
    updated['preparation_status'] = state(updated, fixed_release=record_updates.get('wheel_source') == 'fixed-release')
    record_path = path.parent / 'log/step0-preparation.json'
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    record.update(record_updates)
    record = relative_metadata(record, root)
    record['status'] = updated['preparation_status']
    record.pop('error', None)
    record.pop('failed_stage', None)
    write_json(record_path, record)
    write_json(path, updated)
    return updated


def record_failure(path, stage, error):
    record_path = path.parent / 'log/step0-preparation.json'
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    record.update(status='FAILED', failed_stage=stage, error=str(error))
    write_json(record_path, record)
    basic=json.loads(path.read_text())
    basic.pop('api_names', None)
    basic = reset_source_preparation(basic)
    basic['preparation_status']='FAILED'
    write_json(path,basic)
