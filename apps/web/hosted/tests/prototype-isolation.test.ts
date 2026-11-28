import assert from "node:assert/strict";
import test from "node:test";

import { citizenConfig } from "../lib/citizen-config.ts";

const hostedCitizenEnv = {
  HOSTED_CITIZEN_ENABLED: "true",
  HOSTED_NONCE_BUILD: "true",
  HOSTED_SYNTHETIC_ORIGIN: "https://citizen.example",
  HOSTED_WEB_ORIGIN: "https://citizen.example",
  HOSTED_READ_ONLY_ORIGIN: "https://reader.example",
  HOSTED_PRIVATE_API_ORIGIN: "https://api.citizen.example",
  HOSTED_WORKLOAD_AUDIENCE: "https://api.citizen.example",
  HOSTED_FIREBASE_WEB_API_KEY: "test-api-key",
  HOSTED_FIREBASE_AUTH_DOMAIN: "citizen.firebaseapp.com",
  HOSTED_FIREBASE_PROJECT_ID: "civiscope-citizen-test",
  HOSTED_SYNTHETIC_AUTH_ORIGINS: JSON.stringify({
    frame: "https://citizen.firebaseapp.com",
    script: ["https://apis.google.com"],
    connect: ["https://identitytoolkit.googleapis.com", "https://securetoken.googleapis.com"],
  }),
};

test("citizen platform is disabled by default", () => {
  assert.equal(citizenConfig({}), null);
  assert.equal(citizenConfig({ HOSTED_CITIZEN_PROTOTYPE_ENABLED: "true" }), null);
});

test("citizen platform refuses to activate alongside invited rehearsal", () => {
  assert.equal(
    citizenConfig({
      ...hostedCitizenEnv,
      HOSTED_WORKSPACE_ENABLED: "true",
    }),
    null,
  );
});

test("hosted citizen mode requires complete HTTPS config and refuses emulator or dev API overrides", () => {
  const valid = citizenConfig(hostedCitizenEnv);
  assert(valid);
  assert.equal(valid.mode, "hosted");
  assert.equal(valid.emulatorUrl, null);
  assert.equal(valid.writes, false);

  assert.equal(
    citizenConfig({ ...hostedCitizenEnv, HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099" }),
    null,
  );
  assert.equal(
    citizenConfig({ ...hostedCitizenEnv, HOSTED_CITIZEN_DEV_API_ORIGIN: "http://127.0.0.1:8000" }),
    null,
  );
  assert.equal(
    citizenConfig({ ...hostedCitizenEnv, HOSTED_PRIVATE_API_ORIGIN: undefined }),
    null,
  );
  // Hosted citizen mode must refuse to run without nonce CSP / synthetic policy
  assert.equal(
    citizenConfig({ ...hostedCitizenEnv, HOSTED_NONCE_BUILD: "false" }),
    null,
  );
  assert.equal(
    citizenConfig({
      ...hostedCitizenEnv,
      HOSTED_SYNTHETIC_ORIGIN: undefined,
      HOSTED_READ_ONLY_ORIGIN: undefined,
      HOSTED_SYNTHETIC_AUTH_ORIGINS: undefined,
    }),
    null,
  );
});

test("emulator development mode requires loopback URLs and forbids HTTPS hosted origins", () => {
  const emu = citizenConfig({
    HOSTED_CITIZEN_ENABLED: "true",
    HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099",
    HOSTED_CITIZEN_DEV_API_ORIGIN: "http://127.0.0.1:8787",
  });
  assert(emu);
  assert.equal(emu.mode, "emulator");
  assert.equal(emu.emulatorUrl, "http://127.0.0.1:9099");
  assert.equal(emu.api, "http://127.0.0.1:8787");

  // Reject non-loopback emulator URL
  assert.equal(
    citizenConfig({
      HOSTED_CITIZEN_ENABLED: "true",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://192.168.1.50:9099",
    }),
    null,
  );
  // Reject HTTPS origin paired with emulator
  assert.equal(
    citizenConfig({
      HOSTED_CITIZEN_ENABLED: "true",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099",
      HOSTED_WEB_ORIGIN: "https://citizen.example",
    }),
    null,
  );
});
