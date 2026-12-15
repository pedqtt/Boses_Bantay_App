import { AuthLink } from "@/components/auth/AuthLink";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { Text, TextInput } from "@/components/AppText";
import { useCallback, useEffect, useRef, useState } from "react";
import { View, Pressable, ActivityIndicator, Alert, Image, Animated, Easing } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { router, useFocusEffect } from "expo-router";
import { setBarsTranslucent } from "@/lib/edge-to-edge";
import { StatusBar } from "expo-status-bar";

// ✅ Import our custom bypass function and Auth Context
import { logInUser } from "@/lib/api/auth";
import { useAuth } from "@/lib/auth-context";
import {
  getPhoneError,
  getLoginPasswordError,
} from "@/lib/validation";
import { PhoneInput } from "@/components/PhoneInput";
import { useBootRevealed } from "@/lib/boot";
import { authStyles, AuthScreenFrame, AuthDivider, useAuthScroll, authContent, authIntroPlayed, AUTH_SPACER } from "@/components/auth/AuthScreenFrame";
import { colors, fieldBorderColor } from "@/lib/theme";

export default function LoginScreen() {
  const authScroll = useAuthScroll();
  const insets = useSafeAreaInsets();
  // Real height of the visible form area, measured (not estimated from the window).
  const [viewportH, setViewportH] = useState(0);

  // Entrance choreography for the form (the header and sheet animate in the
  // shared frame). Each component has its own motion: heading rises, the
  // phone field slides from the left, password from the right, the button
  // pops in with a small spring, the link fades up last.
  const skipIntro = useRef(authIntroPlayed()).current; // read before the frame marks it played
  const revealed = useBootRevealed();
  const items = useRef([0, 1, 2, 3, 4].map(() => new Animated.Value(skipIntro ? 1 : 0))).current;
  useEffect(() => {
    if (skipIntro || !revealed) return;
    const ease = Easing.bezier(0.22, 1, 0.36, 1);
    const t = (v: Animated.Value, duration: number, delay = 0) =>
      Animated.timing(v, { toValue: 1, duration, delay, easing: ease, useNativeDriver: true });
    Animated.parallel([
      t(items[0], 420, 380),
      t(items[1], 450, 470),
      t(items[2], 450, 560),
      Animated.spring(items[3], { toValue: 1, delay: 660, damping: 13, stiffness: 140, mass: 0.9, useNativeDriver: true }),
      t(items[4], 420, 760),
    ]).start();
  }, [items, skipIntro, revealed]);
  const rise = (v: Animated.Value, from = 22) => ({
    opacity: v,
    transform: [{ translateY: v.interpolate({ inputRange: [0, 1], outputRange: [from, 0] }) }],
  });
  const reveal = (i: number) => {
    const v = items[i];
    if (i === 1) return { opacity: v, transform: [{ translateX: v.interpolate({ inputRange: [0, 1], outputRange: [-36, 0] }) }] }; // phone: from left
    if (i === 2) return { opacity: v, transform: [{ translateX: v.interpolate({ inputRange: [0, 1], outputRange: [36, 0] }) }] }; // password: from right
    if (i === 3) return { opacity: v, transform: [{ scale: v.interpolate({ inputRange: [0, 1], outputRange: [0.88, 1] }) }] }; // button: pops in
    return rise(v, 18);
  };

  // Draw under the status and navigation bars while this screen is focused:
  // blue header behind the status bar, white sheet behind the gesture bar.
  useFocusEffect(
    useCallback(() => {
      setBarsTranslucent(true);
      return () => setBarsTranslucent(false);
    }, [])
  );



  // 10 raw digits after +63, no leading 0 (e.g. "9171234567"). See components/PhoneInput.tsx.
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loginPressed, setLoginPressed] = useState(false);
  // null = no error to show. Same inline-under-the-field pattern as
  // register.tsx, instead of one generic "invalid phone number or
  // password" alert that doesn't say which one was wrong.
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  // Focus-highlight, same reasoning as PhoneInput/register.tsx's Field:
  // the password field here is a plain TextInput rather than a shared
  // component, so the highlight is tracked locally instead.
  const [passwordFocused, setPasswordFocused] = useState(false);
  // "Next" on the keyboard moves from phone straight to password; "Done"
  // on password submits, same as tapping Mag-login.
  const passwordRef = useRef<TextInput>(null);

  // ✅ Get signIn from our context so the app knows we are logged in
  const { signIn } = useAuth();

  // Scrollable form content keeps large accessibility text reachable.

  async function handleLogin() {
    const nextPhoneError = getPhoneError(phone);
    const nextPasswordError = getLoginPasswordError(password);
    setPhoneError(nextPhoneError);
    setPasswordError(nextPasswordError);
    if (nextPhoneError || nextPasswordError) {
      return;
    }

    setLoading(true);

    try {
      // ✅ Call OUR bypass wrapper instead of supabase directly!
      // phone is already the full local format ("09171234567")  -
      // logInUser's normalizePhone converts the leading 0 to +63 itself.
      const response = await logInUser(phone, password.trim());

      if (response.ok) {
        if (signIn) {
          await signIn(response.profile);
        }
        router.replace("/(resident)/home");
      }
    } catch (err: any) {
      Alert.alert("Hindi Nakapag-login", err.message ?? "Mali ang numero o password.");
    } finally {
      setLoading(false);
    }
  }

  const lineColor = fieldBorderColor({ error: !!passwordError, focused: passwordFocused });

  return (
    <View style={{ flex: 1 }}>
      <AuthScreenFrame scrollY={authScroll.scrollY}>
        <KeyboardAwareScrollView
          style={{ flex: 1 }}
          ref={authScroll.ref} onScroll={authScroll.onScroll}
          scrollEventThrottle={16}
          keyboardShouldPersistTaps="handled"
          bottomOffset={24}
          onLayout={(e) => setViewportH(Math.round(e.nativeEvent.layout.height))}
          contentContainerStyle={authContent({
            // Exactly fills the visible form area, so the button group sits at the
            // bottom of the screen without having to scroll to find it.
            minHeight: viewportH > 0 ? viewportH - AUTH_SPACER : undefined,
            flexGrow: viewportH > 0 ? 0 : 1,
            justifyContent: "space-between",
            paddingHorizontal: 32,
            paddingTop: 24,
            paddingBottom: 8,
          }, 24)}
        >
          <View style={{ width: "100%", maxWidth: 420, alignSelf: "center" }}>
            <Animated.View style={reveal(0)}>
            <Text variant="screenTitle" style={{ fontSize: 24, fontWeight: "700", color: "#0B1B4D", letterSpacing: -0.4 }}>
              Mag-login
            </Text>
            <Text style={{ fontSize: 14, color: "#6B7893", marginTop: 4, lineHeight: 20 }}>
              Ilagay ang inyong numero at password.
            </Text>
            <AuthDivider />
            </Animated.View>

          <Animated.View style={[{ marginBottom: 20 }, reveal(1)]}>
            <PhoneInput
              appearance="boxed"
              label="Numero ng Mobile"
              digits={phone}
              onChangeDigits={(d) => {
                setPhone(d);
                if (phoneError) setPhoneError(getPhoneError(d));
              }}
              onBlur={() => setPhoneError(getPhoneError(phone))}
              error={phoneError}
              returnKeyType="next"
              onSubmitEditing={() => passwordRef.current?.focus()}
            />
          </Animated.View>

          <Animated.View style={[{ marginBottom: 8 }, reveal(2)]}>
            <Text variant="label" className="font-medium text-ink-soft mb-2">Password</Text>
            <View className="flex-row items-center" style={{ ...authStyles.inputBox, borderColor: lineColor, backgroundColor: passwordFocused ? "#FFFFFF" : "#FAFBFD" }}>
              <View style={{ flex: 1 }}>
                <TextInput
                  ref={passwordRef}
                  value={password}
                  onChangeText={(t) => {
                    setPassword(t);
                    if (passwordError) setPasswordError(getLoginPasswordError(t));
                  }}
                  onFocus={() => setPasswordFocused(true)}
                  onBlur={() => {
                    setPasswordFocused(false);
                    setPasswordError(getLoginPasswordError(password));
                  }}
                  returnKeyType="done"
                  onSubmitEditing={handleLogin}
                  placeholder="Ilagay ang password"
                  placeholderTextColor={colors.outline}
                  secureTextEntry={!showPassword}
                  autoCapitalize="none"
                  autoCorrect={false}
                  spellCheck={false}
                  style={{ letterSpacing: 0, paddingVertical: 12 }}
                  className="text-[16px] text-ink"
                />
              </View>
              <Pressable
                // onPressIn (not onPress): fires the instant the finger lands, so a tiny
                // finger drift inside the scroll view can't cancel the tap.
                onPressIn={() => setShowPassword((v) => !v)}
                hitSlop={{ top: 12, bottom: 12, left: 12, right: 8 }}
                accessibilityRole="button"
                accessibilityLabel={showPassword ? "Itago ang password" : "Ipakita ang password"}
                style={{ minHeight: 48, minWidth: 64, paddingLeft: 12, alignItems: "flex-end", justifyContent: "center" }}
              >
                <Text style={{ fontSize: 13, fontWeight: "600", color: "#021C84" }}>{showPassword ? "Itago" : "Ipakita"}</Text>
              </Pressable>
            </View>
            {passwordError ? <Text className="text-[13px] text-alert mt-1.5">{passwordError}</Text> : null}
          </Animated.View>

          <Animated.View style={[{ alignSelf: "flex-end", marginTop: 6 }, reveal(2)]}>
            <AuthLink label="Nakalimutan ang password?" subtle onPress={() => router.push("/(auth)/forgot-password")} />
          </Animated.View>
                    </View>

          <View style={{ width: "100%", maxWidth: 420, alignSelf: "center", marginTop: 32 }}>
          <Animated.View style={reveal(3)}>

          <Pressable
            onPress={handleLogin}
            disabled={loading}
            accessibilityRole="button"
            accessibilityState={{ disabled: loading, busy: loading }}
            onPressIn={() => setLoginPressed(true)}
            onPressOut={() => setLoginPressed(false)}
            // Concrete style object: a function-style prop gets dropped by NativeWind's
            // Pressable wrapper, which left white text on no background (invisible button).
            style={{
              backgroundColor: loading ? "#4A5FA8" : "#021C84",
              opacity: loginPressed ? 0.92 : 1,
              borderRadius: 14,
              minHeight: 54,
              flexDirection: "row",
              alignItems: "center",
              justifyContent: "center",
              gap: 10,
            }}
          >
            {loading ? <ActivityIndicator color="white" /> : null}
            <Text variant="body" className="text-white font-semibold text-[17px]">{loading ? "Nagla-login..." : "Mag-login"}</Text>
          </Pressable>

          </Animated.View>
          <Animated.View style={[reveal(4), { flexDirection: "row", justifyContent: "center", alignItems: "center", columnGap: 8, marginTop: 20, minHeight: 44 }]}>
            <Text variant="secondary" style={{ color: "#6B7893" }}>Wala pang account?</Text>
            <AuthLink label="Magrehistro" onPress={() => router.push("/(auth)/register")} />
          </Animated.View>
                    </View>
        </KeyboardAwareScrollView>
      </AuthScreenFrame>
    </View>
  );
}
