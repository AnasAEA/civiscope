import { en } from "./en";
import { createTranslator } from "./translator";

/**
 * The English translator, for shared components that can render on the server outside a provider (the local
 * demo app). They take an optional `tr` prop and fall back to this.
 */
export const english = createTranslator("en", en);
