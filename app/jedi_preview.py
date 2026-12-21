"""Optional Jedi probe for trusted local source, not an execution authorization."""
from pathlib import Path


def locate(root, relative, line, column):
    import jedi
    root = Path(root).resolve(strict=True)
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix != '.py' or not path.is_file():
        raise ValueError('仅支持项目内 Python 文件')
    with path.open('rb') as stream:
        raw = stream.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise ValueError('源码大小超限')
    project = jedi.Project(str(root), added_sys_path=[str(root)], smart_sys_path=False, load_unsafe_extensions=False)
    script = jedi.Script(code=raw.decode('utf-8-sig'), path=str(path), project=project)
    targets = []
    for item in script.goto(line, column, follow_imports=True, follow_builtin_imports=False):
        if item.module_path is None:
            continue
        target = Path(item.module_path).resolve()
        if target.is_relative_to(root):
            targets.append({'path': target.relative_to(root).as_posix(), 'name': item.name, 'line': item.line})
    return {'parser': 'jedi', 'version': jedi.__version__, 'targets': targets[:20], 'truncated': len(targets)>20, 'runtime_resolution': False, 'execution_allowed': False, 'requires_full_regression': True}
