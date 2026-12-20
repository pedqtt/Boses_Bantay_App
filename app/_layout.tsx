import { TypographyProvider } from "@/lib/typography-context";
import { useEffect, useState } from "react";
import { View, ActivityIndicator } from "react-native";
import { Stack, useRouter, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { KeyboardProvider } from "react-native-keyboard-controller";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import { Session } from "@supabase/supabase-js";
import { AuthProvider, useAuth } from "@/lib/auth-context";
import { colors } from "@/lib/theme";
import { useBarsTranslucent } from "@/lib/edge-to-edge";
import { BrandSplash } from "@/components/BrandSplash";
import { useAppFonts } from "@/lib/fonts";
import { setSplashGone as setBootSplashGone } from "@/lib/boot";
// @ts-ignore
import "../global.css";

function InitialLayout() {
  const [session, setSession] = useState<Session | null>(null);
  const [authChecked, setInitialized] = useState(false);
  // Screens wait for the app font so text does not jump from the system font.
  const fontsReady = useAppFonts();
  const initialized = authChecked && fontsReady;
  // Keep the branded splash on screen long enough for its animation to play,
  // even when the saved-session check finishes almost instantly.
  const [splashDone, setSplashDone] = useState(false);
  const [splashGone, setSplashGone] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSplashDone(true), 1900);
    return () => clearTimeout(t);
  }, []);
  const segments = useSegments();
  const router = useRouter();
  const { profile } = useAuth();

  useEffect(() => {
    if (!isSupabaseConfigured) {
      // Local/mock mode has no Supabase client. Mark auth as initialized so
      // the existing offline login flow can continue without calling null.auth.
      setInitialized(true);
      return;
    }

    // Listen for real-time auth state changes from Supabase
    const { data: authListener } = supabase.auth.onAuthStateChange(
      (_event, currentSession) => {
        setSession(currentSession);
        setInitialized(true);
      }
    );

    return () => {
      authListener.subscription.unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!initialized) return;

    const inAuthGroup = segments[0] === "(auth)";
    // Login/register update AuthProvider immediately, while a real Supabase
    // session can arrive a moment later. Accept either source so a successful
    // login is not redirected back to the auth screen during that gap.
    const isAuthenticated = Boolean(session || profile);

    if (!isAuthenticated && !inAuthGroup) {
      // Redirect unauthenticated user to login
      router.replace("/(auth)/login");
    } else if (isAuthenticated && inAuthGroup) {
      // Redirect authenticated user directly to resident home
      router.replace("/(resident)/home");
    }
  }, [session, profile, initialized, segments]);

  // One tree for the whole boot: the app mounts underneath once ready, while
  // the splash (same instance, so its animation never restarts) fades out.
  return (
    <View style={{ flex: 1, backgroundColor: "#FFFFFF" }}>
      {initialized ? (
        <Stack screenOptions={{ headerShown: false }}>
          <Stack.Screen name="(auth)" />
          <Stack.Screen name="(resident)" />
        </Stack>
      ) : null}
      {!splashGone ? <BrandSplash ready={initialized && splashDone} destination={session || profile ? "home" : "auth"} onGone={() => { setSplashGone(true); setBootSplashGone(true); }} /> : null}
    </View>
  );
}

export default function RootLayout() {
  const barsTranslucent = useBarsTranslucent();
  return (
    // Wraps the whole app, not just bot.tsx - every screen with a keyboard
    // now goes through react-native-keyboard-controller (KeyboardAware
    // ScrollView, useKeyboardHandler/useKeyboardHeight), which requires
    // exactly one KeyboardProvider instance at the root.
    <KeyboardProvider statusBarTranslucent={barsTranslucent} navigationBarTranslucent={barsTranslucent}>
      <AuthProvider>
        <TypographyProvider>
        <StatusBar style="dark" />
        <InitialLayout />
        </TypographyProvider>
      </AuthProvider>
    </KeyboardProvider>
  );
}