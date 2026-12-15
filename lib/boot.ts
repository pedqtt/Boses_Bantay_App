import { useSyncExternalStore } from "react";

// True once the boot splash starts handing over to the app. The first screens
// are mounted behind the splash early (so the heavy rendering happens while
// nothing is moving) and wait for this before playing their intro motion.
let revealed = false;
const listeners = new Set<() => void>();

export function setBootRevealed(value: boolean) {
  if (revealed === value) return;
  revealed = value;
  listeners.forEach((l) => l());
}

export function useBootRevealed() {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => revealed,
    () => false
  );
}
