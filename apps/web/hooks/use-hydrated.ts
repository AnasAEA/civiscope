import { useSyncExternalStore } from "react";

const subscribe = () => () => {};

/**
 * False during server rendering and the hydration pass, true afterwards. Client-only widgets (charts that
 * write inline styles) render a same-size placeholder until then, so the server HTML carries no style attribute.
 */
export function useHydrated() {
  return useSyncExternalStore(subscribe, () => true, () => false);
}
