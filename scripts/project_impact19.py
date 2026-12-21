"""Usage: python -m scripts.project_impact19 report.json changed/path.py"""
import argparse
import json
from pathlib import Path
from app.project_impact import analyze_impact


def main():
    parser = argparse.ArgumentParser(description='Read-only static change impact hints')
    parser.add_argument('report', type=Path)
    parser.add_argument('changed', nargs='+')
    args = parser.parse_args()
    try:
        with args.report.open('rb') as f:
            raw = f.read(24 * 1024 * 1024 + 1)
        if len(raw) > 24 * 1024 * 1024:
            raise ValueError('Report exceeds 24 MiB')
        report = json.loads(raw)
        index = report['dependency_index']
        result = analyze_impact(index, args.changed)
        result['report_graph_partial'] = report.get('graph_partial') is not False or bool(report.get('skipped_total'))
        print(json.dumps(result, ensure_ascii=True, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f'Invalid report: {exc}\n')


if __name__ == '__main__':
    main()
