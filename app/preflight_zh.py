"""Read-only Chinese guidance for the existing startup preflight report."""
import argparse
import json
from pathlib import Path

BLOCKERS = {
    'python_3_12_required': '需要 Python 3.12；安装官方 64 位版本并重新建立虚拟环境，不要删除项目数据。',
    'dependencies_not_ready': '依赖未就绪；关闭 UDF 后运行安装脚本，检查 pip 安装结果。',
    'database_requires_offline_review': '数据库需要离线检查；停止 UDF，保留数据库及 WAL/SHM 文件，先备份再检查。禁止直接删除数据库或日志文件。',
    'port_8000_busy': '8000 端口已占用；确认占用程序并正常退出，不要强制结束未知进程。',
    'disk_below_1_gib': '磁盘剩余不足 1 GiB；清理无关文件或迁移至空间充足的磁盘。不要删除备份。',
}
WARNINGS = {
    'owner_password_required_at_start': '启动时需要设置至少32字符的管理员密码。',
    'office_memory_below_6_gib': '可用内存不足6 GiB；先关闭不需要的应用。',
    'git_not_found': '未找到 Git；版本管理功能可能受限。',
    'docker_not_found': '未找到 Docker；隔离容器功能未就绪。',
    'ollama_not_found': '未找到 Ollama；本地模型功能未就绪。',
    'nvidia-smi_not_found': '未找到 NVIDIA 监控工具；显卡监控可能不可用。',
}


def translate(report):
    if not isinstance(report, dict) or not isinstance(report.get('checks'), dict):
        raise ValueError('报告格式无效')
    for key in ('blockers', 'warnings'):
        if not isinstance(report.get(key), list) or not all(isinstance(x, str) for x in report[key]):
            raise ValueError('报告格式无效')
    checks = report['checks']
    deps = checks.get('dependencies', [])
    if not isinstance(deps, list):
        raise ValueError('依赖清单格式无效')
    missing = []
    for row in deps:
        if not isinstance(row, dict):
            raise ValueError('依赖条目格式无效')
        if row.get('status') != 'ok':
            missing.append({k: row.get(k) for k in ('name','required','installed','status')})
    state = checks.get('database', 'unknown')
    advice = {
        'hardlinked': '数据库存在多个硬链接，请停止服务并使用独立副本核查。',
        'foreign_key_error': '发现外键引用异常，请保留原库并从已验证备份演练恢复。',
        'sidecars_present': '存在 WAL、SHM 或日志文件，请正常关闭所有写入程序并保留整套文件。',
        'invalid': '数据库为空或完整性检查失败，请保留原件。',
        'new': '当前目录没有数据库，若预期有旧数据请先核对目录。',
        'ok': '已通过快速检查和外键检查。'
    }
    if not isinstance(state,str):
        raise ValueError('数据库状态格式无效')
    ready = state in ('new','ok','unknown') and checks.get('dependency_status','ok')=='ok' and report.get('preflight_ok') is True and not report['blockers'] and not missing
    return {'数据库提示': advice.get(state,'数据库状态未确认。'), '环境检查通过': ready, '生产验收通过': False,
            '阻塞问题': [BLOCKERS.get(x, '未知阻塞项；请保留原报告并人工检查。') for x in report['blockers']],
            '注意事项': [WARNINGS.get(x, '未知警告；请人工检查原报告。') for x in report['warnings']],
            '异常依赖': missing, '说明': '只读诊断，不执行安装、修复、删除或启动；环境检查不等于实机验收。'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report', type=Path)
    args = p.parse_args()
    try:
        if args.report:
            with args.report.open('rb') as f:
                raw = f.read(1024*1024+1)
            if len(raw)>1024*1024:
                raise ValueError('报告超过1 MiB')
            report = json.loads(raw)
        else:
            from app.startup_preflight import inspect_environment, runtime_root
            report = inspect_environment(runtime_root())
        result = translate(report)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result['环境检查通过'] else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print('诊断失败，请检查报告格式、运行目录及权限。错误类型：'+type(exc).__name__)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
