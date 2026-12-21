"""生成干净的 UDF 发布源码目录（不包含虚拟环境、测试、历史证据和用户数据）。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
SKIP_PARTS = {'__pycache__', '.pytest_cache', '.udf21', '.venv'}

ROOT_FILES = (
    '.env.example',
    '.trae/rules/udf.md',
    'BUILD_INFO.json',
    'README.md',
    'TRAE_START.md',
    'UDF_21ABC.md',
    'VERSION',
    '安装并启动UDF.bat',
    '环境自检.bat',
    '启动UDF.bat',
    'START_21.bat',
    'TRIAL_20P.bat',
    'requirements-features.txt',
    'requirements-runtime.txt',
    'requirements-win64-py312.constraints',
)
DOC_FILES = (
    'docs/ARCHITECTURE.md',
    'docs/DATABASE.md',
    'docs/R10A_WINDOWS_INSTALL.md',
    'docs/RELEASE_PACKAGING.md',
    'docs/V10.0_QUICKSTART_CN.md',
    'docs/WINDOWS_TEST_REPORT_21ABC.md',
)
RUNTIME_SCRIPTS = (
    'scripts/core20p.py',
    'scripts/install.ps1',
    'scripts/prepare_release.py',
    'scripts/start.ps1',
    'scripts/windows_job.py',
)
RUNTIME_EXAMPLES = ('examples/LineUnique20O.zip',)


def _copy_file(relative: str, target: Path) -> None:
    source = SOURCE / relative
    if not source.is_file():
        raise FileNotFoundError(f'Missing release source file: {relative}')
    destination = target / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _copy_tree(relative: str, target: Path) -> None:
    source = SOURCE / relative
    if not source.is_dir():
        raise FileNotFoundError(f'Missing release source directory: {relative}')

    def ignore(directory: str, names: list[str]) -> set[str]:
        return {
            name for name in names
            if name in SKIP_PARTS or name.endswith('.pyc') or name in {'__pycache__'}
        }

    shutil.copytree(source, target / relative, ignore=ignore)


def build_release(target: Path) -> dict:
    """Copy the runtime allowlist into an empty/non-existent target and write a manifest."""
    target = Path(target).resolve()
    if target == SOURCE or SOURCE in target.parents:
        raise ValueError('Release target must be outside the source tree')
    if target.exists() and any(target.iterdir()):
        raise FileExistsError('Release target must be empty or absent; nothing was modified')
    target.mkdir(parents=True, exist_ok=True)

    _copy_tree('app', target)
    _copy_tree('handoff', target)
    for relative in (*ROOT_FILES, *DOC_FILES, *RUNTIME_SCRIPTS, *RUNTIME_EXAMPLES):
        _copy_file(relative, target)
    # 发布目录中的 requirements.txt 只包含运行依赖，启动预检与安装入口可直接使用。
    runtime_requirements = (SOURCE / 'requirements-runtime.txt').read_bytes()
    (target / 'requirements.txt').write_bytes(runtime_requirements)

    files = {}
    for path in sorted(target.rglob('*')):
        if not path.is_file() or path.name == 'RELEASE_MANIFEST.json':
            continue
        relative = path.relative_to(target).as_posix()
        if any(part in SKIP_PARTS for part in relative.split('/')):
            continue
        files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()

    build_info = json.loads((SOURCE / 'BUILD_INFO.json').read_text(encoding='utf-8'))
    manifest = {
        'build': build_info.get('build'),
        'version': (SOURCE / 'VERSION').read_text(encoding='utf-8').strip(),
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'requirements': 'runtime-only (requirements.txt copied from requirements-runtime.txt)',
        'excluded': ['.venv', '.udf21', 'tests', 'examples(except LineUnique20O.zip)',
                     'docs(history/evidence)', 'user data', 'backups', 'SHA256SUMS.txt'],
        'file_count': len(files),
        'total_bytes': sum((target / rel).stat().st_size for rel in files),
        'files': files,
    }
    (target / 'RELEASE_MANIFEST.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline=''
    )
    return {
        'target': str(target),
        'build': manifest['build'],
        'file_count': manifest['file_count'],
        'total_bytes': manifest['total_bytes'],
        'total_mb': round(manifest['total_bytes'] / 1024 / 1024, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', required=True, help='Empty or non-existent release directory outside the source tree')
    args = parser.parse_args()
    try:
        summary = build_release(Path(args.target))
    except (FileExistsError, FileNotFoundError, ValueError, OSError) as exc:
        print(f'Release preparation failed: {exc}')
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
