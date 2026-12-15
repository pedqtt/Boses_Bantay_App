import { useCallback } from "react";
import { useFocusEffect } from "expo-router";
import { useSyncExternalStore } from "react";

// Lets an auth screen ask the shared header to show a back arrow.
let visible = false;
const listeners = new Set<() => void>();
function set(v: boolean) {
  if (visible === v) return;
  visible = v;
  listeners.forEach((l) => l());
}

/** Call in an auth screen that should show the header's back arrow. */
export function useShowAuthBack() {
  useFocusEffect(
    useCallback(() => {
      set(true);
      return () => set(false);
    }, [])
  );
}

export function useAuthBackVisible() {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => visible,
    () => false
  );
}
