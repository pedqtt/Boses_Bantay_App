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

// True once the splash has fully left the screen. Home keeps its header logos
// hidden until then, because the splash logos glide onto that exact spot.
let splashGone = false;
const goneListeners = new Set<() => void>();
export function setSplashGone(value: boolean) {
  if (splashGone === value) return;
  splashGone = value;
  goneListeners.forEach((l) => l());
}
export function useSplashGone() {
  return useSyncExternalStore(
    (cb) => {
      goneListeners.add(cb);
      return () => goneListeners.delete(cb);
    },
    () => splashGone,
    () => true
  );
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
