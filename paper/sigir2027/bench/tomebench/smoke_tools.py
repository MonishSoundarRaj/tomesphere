"""Does a Workers AI model make a proper tool call? One request with one tool; prints the tool call or the text."""
import sys

import httpx

from common import RELAY

tool = {"type": "function", "function": {"name": "search_papers", "description": "Search papers.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}
for model in sys.argv[1:]:
    body = {"model": model, "max_tokens": 1500, "tools": [tool],
            "messages": [{"role": "user", "content": "Find papers about CRISPR base editing in sickle cell disease. Use the tool."}]}
    r = httpx.post(RELAY, json=body, timeout=300)
    m = r.json()["choices"][0]["message"] if r.status_code == 200 else {}
    print(model, r.status_code, "tool_calls:", m.get("tool_calls"), "| content:", repr((m.get("content") or "")[:120]))
