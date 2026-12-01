import assert from "node:assert/strict";
import test from "node:test";

import { citizenConfig, toCitizenClientConfig } from "../lib/citizen-config.ts";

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

test("password sign-in is off unless HOSTED_PASSWORD_AUTH_ENABLED is exactly true", () => {
  const hosted = citizenConfig(hostedCitizenEnv);
  assert(hosted);
  assert.equal(hosted.passwordAuth, false);
  assert.equal(toCitizenClientConfig(hosted).passwordAuthEnabled, false);

  for (const value of ["false", "TRUE", "1", "yes", ""]) {
    assert.equal(citizenConfig({ ...hostedCitizenEnv, HOSTED_PASSWORD_AUTH_ENABLED: value })?.passwordAuth, false, value);
  }
  const full = citizenConfig({ ...hostedCitizenEnv, HOSTED_PASSWORD_AUTH_ENABLED: "true" });
  assert(full);
  assert.equal(toCitizenClientConfig(full).passwordAuthEnabled, true);

  // Same rule in emulator mode, where writes default to on.
  const emulatorEnv = { HOSTED_CITIZEN_ENABLED: "true", HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099" };
  assert.equal(citizenConfig(emulatorEnv)?.passwordAuth, false);
  assert.equal(citizenConfig({ ...emulatorEnv, HOSTED_PASSWORD_AUTH_ENABLED: "true" })?.passwordAuth, true);
});

test("registration is offered only with both the web write switch and the registration mirror on", () => {
  const cases: [Record<string, string>, boolean][] = [
    [{}, false],
    [{ HOSTED_REGISTRATION_ENABLED: "true" }, false],
    [{ HOSTED_WORKSPACE_WRITES_ENABLED: "true" }, false],
    [{ HOSTED_WORKSPACE_WRITES_ENABLED: "true", HOSTED_REGISTRATION_ENABLED: "false" }, false],
    [{ HOSTED_WORKSPACE_WRITES_ENABLED: "false", HOSTED_REGISTRATION_ENABLED: "true" }, false],
    [{ HOSTED_WORKSPACE_WRITES_ENABLED: "true", HOSTED_REGISTRATION_ENABLED: "true" }, true],
  ];
  for (const [flags, expected] of cases) {
    const config = citizenConfig({ ...hostedCitizenEnv, ...flags });
    assert(config, JSON.stringify(flags));
    assert.equal(toCitizenClientConfig(config).registrationOpen, expected, JSON.stringify(flags));
  }

  const emulatorEnv = { HOSTED_CITIZEN_ENABLED: "true", HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099" };
  assert.equal(citizenConfig(emulatorEnv)?.registration, false);
  assert.equal(citizenConfig({ ...emulatorEnv, HOSTED_REGISTRATION_ENABLED: "true" })?.registration, true);
  assert.equal(
    citizenConfig({ ...emulatorEnv, HOSTED_REGISTRATION_ENABLED: "true", HOSTED_WORKSPACE_WRITES_ENABLED: "false" })
      ?.registration,
    false,
  );
});
