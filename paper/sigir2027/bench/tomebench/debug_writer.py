"""Print GLM-5.3's raw reply (content, reasoning, usage) for one reading-question draft."""
import json

import httpx

import gen_read
from common import RELAY

gen_read.POOL = {"bio": 1, "arxiv": 0}
c = gen_read.candidates(gen_read.connect())[0]
body = {"model": gen_read.WRITER, "max_tokens": 2500, "temperature": 0.3,
        "messages": [{"role": "user", "content": gen_read.WRITE_PROMPT.format(title=c["title"], abstract=c["abstract"], chunk=c["chunk"])}]}
r = httpx.post(RELAY, json=body, timeout=300).json()
ch = r["choices"][0]
print("finish:", ch.get("finish_reason"), "usage:", r.get("usage"))
print("message keys:", list(ch["message"].keys()))
print("content:", repr((ch["message"].get("content") or "")[:1500]))
print("reasoning:", repr((ch["message"].get("reasoning_content") or ch["message"].get("reasoning") or "")[:600]))
