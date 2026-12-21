"""Interactive launcher. Never installs packages or runs selected tests."""
import sys
from pathlib import Path
import subprocess

from focus import TOPICS
ROOT=Path(__file__).resolve().parent.parent

def run(*args):
    return subprocess.call([sys.executable,str(ROOT/'handoff/udf21.py'),*args],cwd=ROOT)

def main():
    if not (ROOT/'.udf21/baseline.json').is_file():
        print('首次使用将记录当前底座文件作为比对基线，不代表已验收。')
        if input('确认使用当前目录作为基线？输入 YES 继续 ').strip()!='YES':return 1
        if run('baseline','--confirm'):return 1
    keys=list(TOPICS)
    for i,key in enumerate(keys,1):print(f'{i:2}  {key:10}  {TOPICS[key][0]}')
    value=input('请输入主题编号，直接回车只更新地图 ').strip()
    if not value:return run('index')
    if not value.isdecimal() or not 1<=int(value)<=len(keys):return 1
    status=run('plan',keys[int(value)-1])
    if not status:print('可在 TRAE 中仅引用 .udf21/CONTEXT.md，或复制上面的摘要。')
    return status

if __name__=='__main__':
    sys.exit(main())
