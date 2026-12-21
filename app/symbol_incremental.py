"""Trusted local disposable per-content cache; archive validation always runs."""
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from .symbol_index import index_archive, parse_source
from .symbol_store import VERSION

LIMIT = 256 * 1024
ENTRIES = 1024
CACHE_VERSION = VERSION + ':file-v1'


def incremental_index(db, project, raw):
    """Fail open to fresh analysis on cache corruption; never delete user files."""
    try:
        return _incremental_index(db, project, raw)
    except sqlite3.DatabaseError as exc:
        if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise
        stats = {"hits": 0, "parsed": 0, "cache_unavailable": True}
        def fresh(data, budget):
            stats["parsed"] += 1
            return parse_source(data, budget)
        return index_archive(raw, fresh), stats


def _incremental_index(db, project, raw):
    if not isinstance(project, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', project):
        raise ValueError('项目标识无效')
    stats = {'hits': 0, 'parsed': 0}
    with closing(sqlite3.connect(db, timeout=5)) as conn, conn:
        conn.execute('CREATE TABLE IF NOT EXISTS symbol_file_cache (project TEXT, digest TEXT, version TEXT, payload BLOB, checksum TEXT, PRIMARY KEY(project,digest,version))')
        def cached(data, budget):
            key = (project, hashlib.sha256(data).hexdigest(), CACHE_VERSION)
            row = conn.execute('SELECT payload,checksum FROM symbol_file_cache WHERE project=? AND digest=? AND version=? AND length(payload)<=?', (*key,LIMIT)).fetchone()
            if row and isinstance(row[0], bytes) and hashlib.sha256(row[0]).hexdigest() == row[1]:
                try:
                    symbols, calls, truncated = json.loads(row[0])
                    if isinstance(symbols,list) and isinstance(calls,list) and truncated is False and len(symbols)+len(calls) < budget:
                        stats['hits'] += 1
                        return symbols,calls,False
                except (ValueError,TypeError):
                    pass
            stats['parsed'] += 1
            result = parse_source(data,budget)
            if not isinstance(result,str) and not result[2]:
                payload = json.dumps(result,ensure_ascii=False).encode('utf-8')
                if len(payload)<=LIMIT:
                    conn.execute('INSERT OR REPLACE INTO symbol_file_cache VALUES (?,?,?,?,?)', (*key,payload,hashlib.sha256(payload).hexdigest()))

            return result
        report = index_archive(raw,cached)
        if stats["parsed"]:
            conn.execute('DELETE FROM symbol_file_cache WHERE rowid NOT IN (SELECT rowid FROM symbol_file_cache ORDER BY rowid DESC LIMIT ?)',(ENTRIES,))
    return report,stats
