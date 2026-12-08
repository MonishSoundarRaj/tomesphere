"""Which request options shorten GLM-5.3's reasoning on Workers AI: compare completion tokens per variant."""
import httpx

from common import RELAY

q = "Return only JSON {\"answer\": \"<letter>\"}. Question: Which is a prime number? A. 21 B. 23 C. 25 D. 27"
for extra in ({}, {"reasoning_effort": "low"}, {"chat_template_kwargs": {"enable_thinking": False}},
              {"thinking": {"type": "disabled"}}):
    body = {"model": "@cf/zai-org/glm-5.3", "max_tokens": 3000, "temperature": 0, "messages": [{"role": "user", "content": q}]} | extra
    r = httpx.post(RELAY, json=body, timeout=300)
    d = r.json()
    if r.status_code != 200:
        print(extra, r.status_code, str(d)[:200])
        continue
    m = d["choices"][0]["message"]
    print(extra, "completion tokens:", d["usage"]["completion_tokens"], "content:", repr((m.get("content") or "")[:80]),
          "reasoning chars:", len(m.get("reasoning_content") or ""))
