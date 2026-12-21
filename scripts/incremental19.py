"""Compare successive ZIP reviews with an isolated, in-memory parse cache."""
import argparse
import json
from pathlib import Path
from app.batch_review import inspect, ARCHIVE
from app.parse_cache import ImportCache


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path, nargs='+')
    args = parser.parse_args()
    cache = ImportCache()
    for path in args.archives:
        try:
            with path.open('rb') as stream:
                raw = stream.read(ARCHIVE + 1)
            before = cache.stats()
            report = inspect(raw, import_cache=cache)
            after = cache.stats()
            print(json.dumps({'archive': path.name, 'cache_hits': after['hits']-before['hits'], 'cache_misses': after['misses']-before['misses'], 'report': report}, ensure_ascii=True))
        except (OSError, ValueError) as exc:
            parser.exit(2, f'Review failed: {exc}\n')


if __name__ == '__main__':
    main()
