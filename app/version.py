"""Single source of release identity, independent of runtime data location."""
import json
from pathlib import Path

RELEASE = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()

def build_identity():
    path = Path(__file__).resolve().parents[1] / "BUILD_INFO.json"
    if not path.is_file():
        return RELEASE
    return json.loads(path.read_text(encoding="utf-8"))["build"]


BUILD = build_identity()
