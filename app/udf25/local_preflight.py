"""Local integration handoff: no source execution or automatic upload."""
import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone
from .preflight import inspect_zip


def build_report(source, output):
    source = Path(source).resolve(strict=True)
    output = Path(output)
    if source.suffix.lower() != '.zip':
        raise ValueError('请选择源码 ZIP')
    if output.suffix.lower() != '.json':
        raise ValueError('报告必须为 JSON 文件')
    with source.open('rb') as stream:
        before = hashlib.file_digest(stream, 'sha256').hexdigest()
    result = inspect_zip(source)
    with source.open('rb') as stream:
        after = hashlib.file_digest(stream, 'sha256').hexdigest()
    if before != after:
        raise ValueError('检查期间源码发生变化，请重新检查')
    result.update(archive_sha256=after, created_at=datetime.now(timezone.utc).isoformat(), source_execution=False, database_modified=False, integration_approved=False)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk(); root.withdraw()
    try:
        messagebox.showinfo('UDF 集成预检', '请选择已脱敏的第24版源码ZIP。不会运行源码、修改数据库或自动上传。')
        source = filedialog.askopenfilename(filetypes=[('ZIP', '*.zip')])
        if not source: return
        output = filedialog.asksaveasfilename(defaultextension='.json', initialfile='integration_inventory_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json', filetypes=[('JSON', '*.json')])
        if not output: return
        result = build_report(source, output)
        messagebox.showinfo('预检完成', f"Python文件：{len(result['python_files'])}\n接口候选：{len(result['route_candidates'])}\n报告：{output}\n请先核对并脱敏报告，再手动上传。未批准集成。")
    except Exception as exc:
        messagebox.showerror('预检失败', str(exc))
    finally:
        root.destroy()

if __name__ == '__main__': main()
