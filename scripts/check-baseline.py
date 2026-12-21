import csv, pathlib, sqlite3
r=pathlib.Path(__file__).resolve().parents[1]
def rows(p):
    with (r/p).open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
a=rows('requirements/requirements.csv'); b=rows('requirements/traceability.csv'); c=rows('tests/acceptance-cases.csv')
assert len({x['id'] for x in a})==len(a)
assert {x['id'] for x in a}=={x['requirement_id'] for x in b}=={x['requirement_id'] for x in c}
assert {x['test_id'] for x in b}=={x['test_id'] for x in c}
assert len(rows('tests/results/environment.csv'))==13
sqlite3.connect(':memory:').executescript((r/'game-data/schema.sql').read_text())
for p in r.rglob('*'):
    if p.is_file() and not any(x in p.parts for x in ('.git','.venv')): assert p.stat().st_size<10*1024*1024, p
print('Baseline metadata checks passed')
