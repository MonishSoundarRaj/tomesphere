"""Parse Postgres text-format values left as strings by dump_to_parquet.py."""


def pg_array(s: str | None) -> list[str | None] | None:
    """One-dimensional array literal, e.g. {"a b",c,NULL} -> ["a b", "c", None]."""
    if s is None:
        return None
    assert s[0] == "{" and s[-1] == "}", s[:80]
    out, i, body = [], 0, s[1:-1]
    while i < len(body):
        if body[i] == '"':
            i += 1
            buf = []
            while body[i] != '"':
                if body[i] == "\\":
                    i += 1
                buf.append(body[i])
                i += 1
            out.append("".join(buf))
            i += 1
        else:
            j = body.find(",", i)
            j = len(body) if j < 0 else j
            v = body[i:j]
            out.append(None if v == "NULL" else v)
            i = j
        if i < len(body):
            assert body[i] == ",", body[i:i + 40]
            i += 1
    return out
