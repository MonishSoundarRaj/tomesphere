// Local HTTP wrapper around the MCP server's own tool code, for benchmark runs.
//   GET  /tools                       -> the TOOLS list the MCP server advertises
//   POST /call {name, arguments}      -> dispatchTool(name, arguments)
// Copy into a checkout of origin/main as .bench-toolserver.ts and run with
//   npx tsx --env-file=<env> .bench-toolserver.ts
import http from "node:http";
import { TOOLS, dispatchTool } from "./src/lib/mcp/tools";

const PORT = Number(process.env.TOOLSERVER_PORT || 7900);

// A network drop resets the idle Neon pool connections, and pg emits that as an unhandled 'error', which killed the
// server mid-run (2026-11-28 02:23). Log it and keep serving: the pool drops the dead client and opens a new one.
process.on("uncaughtException", (e) => console.error(`${new Date().toISOString()} uncaught: ${e?.message || e}`));

function send(res: http.ServerResponse, code: number, body: unknown) {
  const data = JSON.stringify(body);
  res.writeHead(code, { "content-type": "application/json", "content-length": Buffer.byteLength(data) });
  res.end(data);
}

http
  .createServer((req, res) => {
    if (req.method === "GET" && req.url === "/tools") return send(res, 200, TOOLS);
    if (req.method !== "POST" || req.url !== "/call") return send(res, 404, { error: "not found" });
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      let body: { name?: string; arguments?: Record<string, unknown> };
      try {
        body = JSON.parse(raw || "{}");
      } catch {
        return send(res, 400, { error: "bad json" });
      }
      dispatchTool(String(body.name), body.arguments || {})
        .then((r) => send(res, 200, r))
        .catch((e) => send(res, 200, { content: [{ type: "text", text: `Error: ${e?.message || e}` }], isError: true }));
    });
  })
  .listen(PORT, "127.0.0.1", () => console.log(`toolserver on :${PORT}`));
