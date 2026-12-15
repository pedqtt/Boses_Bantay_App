import { useSyncExternalStore } from "react";

// Lets a screen (the login screen) ask the root KeyboardProvider to draw
// under the Android status and navigation bars, so each bar shows the
// screen's own colour instead of the plain window background.
// Reference-counted: each screen that wants the bars translucent asks with
// true and releases with false, so two overlapping requests (splash fading
// out over the login screen) don't cancel each other.
// Starts at 1 on purpose: the boot splash draws under the bars from the very
// first frame, and releases that request (BrandSplash unmount) when it is gone.
let count = 1;
let translucent = true;
const listeners = new Set<() => void>();

export function setBarsTranslucent(value: boolean) {
  count = Math.max(0, count + (value ? 1 : -1));
  const next = count > 0;
  if (translucent === next) return;
  translucent = next;
  listeners.forEach((l) => l());
}

export function useBarsTranslucent() {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => translucent,
    () => false
  );
}
