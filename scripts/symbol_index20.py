"""Read-only symbol index: python -m scripts.symbol_index20 project.zip"""
import argparse
import json
from pathlib import Path
from app.symbol_index import index_archive
from app.batch_review import ARCHIVE
from app.symbol_candidates import attach_candidates

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--candidates', action='store_true')
    args = parser.parse_args()
    with args.archive.open('rb') as stream:
        result = index_archive(stream.read(ARCHIVE + 1))
    if args.candidates:
        attach_candidates(result)
    print(json.dumps(result, ensure_ascii=True))
