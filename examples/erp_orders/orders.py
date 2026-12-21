"""Offline synthetic order ledger. Store-scoped API, not an authentication boundary."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

CURRENCIES = {'USD': 2, 'EUR': 2, 'GBP': 2, 'JPY': 0, 'CAD': 2, 'AUD': 2}
MARKETS = {'US':'USD','CA':'CAD','UK':'GBP','DE':'EUR','FR':'EUR','IT':'EUR','ES':'EUR','JP':'JPY','AU':'AUD'}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value):
        raise ValueError('invalid identifier')
    return value


def amount(value):
    if type(value) is not int or not 0 <= value <= 10**12:
        raise ValueError('amount must be nonnegative integer minor units')
    return value


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(path):
    with closing(connect(path)) as db, db:
        db.executescript('''CREATE TABLE IF NOT EXISTS stores(id TEXT PRIMARY KEY, market TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(store TEXT NOT NULL REFERENCES stores(id), id TEXT NOT NULL,
        currency TEXT NOT NULL, gross INTEGER NOT NULL, refund INTEGER NOT NULL, fee INTEGER NOT NULL,
        PRIMARY KEY(store,id));''')


def register(path, store, market):
    identifier(store)
    if not isinstance(market, str) or market not in MARKETS:
        raise ValueError('unsupported market')
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT market FROM stores WHERE id=?',(store,)).fetchone()
        if old and old[0] != market:
            raise ValueError('store market conflict')
        if not old:
            db.execute('INSERT INTO stores VALUES (?,?)',(store,market))


def ingest(path, store, rows):
    identifier(store)
    if not isinstance(rows,list) or not 1 <= len(rows) <= 10000:
        raise ValueError('invalid batch size')
    inserted = repeated = 0
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        market = db.execute('SELECT market FROM stores WHERE id=?',(store,)).fetchone()
        if not market:
            raise ValueError('unknown store')
        for row in rows:
            if not isinstance(row,dict) or set(row) != {'store','id','currency','gross','refund','fee'} or row['store'] != store:
                raise ValueError('invalid or cross-store order')
            oid = identifier(row['id'])
            currency = row['currency']
            if currency != MARKETS[market[0]]:
                raise ValueError('currency mismatch')
            gross, refund, fee = (amount(row[k]) for k in ('gross','refund','fee'))
            if refund > gross:
                raise ValueError('refund exceeds gross')
            values = (currency,gross,refund,fee)
            previous = db.execute('SELECT currency,gross,refund,fee FROM orders WHERE store=? AND id=?',(store,oid)).fetchone()
            if previous is not None:
                if previous != values:
                    raise ValueError('conflicting duplicate order')
                repeated += 1
            else:
                db.execute('INSERT INTO orders VALUES (?,?,?,?,?,?)',(store,oid,*values))
                inserted += 1
    return {'inserted':inserted,'repeated':repeated}


def summary(path, store):
    identifier(store)
    with closing(connect(path)) as db:
        market = db.execute('SELECT market FROM stores WHERE id=?',(store,)).fetchone()
        if not market:
            raise ValueError('unknown store')
        # Python integer accumulation avoids SQLite SUM overflow.
        gross = refund = fee = count = 0
        currency = MARKETS[market[0]]
        for c,g,r,f in db.execute('SELECT currency,gross,refund,fee FROM orders WHERE store=?',(store,)):
            if c != currency:
                raise ValueError('stored currency mismatch')
            count += 1; gross += g; refund += r; fee += f
        return dict(store=store,currency=currency,minor_digits=CURRENCIES[currency],count=count,gross=gross,refund=refund,fee=fee,net=gross-refund-fee)


def snapshot(path, destination):
    path, destination = Path(path), Path(destination)
    if not path.is_file() or path.is_symlink() or destination.resolve() == path.resolve():
        raise ValueError('invalid snapshot path')
    with destination.open('xb'):
        pass
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(connect(destination)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)] or dst.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('invalid snapshot')
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path); p.add_argument('database',type=Path)
    args = p.parse_args()
    if args.input.stat().st_size > 10*1024*1024:
        raise ValueError('input too large')
    data = json.loads(args.input.read_text(encoding='utf-8'))
    if not isinstance(data,list) or not 1 <= len(data) <= 100:
        raise ValueError('invalid store batch')
    # CLI only creates a new ledger; never overwrites an existing database.
    with args.database.open('xb'): pass
    try:
        initialize(args.database)
        seen = set(); result = []
        for item in data:
            store = identifier(item['store'])
            if store in seen: raise ValueError('duplicate store batch')
            seen.add(store)
            register(args.database,store,item['market'])
            ingest(args.database,store,item['orders'])
            result.append(summary(args.database,store))
    except Exception:
        args.database.unlink(missing_ok=True)
        raise
    print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__': main()
