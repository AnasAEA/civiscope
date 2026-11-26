import assert from "node:assert/strict";
import test from "node:test";

import { citizenPrototypeEnabled } from "../lib/prototype-config.ts";

test("citizen prototype is disabled by default", () => {
  assert.equal(citizenPrototypeEnabled({}), false);
  assert.equal(citizenPrototypeEnabled({ HOSTED_CITIZEN_PROTOTYPE_ENABLED: "false" }), false);
});

test("citizen prototype activates only with explicit opt-in outside hosted workspace", () => {
  assert.equal(citizenPrototypeEnabled({ HOSTED_CITIZEN_PROTOTYPE_ENABLED: "true" }), true);
  assert.equal(
    citizenPrototypeEnabled({
      HOSTED_CITIZEN_PROTOTYPE_ENABLED: "true",
      HOSTED_WORKSPACE_ENABLED: "true",
    }),
    false,
  );
});
