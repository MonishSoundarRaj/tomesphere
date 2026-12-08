"""Query the BM25 index built by build_bm25.py: agent queries are turned into OR queries over
title (boosted), abstract and summary, with an optional date cutoff on the live search's dates."""
import re

import tantivy

STOP = {"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into", "is", "it", "its", "of", "on",
        "or", "that", "the", "their", "this", "to", "was", "were", "which", "with", "what", "how", "does", "do",
        "not", "no", "than", "then", "there", "these", "those", "via", "using", "based"}


def to_query(text: str) -> str:
    """Quoted phrases stay phrases; other words are OR-ed. Drops query syntax and stop words."""
    phrases = re.findall(r'"([^"]+)"', text)
    rest = re.sub(r'"[^"]*"', " ", text)
    words = [w for w in re.findall(r"[A-Za-z0-9]+", rest) if w.lower() not in STOP]
    parts = ['"' + " ".join(re.findall(r"[A-Za-z0-9]+", p)) + '"' for p in phrases if re.search(r"[A-Za-z0-9]", p)]
    return " ".join(parts + words)


class BM25:
    def __init__(self, path: str):
        self.index = tantivy.Index.open(path)
        self.index.reload()
        self.schema = self.index.schema

    def search(self, text: str, k: int = 100, date_max: str | None = None) -> list[tuple[str, str]]:
        """[(id, published date)], best first."""
        qs = to_query(text)
        if not qs:
            return []
        q, _errors = self.index.parse_query_lenient(qs, ["title", "abstract", "tldr"], field_boosts={"title": 2.0})
        if date_max:
            day = int(date_max.replace("-", ""))
            rq = tantivy.Query.range_query(self.schema, "day", tantivy.FieldType.Unsigned, 0, day)
            q = tantivy.Query.boolean_query([(tantivy.Occur.Must, q), (tantivy.Occur.Must, rq)])
        searcher = self.index.searcher()
        out = []
        for _score, addr in searcher.search(q, k).hits:
            doc = searcher.doc(addr)
            out.append((doc["id"][0], doc["date"][0] if doc["date"] else ""))
        return out
