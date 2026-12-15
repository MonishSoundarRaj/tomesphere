"""id -> title + abstract (first 1,500 characters) for every paper, in SQLite, so offline tests
can show a re-ranker what each candidate is about. Same two sources as build_bm25.py."""
import sqlite3
import sys

from build_bm25 import arxiv_rows, bio_rows

db = sqlite3.connect(sys.argv[3])
db.execute("create table if not exists papers (id text primary key, title text, abstract text)")
for rows in (bio_rows(sys.argv[1]), arxiv_rows(sys.argv[2])):
    db.executemany("insert or replace into papers values (?, ?, ?)",
                   ((r["id"], r["title"] or "", (r["abstract"] or "")[:1500]) for r in rows if r["id"]))
    db.commit()
print(db.execute("select count(*) from papers").fetchone()[0], "papers")
