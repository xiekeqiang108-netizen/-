"""Local metadata cache for trusted archives; never an execution authority."""
import hashlib
import json
import sqlite3
import sys
import re
from contextlib import closing
from .symbol_index import index_archive
from .batch_review import ARCHIVE

VERSION = 'ast-index-v2:' + sys.version.split()[0]
MAX_REPORT = 16 * 1024 * 1024
MAX_ENTRIES = 32


def cached_index(db, project, raw):
    if not isinstance(project, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', project):
        raise ValueError('项目标识无效')
    if not isinstance(raw, bytes) or not 0 < len(raw) <= ARCHIVE:
        raise ValueError('压缩包大小超限')
    digest = hashlib.sha256(raw).hexdigest()
    with closing(sqlite3.connect(db, timeout=5)) as conn, conn:
        conn.execute('CREATE TABLE IF NOT EXISTS symbol_cache (project TEXT, digest TEXT, version TEXT, payload TEXT NOT NULL, PRIMARY KEY(project,digest,version))')
        row = conn.execute('SELECT payload FROM symbol_cache WHERE project=? AND digest=? AND version=? AND length(CAST(payload AS BLOB))<=?', (project,digest,VERSION,MAX_REPORT)).fetchone()
        if row:
            try:
                report = json.loads(row[0])
                if report['schema'] == 1 and report['parser'] == 'python-ast' and isinstance(report['files'], list) and report['execution_allowed'] is False:
                    return report, True
            except (ValueError, TypeError, KeyError):
                pass
        report = index_archive(raw)
        payload = json.dumps(report, ensure_ascii=False, allow_nan=False)
        if len(payload.encode('utf-8')) <= MAX_REPORT:
            conn.execute('INSERT OR REPLACE INTO symbol_cache VALUES (?,?,?,?)', (project,digest,VERSION,payload))
            conn.execute('DELETE FROM symbol_cache WHERE rowid NOT IN (SELECT rowid FROM symbol_cache ORDER BY rowid DESC LIMIT ?)', (MAX_ENTRIES,))
        return report, False
