const { readFileSync } = require("node:fs");
const networkFetch = global.fetch;

global.fetch = (input, init) => {
  const url = new URL(String(input));
  if (url.hostname !== "metadata.google.internal") return networkFetch(input, init);
  if (url.searchParams.get("audience") !== process.env.HOSTED_WORKLOAD_AUDIENCE ||
      init.headers["Metadata-Flavor"] !== "Google") {
    throw new Error("Unexpected workload token request");
  }
  const { workload } = JSON.parse(readFileSync(process.env.REHEARSAL_SCRATCH + "/tokens.json", "utf8"));
  return Promise.resolve(new Response(workload, { headers: { "Metadata-Flavor": "Google" } }));
};
