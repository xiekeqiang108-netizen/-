"""Private subprocess entry point for trusted local projects only."""
import json
import sys
import warnings
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    # 子进程输出必须保持纯 JSON 协议，禁止依赖库警告混入 stdout/stderr。
    warnings.filterwarnings('ignore')
    from app.jedi_preview import locate
    args = json.loads(sys.stdin.read(32768))
    print(json.dumps(locate(*args), ensure_ascii=True))
