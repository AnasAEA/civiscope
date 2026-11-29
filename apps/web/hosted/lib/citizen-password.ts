import type { PasswordPolicy, PasswordValidationStatus } from "firebase/auth";

// Shown until the policy loads, and kept if Firebase can't be reached. Firebase still checks on submit.
export const PASSWORD_HINT_FALLBACK = "Your password is checked against the platform's rules when you submit.";

function listWithAnd(items: string[]): string {
  if (items.length < 2) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

// Firebase sends the allowed symbols as one string. Spaced out, each one can be read. No final
// period after the list, since "." is itself one of the symbols.
function allowedSymbols(policy: PasswordPolicy): string {
  return `Allowed symbols: ${[...policy.allowedNonAlphanumericCharacters].join(" ")}`;
}

/** What the enforced Firebase policy asks for, shown under the password field before submitting. */
export function passwordPolicyHint(policy: PasswordPolicy): string | null {
  if (policy.enforcementState !== "ENFORCE") return null;
  const options = policy.customStrengthOptions;
  const classes: string[] = [];
  if (options.containsLowercaseLetter) classes.push("a lowercase letter");
  if (options.containsUppercaseLetter) classes.push("an uppercase letter");
  if (options.containsNumericCharacter) classes.push("a number");
  if (options.containsNonAlphanumericCharacter) classes.push("a symbol");

  let hint: string;
  if (options.minPasswordLength && classes.length) {
    hint = `Use at least ${options.minPasswordLength} characters, including ${listWithAnd(classes)}.`;
  } else if (options.minPasswordLength) {
    hint = `Use at least ${options.minPasswordLength} characters.`;
  } else if (classes.length) {
    hint = `Include ${listWithAnd(classes)}.`;
  } else {
    return null;
  }
  return options.containsNonAlphanumericCharacter ? `${hint} ${allowedSymbols(policy)}` : hint;
}

/** The requirements a candidate misses under the enforced policy, or null when Firebase would accept it. */
export function passwordPolicyError(status: PasswordValidationStatus): string | null {
  if (status.isValid || status.passwordPolicy.enforcementState !== "ENFORCE") return null;

  const { customStrengthOptions } = status.passwordPolicy;
  const requirements: string[] = [];
  if (status.meetsMinPasswordLength === false) {
    requirements.push(`be at least ${customStrengthOptions.minPasswordLength} characters long`);
  }
  if (status.meetsMaxPasswordLength === false) {
    requirements.push(`be at most ${customStrengthOptions.maxPasswordLength} characters long`);
  }
  if (status.containsLowercaseLetter === false) requirements.push("include a lowercase letter");
  if (status.containsUppercaseLetter === false) requirements.push("include an uppercase letter");
  if (status.containsNumericCharacter === false) requirements.push("include a number");
  if (status.containsNonAlphanumericCharacter === false) requirements.push("include an allowed symbol");
  if (!requirements.length) return null;

  const message = `Password must ${listWithAnd(requirements)}.`;
  return status.containsNonAlphanumericCharacter === false
    ? `${message} ${allowedSymbols(status.passwordPolicy)}`
    : message;
}
