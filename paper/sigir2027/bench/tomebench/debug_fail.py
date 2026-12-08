"""Raw writer reply for one paper that failed with 'bad writer output' (finish reason, token use, content head/tail)."""
import sys

import httpx

import gen_read
from common import RELAY, connect

con = connect()
pid = sys.argv[1]
title, abstract, body = con.sql("select p.title, coalesce(f.abstract, p.abstract), f.body_md from fulltext f join papers p using (id) where f.id = ?",
                                params=[pid]).fetchall()[0]
chunk = gen_read.results_chunk(body)
r = httpx.post(RELAY, timeout=300, json={"model": gen_read.WRITER, "max_tokens": 8000, "temperature": 0.3, "reasoning_effort": "medium",
               "messages": [{"role": "user", "content": gen_read.WRITE_PROMPT.format(title=title, abstract=abstract, chunk=chunk)}]}).json()
ch = r["choices"][0]
c = ch["message"].get("content") or ""
print("finish:", ch.get("finish_reason"), r.get("usage", {}).get("completion_tokens"), "chunk chars:", len(chunk))
print("content head:", repr(c[:700]))
print("content tail:", repr(c[-300:]))
