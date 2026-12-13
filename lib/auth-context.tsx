import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getResidentProfileById, type ResidentProfile } from "@/lib/api/auth";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";

type AuthContextValue = {
  profile: ResidentProfile | null;
  pendingPhone: string | null;
  setPendingPhone: (phone: string | null) => void;
  signIn: (profile: ResidentProfile) => void;
  signOut: () => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [profile, setProfile] = useState<ResidentProfile | null>(null);
  const [pendingPhone, setPendingPhone] = useState<string | null>(null);
  const restoringUserId = useRef<string | null>(null);
  const profileRef = useRef(profile);
  profileRef.current = profile;

  useEffect(() => {
    if (!isSupabaseConfigured) return;
    let restoreTimer: ReturnType<typeof setTimeout> | null = null;
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      if (!session) {
        if (restoreTimer) clearTimeout(restoreTimer);
        restoringUserId.current = null;
        setProfile(null);
        return;
      }

      const userId = session.user.id;
      if (profileRef.current?.id === userId || restoringUserId.current === userId) return;
      restoringUserId.current = userId;
      if (profileRef.current && profileRef.current.id !== userId) setProfile(null);

      // Defer the profile query until after Supabase finishes its auth event
      // callback; querying Supabase inside that callback can deadlock auth.
      restoreTimer = setTimeout(() => {
        void getResidentProfileById(userId)
          .then((resident) => {
            if (restoringUserId.current === userId) {
              profileRef.current = resident;
              setProfile(resident);
            }
          })
          .catch((error) => {
            console.warn("[auth] could not restore resident profile", error);
            if (restoringUserId.current === userId) {
              restoringUserId.current = null;
              profileRef.current = null;
              setProfile(null);
            }
          });
      }, 0);
    });
    return () => { if (restoreTimer) clearTimeout(restoreTimer); subscription.unsubscribe(); };
  }, []);

  const value: AuthContextValue = {
    profile,
    pendingPhone,
    setPendingPhone,
    signIn: (p) => { restoringUserId.current = p.id; profileRef.current = p; setProfile(p); },
    signOut: () => { restoringUserId.current = null; profileRef.current = null; setProfile(null); },
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
