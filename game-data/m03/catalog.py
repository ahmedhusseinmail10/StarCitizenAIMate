"""Offline catalog CLI. Import creates a new database; never overwrites one."""
import argparse, json, sqlite3
from pathlib import Path
TABLES = ('builds','ships','stations','weapons','mounts','compatibility','loadouts','equipped','firing_groups','group_members')
SCHEMA = Path(__file__).with_name('schema.sql')
def connect(path):
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys=ON')
    return db

def create(path, data):
    path = Path(path)
    if set(data) != set(TABLES): raise ValueError('Unexpected or missing tables')
    with path.open('xb'): pass
    try:
        db = connect(path)
        try:
            db.executescript(SCHEMA.read_text(encoding='utf-8'))
            with db:
                for table in TABLES:
                    cols = [r[1] for r in db.execute(f'PRAGMA table_info({table})')]
                    for row in data[table]:
                        if set(row) != set(cols): raise ValueError(f'Invalid columns: {table}')
                        db.execute(f'INSERT INTO {table} VALUES ({",".join("?" for _ in cols)})', [row[c] for c in cols])
        finally: db.close()
    except BaseException:
        path.unlink(missing_ok=True)
        raise

def export(path):
    db = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)
    try:
        db.row_factory = sqlite3.Row
        if db.execute('PRAGMA user_version').fetchone()[0] != 1: raise ValueError('Unsupported schema')
        if db.execute('PRAGMA foreign_key_check').fetchone(): raise ValueError('Invalid foreign keys')
        return {t:[dict(r) for r in db.execute(f'SELECT * FROM {t}')] for t in TABLES}
    finally: db.close()

def main():
    p=argparse.ArgumentParser(); p.add_argument('action',choices=['init','import','export']); p.add_argument('database',type=Path); p.add_argument('json_file',type=Path,nargs='?'); a=p.parse_args()
    if a.action=='init': create(a.database,{t:[] for t in TABLES})
    elif a.action=='import': create(a.database,json.loads(a.json_file.read_text(encoding='utf-8-sig')))
    else:
        with a.json_file.open('x',encoding='utf-8') as f: json.dump(export(a.database),f,indent=2)
if __name__=='__main__': main()
