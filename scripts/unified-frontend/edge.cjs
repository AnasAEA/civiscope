const { readFileSync } = require("node:fs");
const { request } = require("node:http");
const { createServer } = require("node:https");

const scratch = process.env.REHEARSAL_SCRATCH;
createServer({
  key: readFileSync(scratch + "/key.pem"),
  cert: readFileSync(scratch + "/cert.pem"),
}, (incoming, outgoing) => {
  const identity = incoming.headers["x-rehearsal-identity"];
  if (incoming.url === "/_rehearsal/identity") {
    const tokens = JSON.parse(readFileSync(scratch + "/tokens.json", "utf8"));
    if (!["alice", "bob", "manager", "reviewer", "unenrolled"].includes(identity)) {
      outgoing.writeHead(404, { "Cache-Control": "no-store" }).end();
      return;
    }
    outgoing.writeHead(200, { "Cache-Control": "no-store", "Content-Type": "application/json" });
    outgoing.end(JSON.stringify({ token: tokens[identity] }));
    return;
  }
  const headers = { ...incoming.headers };
  delete headers["x-rehearsal-identity"];
  const proxy = request({
    hostname: "127.0.0.1", port: process.env.PORT, path: incoming.url,
    method: incoming.method, headers,
  }, (response) => {
    outgoing.writeHead(response.statusCode, response.headers);
    response.pipe(outgoing);
  });
  proxy.on("error", () => outgoing.writeHead(503).end());
  incoming.pipe(proxy);
}).listen(Number(process.env.REHEARSAL_EDGE_PORT), "127.0.0.1");
