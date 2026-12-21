"""Interactive local wrapper. Never stores an approval or initiates a delivery."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def request(args):
    completed = subprocess.run(
        [sys.executable, "-m", "app.delivery_recovery", *args],
        capture_output=True,
        text=True,
        shell=False,
        check=False,
    )
    if completed.returncode not in (0, 3):
        print("未能核对。请先停服并检查路径、提案、恢复点和未完成操作。")
        print(completed.stdout.strip()[:400])
        return None
    value = json.loads(completed.stdout)
    if completed.returncode == 3:
        print("已回滚，但未通过容器验证。请勿再次回滚。")
    return value


def number(prompt):
    value = input(prompt).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,17}", value):
        raise ValueError("请输入正整数")
    return value


def main():
    os.chdir(Path(__file__).resolve().parents[1])
    print("当前运行目录", Path(os.getenv("UDF_RUNTIME_ROOT") or Path.cwd()).absolute())
    print("请先关闭 UDF 和其他写入程序，备份完整运行目录。")
    print(
        "1  查看项目交付记录\n2  预览最新交付的回滚\n3  检查未完成的交付或回滚\n回车退出"
    )
    choice = input("请选择 ").strip()
    if choice not in ("1", "2", "3"):
        return
    if choice == "3":
        args = ["--pending"]
    else:
        pid = number("项目数字 ID ")
        if choice == "1":
            rows = request(["--history", pid])
            if rows is not None:
                print("记录数", len(rows))
                for row in rows:
                    print(
                        "回滚" if row["rollback_of"] else "交付",
                        "提案",
                        row["proposal"],
                        "恢复点",
                        row["id"],
                    )
                    print("提交", row["head"], "→", row["after"])
            return
        args = ["--rollback", pid, number("已交付提案数字 ID ")]
    preview = request(args)
    if preview is None:
        return
    print(
        "项目",
        preview["project"],
        "提案",
        preview["proposal"],
        "恢复点",
        preview["point"],
    )
    if choice == "2":
        print("将恢复的文件", json.dumps(preview["restore"], ensure_ascii=False))
        print(
            "将移出当前版本的新增文件",
            json.dumps(preview["remove_added"], ensure_ascii=False),
        )
        print("将新建反向提交并把该提案标记为 rolled_back。本助手不执行项目测试。")
    else:
        print("原操作", "回滚" if preview["rollback_of"] else "交付")
        print(
            {
                "verified": "已提交，核对完成后归档标记",
                "cancel_unapplied": "代码和提案仍为原状态，将取消未执行操作",
                "commit_metadata": "代码已提交，将补记提案状态与审计",
            }[preview["step"]]
        )
    print("本次审批值", preview["approval"])
    approval = input("只预览请直接回车。确认执行请粘贴以上完整审批值 ").strip()
    if approval != preview["approval"]:
        print("未执行。")
        return
    result = request([*args, "--approve", approval])
    if result is not None:
        print("核对结果", result["step"], "当前提交", result["head"])
        print("请继续核对实际业务。核对文件和数据库不会代替业务测试。")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError, OSError, ValueError, KeyError):
        print("操作停止。若已经提交审批，请先检查未完成记录，避免重复执行。")
        raise SystemExit(2) from None
