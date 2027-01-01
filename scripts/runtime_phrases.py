"""Local phrase preferences only. Nothing here recognizes speech or dispatches commands."""
from contextlib import closing
import sqlite3
import unicodedata


def parse_phrases(text):
    if not text.strip():
        return []
    result = []
    seen = set()
    for part in text.split(","):
        if not part.isprintable():
            raise ValueError("Use printable phrases separated by commas.")
        phrase = " ".join(part.split())
        if not 1 <= len(phrase) <= 80 or not any(c.isalnum() for c in phrase):
            raise ValueError("Each phrase needs 1–80 characters and a letter or number.")
        key = normalized(phrase)
        if key in seen:
            raise ValueError("Each phrase must be unique.")
        seen.add(key)
        result.append(phrase)
    return result


def normalized(phrase):
    return unicodedata.normalize("NFKC", phrase).casefold()


def read_phrases(path):
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        groups = {}
        for feature, phrase in db.execute("SELECT feature, phrase FROM aliases ORDER BY rowid"):
            groups.setdefault(feature, []).append(phrase)
        return groups


def save_phrases(path, feature, original, text):
    phrases = parse_phrases(text)
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS aliases (feature TEXT NOT NULL, phrase TEXT NOT NULL, canonical TEXT NOT NULL UNIQUE)")
        old = [r[0] for r in db.execute("SELECT phrase FROM aliases WHERE feature=? ORDER BY rowid",(feature,))]
        if old != original:
            raise ValueError("These phrases changed. Reopen the editor before saving.")
        db.execute("DELETE FROM aliases WHERE feature=?", (feature,))
        try:
            db.executemany("INSERT INTO aliases VALUES (?,?,?)",
                           [(feature,p,normalized(p)) for p in phrases])
        except sqlite3.IntegrityError as exc:
            raise ValueError("A phrase already belongs to another feature.") from exc


def remove_phrase(path, feature, phrase):
    """Remove only this exact stored association; leave concurrent additions intact."""
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=rw",uri=True)) as db, db:
        db.execute("DELETE FROM aliases WHERE feature=? AND phrase=?", (feature,phrase))
