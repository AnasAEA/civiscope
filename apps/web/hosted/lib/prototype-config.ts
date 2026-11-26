/**
 * Explicit opt-in gate for the local citizen and admin frontend prototype.
 *
 * Defaults to false so live deployments and the restricted hosted rehearsal
 * never expose prototype routes, fixture state, or extra navigation links.
 * Refuses to activate whenever the live hosted workspace is enabled.
 */
export function citizenPrototypeEnabled(env: NodeJS.ProcessEnv = process.env): boolean {
  if (env.HOSTED_WORKSPACE_ENABLED === "true") return false;
  return env.HOSTED_CITIZEN_PROTOTYPE_ENABLED === "true";
}
