import { useEffect, useRef } from "react";
import { Animated, Easing, Image, StyleSheet, useWindowDimensions, View } from "react-native";
import { StatusBar } from "expo-status-bar";
import * as SystemUI from "expo-system-ui";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { setBarsTranslucent } from "@/lib/edge-to-edge";
import { setBootRevealed } from "@/lib/boot";

// Same size and spacing as the logo pair in the auth header, so the splash
// logos can glide straight onto it and the hand-off is invisible.
const HOLDER = 76;
const holder = {
  width: HOLDER,
  height: HOLDER,
  borderRadius: HOLDER / 2,
  backgroundColor: "#AFC1EC",
  borderWidth: 2.5,
  borderColor: "#FFFFFF",
  alignItems: "center" as const,
  justifyContent: "center" as const,
};
const HEADER_LOGO_TOP = 32; // matches HEADER_TOP in AuthScreenFrame (plus the status-bar inset)

/** Minimal splash: both logos centred on the brand blue with one quiet
 *  caption. When `ready`, the logos glide up to where the header logos sit,
 *  the caption fades, and the blue backdrop dissolves into the app. */
export function BrandSplash({ ready = false, destination = "auth", onGone }: { ready?: boolean; destination?: "auth" | "home"; onGone?: () => void }) {
  const insets = useSafeAreaInsets();
  const { height, width } = useWindowDimensions();
  const logos = useRef(new Animated.Value(0)).current; // entrance
  const divider = useRef(new Animated.Value(0)).current;
  const caption = useRef(new Animated.Value(0)).current;
  const glide = useRef(new Animated.Value(0)).current; // 0 centre -> 1 header
  const captionOut = useRef(new Animated.Value(1)).current;
  const backdrop = useRef(new Animated.Value(1)).current;

  // Draw under the status/navigation bars so the whole screen is one blue.
  // (The boot request is already counted in lib/edge-to-edge; release it on
  // unmount. The window colour is also blue so neither bar can flash white.)
  useEffect(() => {
    SystemUI.setBackgroundColorAsync("#021C84").catch(() => {});
    return () => {
      setBarsTranslucent(false);
      SystemUI.setBackgroundColorAsync("#FFFFFF").catch(() => {});
    };
  }, []);

  useEffect(() => {
    const ease = Easing.bezier(0.22, 1, 0.36, 1);
    Animated.sequence([
      Animated.parallel([
        Animated.timing(logos, { toValue: 1, duration: 600, easing: ease, useNativeDriver: true }),
        Animated.timing(divider, { toValue: 1, duration: 700, delay: 150, easing: ease, useNativeDriver: true }),
      ]),
      Animated.timing(caption, { toValue: 1, duration: 500, easing: ease, useNativeDriver: true }),
    ]).start();
  }, [logos, divider, caption]);

  const rowTop = height / 2 - HOLDER / 2 - 20; // centre of the screen, nudged up for the caption
  const travel = insets.top + HEADER_LOGO_TOP - rowTop;
  // Already signed in: instead of the centred auth-header spot, settle onto the
  // smaller logo pair at the top-left of the Home header (46px circles, 20px in
  // from the left, 10px below the status-bar inset - see app/(resident)/home.tsx).
  const HOME_SIZE = 46;
  const homeScale = HOME_SIZE / HOLDER;
  const homePairWidth = (HOLDER * 2 + 22 * 2 + 1) * homeScale; // the splash pair, scaled down
  const homeTx = 20 + homePairWidth / 2 - width / 2;
  const homeTy = insets.top + 10 + HOME_SIZE / 2 - (rowTop + HOLDER / 2);
  const toHome = destination === "home";

  useEffect(() => {
    if (!ready) return;
    setBootRevealed(true);
    const ease = Easing.bezier(0.22, 1, 0.36, 1);
    Animated.parallel([
      Animated.timing(glide, { toValue: 1, duration: 520, easing: ease, useNativeDriver: true }),
      Animated.timing(captionOut, { toValue: 0, duration: 180, useNativeDriver: true }),
      Animated.timing(backdrop, { toValue: 0, duration: 380, delay: 220, easing: Easing.inOut(Easing.sin), useNativeDriver: true }),
    ]).start(({ finished }) => {
      if (finished) onGone?.();
    });
  }, [ready, glide, captionOut, backdrop, onGone]);

  return (
    <View pointerEvents={ready ? "none" : "auto"} style={StyleSheet.absoluteFill as object}>
      <StatusBar style="light" />
      {/* Blue backdrop dissolves; the logos sit above it and keep going */}
      <Animated.View style={{ ...(StyleSheet.absoluteFill as object), backgroundColor: "#021C84", opacity: backdrop }} />
      <Animated.View
        accessible
        accessibilityLabel="Boses Bantay, Barangay Milagrosa"
        style={{
          position: "absolute",
          top: rowTop,
          left: 0,
          right: 0,
          alignItems: "center",
          transform: toHome
            ? [
                { translateX: glide.interpolate({ inputRange: [0, 1], outputRange: [0, homeTx] }) },
                { translateY: glide.interpolate({ inputRange: [0, 1], outputRange: [0, homeTy] }) },
                { scale: glide.interpolate({ inputRange: [0, 1], outputRange: [1, homeScale] }) },
              ]
            : [{ translateY: glide.interpolate({ inputRange: [0, 1], outputRange: [0, travel] }) }],
        }}
      >
        <Animated.View
          style={{
            flexDirection: "row",
            alignItems: "center",
            columnGap: 22,
            opacity: logos,
            transform: [{ scale: logos.interpolate({ inputRange: [0, 1], outputRange: [0.9, 1] }) }],
          }}
        >
          <View style={holder}>
            <Image source={require("../assets/images/boses-bantay-logo.png")} style={{ width: 52, height: 52 }} resizeMode="contain" />
          </View>
          <Animated.View style={{ width: 1, height: 36, backgroundColor: "rgba(255,255,255,0.35)", transform: [{ scaleY: divider }] }} />
          <View style={holder}>
            <Image source={require("../assets/images/barangay-milagrosa-logo.png")} style={{ width: 56, height: 56 }} resizeMode="contain" />
          </View>
        </Animated.View>
      </Animated.View>
      <Animated.Text
        style={{
          position: "absolute",
          top: rowTop + HOLDER + 24,
          left: 0,
          right: 0,
          textAlign: "center",
          opacity: Animated.multiply(caption, captionOut),
          fontSize: 11,
          color: "#9FB1E3",
          letterSpacing: 1.8,
          textTransform: "uppercase",
        }}
      >
        Boses Bantay · Barangay Milagrosa
      </Animated.Text>
    </View>
  );
}
