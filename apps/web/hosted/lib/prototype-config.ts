import { citizenConfig } from "./citizen-config";

/**
 * Gate for citizen platform pages (`/register`, `/login`, `/recover`, `/account/action`,
 * `/dashboard`, `/admin`).
 *
 * Returns true only when `HOSTED_CITIZEN_ENABLED=true` with a valid hosted or loopback
 * emulator configuration, and always false when the invited rehearsal is active.
 */
export function citizenPlatformEnabled(env: NodeJS.ProcessEnv = process.env): boolean {
  return citizenConfig(env) !== null;
}

/**
 * Legacy alias kept so existing imports fail closed unless real citizen config is active.
 */
export function citizenPrototypeEnabled(env: NodeJS.ProcessEnv = process.env): boolean {
  return citizenPlatformEnabled(env);
}
