"""ir_datasets loader for the Tomesphere snapshot.

    import tomesphere_ir, ir_datasets
    ds = ir_datasets.load("tomesphere/v2026.08")          # all 8.59M papers
    ds = ir_datasets.load("tomesphere/v2026.08/arxiv")    # 3.05M arXiv papers
    ds = ir_datasets.load("tomesphere/v2026.08/bio")      # 5.54M biomedical papers
    for doc in ds.docs_iter(): ...
    ds.docs_store().get("PMC4366811")

Docs are read from the release's papers and summaries tables, local or on the Hugging Face Hub
(TOMESPHERE_DATA, default hf://datasets/MonishSoundarRaj1/tomesphere-v2026.08). `text` is the title and the
abstract where the paper's license allows it (all arXiv abstracts are CC0), else the title and our summary.
"""
import os
from typing import NamedTuple

import duckdb
import ir_datasets
from ir_datasets.formats import BaseDocs

DATA = os.environ.get("TOMESPHERE_DATA", "hf://datasets/MonishSoundarRaj1/tomesphere-v2026.08")
NAME = "tomesphere/v2026.08"


class TomesphereDoc(NamedTuple):
    doc_id: str
    source: str
    title: str
    abstract: str | None
    tldr: str | None
    date: str | None
    doi: str | None
    license: str | None
    text: str

    def default_text(self):
        return self.text


class TomesphereDocs(BaseDocs):
    def __init__(self, where: str = "true"):
        self._where = where
        self._count = None

    def _sql(self, extra: str = "") -> str:
        return f"""
          select p.id, p.source, p.title, p.abstract, s.tldr, p.date, p.doi, p.license
          from '{DATA}/papers/*.parquet' p left join '{DATA}/summaries/*.parquet' s using (id)
          where {self._where} {extra}"""

    def _doc(self, r) -> TomesphereDoc:
        body = r[3] or r[4] or ""
        return TomesphereDoc(*r, text=f"{r[2] or ''}\n\n{body}".strip())

    def docs_iter(self):
        res = duckdb.connect().execute(self._sql())
        while batch := res.fetchmany(10_000):
            yield from map(self._doc, batch)

    def docs_count(self):
        if self._count is None:
            self._count = duckdb.sql(f"select count(*) from '{DATA}/papers/*.parquet' p where {self._where}").fetchall()[0][0]
        return self._count

    def docs_cls(self):
        return TomesphereDoc

    def docs_lang(self):
        return "en"

    def docs_namespace(self):
        return NAME

    def docs_store(self):
        return _Store(self)


class _Store:
    def __init__(self, docs: TomesphereDocs):
        self._docs = docs

    def get(self, doc_id: str) -> TomesphereDoc | None:
        rows = duckdb.connect().execute(self._docs._sql("and p.id = ?"), [doc_id]).fetchall()
        return self._docs._doc(rows[0]) if rows else None

    def get_many(self, doc_ids):
        con = duckdb.connect()
        rows = con.execute(self._docs._sql("and list_contains(?, p.id)"), [list(doc_ids)]).fetchall()
        return {r[0]: self._docs._doc(r) for r in rows}


for suffix, where in (("", "true"), ("/arxiv", "p.source = 'arxiv'"), ("/bio", "p.source <> 'arxiv'")):
    if NAME + suffix not in ir_datasets.registry:
        ir_datasets.registry.register(NAME + suffix, ir_datasets.Dataset(TomesphereDocs(where)))
