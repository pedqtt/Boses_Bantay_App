import { Ionicons } from "@/components/AppIcon";
import { Text } from "@/components/AppText";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Animated, Easing, Image, Pressable, StyleSheet, View, type ViewStyle } from "react-native";
import { StatusBar } from "expo-status-bar";
import Reanimated, { runOnJS, interpolate, makeMutable, useSharedValue, useAnimatedScrollHandler, useAnimatedStyle, Extrapolation, type SharedValue } from "react-native-reanimated";
import { useFocusEffect } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { colors } from "@/lib/theme";
import { setBarsTranslucent } from "@/lib/edge-to-edge";
import { useBootRevealed } from "@/lib/boot";
import { useAuthBackVisible } from "@/lib/auth-back";
import { router } from "expo-router";

// The intro animation plays once per app run. Later auth screens appear
// already settled (header in its final place), so moving between them is a
// plain quick crossfade instead of the header re-animating each time.
let introPlayed = false;
export const authIntroPlayed = () => introPlayed;

const LOGO_HOLDER = {
  width: 76,
  height: 76,
  borderRadius: 38,
  backgroundColor: "#AFC1EC",
  borderWidth: 2.5,
  borderColor: "#FFFFFF",
  alignItems: "center" as const,
  justifyContent: "center" as const,
};

/** The two logos with their divider, as shown in the auth header (reused on Home).
 *  `size` is the circle diameter; 76 is the full auth size. */
export function BrandLogoPair({ size = 76, stacked = false }: { size?: number; stacked?: boolean }) {
  const k = size / 76;
  const holder = { ...LOGO_HOLDER, width: size, height: size, borderRadius: size / 2, borderWidth: Math.max(1.5, 2.5 * k) };
  return (
    <View style={{ flexDirection: "row", alignItems: "center", columnGap: stacked ? 0 : 22 * k }}>
      <View style={holder}>
        <Image source={require("../../assets/images/boses-bantay-logo.png")} style={{ width: 52 * k, height: 52 * k }} resizeMode="contain" />
      </View>
      {stacked ? null : <View style={{ width: 1, height: 36 * k, backgroundColor: "rgba(255,255,255,0.35)" }} />}
      <View style={[holder, stacked && { marginLeft: -size * 0.28 }]}>
        <Image source={require("../../assets/images/barangay-milagrosa-logo.png")} style={{ width: 56 * k, height: 56 * k }} resizeMode="contain" />
      </View>
    </View>
  );
}

/** Soft light along a flat edge under the header (same glow as the auth sheet edge). */
export function EdgeGlow() {
  return (
    <View pointerEvents="none" style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 13 }}>
      {Array.from({ length: 12 }, (_, i) => {
        const x = (i + 1) / 12;
        return <View key={i} style={{ height: 1, backgroundColor: `rgba(150,178,255,${(0.3 * x * x).toFixed(3)})` }} />;
      })}
      <View style={{ height: 1, backgroundColor: "rgba(205,220,255,0.6)" }} />
    </View>
  );
}

// ---------------------------------------------------------------------------
// Collapsing header. Layout never changes while scrolling (so nothing can
// jitter): the dark-blue header sits behind a full-height scroll area whose
// content starts with a transparent spacer; the white sheet scrolls up over
// the header at finger speed while the logos shrink into a slim bar.
// ---------------------------------------------------------------------------
// One persistent header + sheet (AuthChrome, mounted once by the (auth)
// layout) serves every auth screen, so switching screens never redraws it.
// The scroll position lives on the UI thread (Reanimated), so the header
// tracks the finger every frame without crossing to JS.
export const authScrollY = makeMutable(0);

/** Call once in each auth screen; pass `onScroll` + `ref` to its scroll view.
 *  Only the focused screen drives the header, and leaving a screen resets it
 *  to the top, so every screen opens with the full-size header. */
export function useAuthScroll() {
  const offset = useSharedValue(0);
  const focused = useSharedValue(false);
  const ref = useRef<any>(null);
  // If a scroll comes to rest with the header half-collapsed, glide the last
  // stretch so it always ends either fully open or fully collapsed.
  const settle = useCallback((y: number) => {
    if (y <= 1 || y >= AUTH_SPACER - 1) return;
    const r = ref.current;
    const target = { y: y < AUTH_SPACER / 2 ? 0 : AUTH_SPACER, animated: true };
    (r?.scrollTo ?? r?.getScrollResponder?.()?.scrollTo)?.call(r?.scrollTo ? r : r?.getScrollResponder?.(), target);
  }, []);
  const onScroll = useAnimatedScrollHandler({
    onScroll: (e) => {
      offset.value = e.contentOffset.y;
      if (focused.value) authScrollY.value = e.contentOffset.y;
    },
    onEndDrag: (e) => {
      // No fling follows when released nearly still; otherwise wait for momentum end.
      if (Math.abs(e.velocity?.y ?? 0) < 0.15 && focused.value) runOnJS(settle)(e.contentOffset.y);
    },
    onMomentumEnd: (e) => {
      if (focused.value) runOnJS(settle)(e.contentOffset.y);
    },
  });
  useFocusEffect(
    useCallback(() => {
      focused.value = true;
      authScrollY.value = offset.value;
      return () => {
        focused.value = false;
        const r = ref.current;
        (r?.scrollTo ?? r?.getScrollResponder?.()?.scrollTo)?.call(r?.scrollTo ? r : r?.getScrollResponder?.(), { y: 0, animated: false });
        offset.value = 0;
      };
    }, [focused, offset])
  );
  return { scrollY: authScrollY, onScroll, ref };
}
/** Reanimated ScrollView for screens that don't use KeyboardAwareScrollView. */
export const AuthScrollView = Reanimated.ScrollView;

const HEADER_TOP = 32; // space above the logos (plus status-bar inset)
const HOLDER = 76;
const HEADER_FULL = 192; // expanded header height (plus inset)
const HEADER_SLIM = 96; // collapsed header height (plus inset)
const OVERLAP = 28; // how far the sheet overlaps the header
/** Height of the visible form area (below the pinned sheet top, above the gesture bar). */
export function authViewportHeight(windowHeight: number, insetTop: number, insetBottom: number) {
  return windowHeight - (insetTop + HEADER_SLIM - OVERLAP) - insetBottom;
}
/** Distance the sheet travels (= scroll distance) while the header collapses. */
export const AUTH_SPACER = HEADER_FULL - HEADER_SLIM; // 96

/** Style for a screen's ScrollView content: transparent spacer on top, then
 *  the white rounded sheet. Pass the screen's own padding as `base`. */
export function authContent(base: ViewStyle = {}, bottomExtra = 80): ViewStyle {
  return {
    ...base,
    marginTop: AUTH_SPACER,
    paddingTop: ((base.paddingTop as number) ?? 0) + 12,
    paddingBottom: ((base.paddingBottom as number) ?? 0) + bottomExtra,
  };
}

type HeaderAnim = { logoL: Animated.Value; logoR: Animated.Value; divider: Animated.Value; caption: Animated.Value };

function AuthHeader({ logoL, logoR, divider, caption, scrollY }: HeaderAnim & { scrollY: SharedValue<number> }) {
  const insets = useSafeAreaInsets();
  const collapse = useAnimatedStyle(() => ({
    transform: [
      { translateY: interpolate(scrollY.value, [0, AUTH_SPACER], [0, -39], Extrapolation.CLAMP) },
    ],
  }));
  const logosScale = useAnimatedStyle(() => ({
    transform: [{ scale: interpolate(scrollY.value, [0, AUTH_SPACER], [1, 0.5], Extrapolation.CLAMP) }],
  }));
  const captionFade = useAnimatedStyle(() => ({
    opacity: interpolate(scrollY.value, [0, 40], [1, 0], Extrapolation.CLAMP),
  }));
  const side = (v: Animated.Value, dx: number) => ({
    opacity: v,
    transform: [
      { translateX: v.interpolate({ inputRange: [0, 1], outputRange: [dx, 0] }) },
      { scale: v.interpolate({ inputRange: [0, 1], outputRange: [0.75, 1] }) },
    ],
  });
  return (
    <View style={{ position: "absolute", top: 0, left: 0, right: 0, height: insets.top + HEADER_FULL, backgroundColor: "#021C84" }}>
      {/* One row holds back arrow + logos: vertical alignment comes from the
          layout itself (alignItems: center), so they are always level. The
          whole row glides up on scroll; only the logo group shrinks. */}
      <Reanimated.View
        style={[{ position: "absolute", top: insets.top + HEADER_TOP, left: 0, right: 0, height: HOLDER, flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingHorizontal: 14 }, collapse]}
      >
        <View style={{ width: 44, height: 44 }} />
        <Reanimated.View
          accessible
          accessibilityRole="header"
          accessibilityLabel="Boses Bantay, Barangay Milagrosa"
          style={logosScale}
        >
          <View style={{ flexDirection: "row", alignItems: "center", columnGap: 22 }}>
            <Animated.View style={[LOGO_HOLDER, side(logoL, -44)]}>
              <Image source={require("../../assets/images/boses-bantay-logo.png")} style={{ width: 52, height: 52 }} resizeMode="contain" />
            </Animated.View>
            <Animated.View style={{ width: 1, height: 36, backgroundColor: "rgba(255,255,255,0.35)", transform: [{ scaleY: divider }] }} />
            <Animated.View style={[LOGO_HOLDER, side(logoR, 44)]}>
              <Image source={require("../../assets/images/barangay-milagrosa-logo.png")} style={{ width: 56, height: 56 }} resizeMode="contain" />
            </Animated.View>
          </View>
        </Reanimated.View>
        <View style={{ width: 44, height: 44 }} />
      </Reanimated.View>
      {/* Caption fades out early in the scroll */}
      <Animated.View style={{ position: "absolute", top: insets.top + HEADER_TOP + HOLDER + 18, left: 0, right: 0, alignItems: "center", opacity: caption }}>
        <Reanimated.Text style={[{ fontSize: 11, color: "#9FB1E3", letterSpacing: 1.6, textTransform: "uppercase" }, captionFade]}>
          Boses Bantay · Barangay Milagrosa
        </Reanimated.Text>
      </Animated.View>
    </View>
  );
}

/**
 * Shared frame for every authentication screen: the collapsing header with
 * both logos, and the screen's scroll area on top of it. Draws under the
 * Android bars so the status bar is blue and the gesture bar white.
 */
export function AuthChrome({ children }: { children: ReactNode }) {
  const scrollY = authScrollY;
  const insets = useSafeAreaInsets();
  const [backPressed, setBackPressed] = useState(false);
  const backMove = useAnimatedStyle(() => ({
    transform: [{ translateY: interpolate(scrollY.value, [0, AUTH_SPACER], [0, -39], Extrapolation.CLAMP) }],
  }));
  const start = useRef(introPlayed ? 1 : 0).current;
  // Logos are always in place: on first open the splash logos glide onto them.
  const logoL = useRef(new Animated.Value(1)).current;
  const logoR = useRef(new Animated.Value(1)).current;
  const divider = useRef(new Animated.Value(1)).current;
  const caption = useRef(new Animated.Value(start)).current;
  const sheet = useRef(new Animated.Value(start)).current;

  useEffect(() => {
    authScrollY.value = 0;
    setBarsTranslucent(true);
    return () => setBarsTranslucent(false);
  }, []);

  const backVisible = useAuthBackVisible();
  const backFade = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(backFade, { toValue: backVisible ? 1 : 0, duration: 180, useNativeDriver: true }).start();
  }, [backVisible, backFade]);

  const revealed = useBootRevealed();
  useEffect(() => {
    if (start === 1 || !revealed) return; // already played once, or still behind the splash
    introPlayed = true;
    const ease = Easing.bezier(0.22, 1, 0.36, 1);
    const t = (v: Animated.Value, duration: number, delay = 0) =>
      Animated.timing(v, { toValue: 1, duration, delay, easing: ease, useNativeDriver: true });
    Animated.parallel([t(caption, 420, 420), t(sheet, 520, 200)]).start();
  }, [start, revealed, caption, sheet]);

  // The white sheet rides up with the scroll until it reaches the slim
  // header, then stays pinned there while the content scrolls beneath its
  // (clipped) rounded top - so the curve is always real, never a mask.
  const sheetMove = useAnimatedStyle(() => ({
    transform: [{ translateY: -interpolate(scrollY.value, [0, AUTH_SPACER], [0, AUTH_SPACER], Extrapolation.CLAMP) }],
  }));
  const pinnedTop = insets.top + HEADER_SLIM - OVERLAP;
  // Rounded while the header is full; the top squares off as it collapses so the
  // pinned sheet meets the slim header with a flat edge.
  const radius = useAnimatedStyle(() => {
    // Eased (not linear): the curve holds for the first part of the scroll and
    // relaxes into the flat edge, so there is no visible "snap" at either end.
    const p = interpolate(scrollY.value, [0, AUTH_SPACER], [0, 1], Extrapolation.CLAMP);
    const r = 32 * (1 - p * p * (3 - 2 * p));
    return { borderTopLeftRadius: r, borderTopRightRadius: r };
  });
  // Soft glow + hairline that fades in along the flat edge once pinned.
  const edge = useAnimatedStyle(() => ({
    opacity: (() => {
      const p = interpolate(scrollY.value, [AUTH_SPACER * 0.8, AUTH_SPACER], [0, 1], Extrapolation.CLAMP);
      return p * p * (3 - 2 * p);
    })(),
  }));


  return (
    <View style={{ flex: 1, backgroundColor: "#021C84", overflow: "hidden" }}>
      <StatusBar style="light" />
      <AuthHeader logoL={logoL} logoR={logoR} divider={divider} caption={caption} scrollY={scrollY} />
      <Animated.View
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          bottom: 0,
          opacity: sheet,
          transform: [{ translateY: sheet.interpolate({ inputRange: [0, 1], outputRange: [60, 0] }) }],
        }}
      >
        <Reanimated.View
          style={[
            { position: "absolute", top: pinnedTop + AUTH_SPACER, left: 0, right: 0, height: 4000, backgroundColor: "#FFFFFF" },
            radius,
            sheetMove,
          ]}
        />
        <Reanimated.View
          // bottom inset: the scroll area ends above the gesture bar, so the last button is never hidden under it (the white sheet shows beneath)
          style={[{ position: "absolute", top: pinnedTop, left: 0, right: 0, bottom: insets.bottom, overflow: "hidden" }, radius]}
        >
          {children}
        </Reanimated.View>
        {/* Premium edge: faint light glow fading up into the header, plus a hairline */}
        <Reanimated.View pointerEvents="none" style={[{ position: "absolute", top: pinnedTop + AUTH_SPACER - 12, left: 0, right: 0, height: 13 }, sheetMove, edge]}>
          {/* Quadratic falloff = smooth, even light with no visible banding; hairline stays thin */}
          {Array.from({ length: 12 }, (_, i) => {
            const t = (i + 1) / 12;
            return <View key={i} style={{ height: 1, backgroundColor: `rgba(150,178,255,${(0.3 * t * t).toFixed(3)})` }} />;
          })}
          <View style={{ height: 1, backgroundColor: "rgba(205,220,255,0.6)" }} />
        </Reanimated.View>
      </Animated.View>
      {/* Back arrow: last child so it sits above the sheet and always receives taps.
          Glides up with the header on scroll (same translate as the logo row). */}
      <Reanimated.View pointerEvents="box-none" style={[StyleSheet.absoluteFill, backMove]}>
        <Animated.View pointerEvents={backVisible ? "box-none" : "none"} style={{ position: "absolute", top: insets.top + HEADER_TOP + (HOLDER - 44) / 2, left: 14, width: 44, height: 44, opacity: backFade }}>
          {/* Plain View inside the Pressable: NativeWind's Pressable wrapper drops
              function-style props (that is what pushed the arrow to the top of its
              slot), so the sizing and centring live on a concrete View. */}
          <Pressable
            onPress={() => router.back()}
            onPressIn={() => setBackPressed(true)}
            onPressOut={() => setBackPressed(false)}
            hitSlop={8}
            accessibilityRole="button"
            accessibilityLabel="Bumalik"
            style={{ width: 44, height: 44 }}
          >
          <View
            style={{
              width: 44,
              height: 44,
              alignItems: "center",
              justifyContent: "center",
              opacity: backPressed ? 0.55 : 1,
            }}
          >
            {/* Plain chevron, no circle: drawn from a rotated corner so it is optically centred */}
            <View style={{ width: 13, height: 13, marginLeft: 4, borderLeftWidth: 2.5, borderBottomWidth: 2.5, borderColor: "#FFFFFF", borderRadius: 1, transform: [{ rotate: "45deg" }] }} />
          </View>
          </Pressable>
        </Animated.View>
      </Reanimated.View>
    </View>
  );
}
/** Screens keep wrapping their content in this; the chrome (header + sheet)
 *  lives in the (auth) layout, so this is just a pass-through container. */
export function AuthScreenFrame({ children }: { children: ReactNode; scrollY?: unknown }) {
  return <View style={{ flex: 1 }}>{children}</View>;
}
/** Hairline separator (title block / fields / agreement). */
export function AuthDivider() {
  return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: "#DCE3EF", marginTop: 16, marginBottom: 20 }} />;
}
export function AuthFormCard({ children, style }: { children: ReactNode; style?: ViewStyle }) { return <View style={[authStyles.formCard, style]}>{children}</View>; }
/** Back is now drawn by the shared header (see useShowAuthBack); kept so
 *  existing imports still compile. */
export function AuthBackButton(_: { onPress: () => void }) {
  return null;
}
export const authStyles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.residentBackground },
  logoHeader: { backgroundColor: "#021C84", paddingBottom: 56, paddingHorizontal: 24, alignItems: "center" },
  logoRow: { flexDirection: "row", alignItems: "center", gap: 22 },
  logoDivider: { width: 1, height: 36, backgroundColor: "rgba(255,255,255,0.35)" },
  sheet: { flex: 1, marginTop: -28, backgroundColor: "#FFFFFF", borderTopLeftRadius: 32, borderTopRightRadius: 32, overflow: "hidden" },
  formCard: { width: "100%", maxWidth: 520, alignSelf: "center", backgroundColor: "#FFFFFF", padding: 12 }, inputBox: { borderWidth: 1, borderRadius: 14, paddingHorizontal: 12, backgroundColor: "#FAFBFD" }, passwordEye: { width: 40, minHeight: 48, alignItems: "center", justifyContent: "center" }, pendingCard: { padding: 24, alignItems: "center", backgroundColor: "#FFFFFF", borderWidth: 1, borderColor: "#DFE5EF", borderRadius: 22 }, pendingIcon: { width: 64, height: 64, borderRadius: 21, backgroundColor: "#FFF4DF", alignItems: "center", justifyContent: "center", marginBottom: 20 },
});
