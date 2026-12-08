"""Resolve the batch's latest torch-npu wheel, or register a successful rebuild."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
from urllib.parse import quote
import zipfile

from fetch_nightly_wheels import wheel_info
from preparation_state import load_basic, locked, relative_path, sha256, task_config, write_json

ROOT = Path(__file__).resolve().parents[1]
FIELD = 'last-torchnpu-wheel'


def task_wheel(basic_path, built_wheel=None, *, root=ROOT, clean=False, sources=None):
    root = Path(root).resolve()
    basic_path, _ = load_basic(basic_path, root/'data')
    run = basic_path.parent
    batch_id = quote(run.relative_to(root/'data/run_data').as_posix(), safe='')
    archive = root/'data/wheels/builds'/batch_id
    with locked(run/'log/.step0-entry.lock'):
        _, basic = load_basic(basic_path, root/'data')
        if archive.resolve() != archive:
            raise ValueError(f'Unexpected batch wheel directory: {archive}')
        if clean:
            if built_wheel is not None:
                raise ValueError('Cannot register and clean wheels at the same time')
            selected = basic.get(FIELD)
            if selected and (root/selected).is_relative_to(archive):
                basic.pop(FIELD)
                basic.pop(FIELD + '-sources', None)
                if basic.get('torch_npu_wheel'):
                    basic[FIELD] = basic['torch_npu_wheel']
                write_json(basic_path, basic)
            if archive.exists():
                shutil.rmtree(archive)
            return archive
        if built_wheel is None:
            selected = basic.get(FIELD, basic.get('torch_npu_wheel'))
            if not selected:
                raise ValueError('No torch-npu wheel recorded for this batch')
            path = (root/selected).resolve(strict=True)
            if not path.is_file() or path.suffix != '.whl':
                raise ValueError(f'Invalid recorded wheel: {path}')
            if path.parent.parent in (archive, run/'wheels') and sha256(path) != path.parent.name:
                raise ValueError(f'Recorded wheel checksum mismatch: {path}')
            return path

        source = Path(built_wheel).resolve(strict=True)
        archive.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=archive) as temporary:
            staged = Path(temporary)/source.name
            shutil.copyfile(source, staged)
            info = wheel_info(staged, task_config(basic))
            if info['name'] != 'torch-npu':
                raise ValueError(f'Expected a torch-npu wheel: {source.name}')
            destination = archive/info['sha256']/source.name
            if destination.resolve() != destination:
                raise ValueError(f'Unexpected batch wheel destination: {destination}')
            destination.parent.mkdir(exist_ok=True)
            staged.replace(destination)
        selected = relative_path(destination, root)
        if sources is not None:
            basic[FIELD + '-sources'] = sources
        elif selected != basic.get(FIELD):
            basic.pop(FIELD + '-sources', None)
        basic[FIELD] = selected
        write_json(basic_path, basic)
        return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--basic-information', required=True, type=Path)
    parser.add_argument('--sources', type=json.loads, help=argparse.SUPPRESS)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--built-wheel', type=Path, help='The exact .whl produced by this build')
    action.add_argument('--clean-built-wheels', action='store_true', help='Remove this batch archive before deleting the run')
    args = parser.parse_args()
    try:
        print(task_wheel(args.basic_information, args.built_wheel, clean=args.clean_built_wheels, sources=args.sources))
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f'{error}\n')
