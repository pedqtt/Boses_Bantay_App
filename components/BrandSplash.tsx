import { useEffect, useRef } from "react";
import { Animated, Easing, Image, StyleSheet, useWindowDimensions, View } from "react-native";
import { StatusBar } from "expo-status-bar";
import * as SystemUI from "expo-system-ui";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { setBarsTranslucent } from "@/lib/edge-to-edge";
import { setBootRevealed } from "@/lib/boot";
import { WORDMARK, wordmarkStyle } from "@/components/BrandWordmark";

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
// The splash shows the pair this much larger, then shrinks it onto the header size.
const SPLASH_SCALE = 1.3;
const HEADER_LOGO_TOP = 32; // matches HEADER_TOP in AuthScreenFrame (plus the status-bar inset)

/** Minimal splash: both logos centred on the brand blue with one quiet
 *  caption. When `ready`, the logos glide up to where the header logos sit,
 *  the caption fades, and the blue backdrop dissolves into the app. */
export function BrandSplash({ ready = false, destination = "auth", onGone }: { ready?: boolean; destination?: "auth" | "home"; onGone?: () => void }) {
  const insets = useSafeAreaInsets();
  const { height } = useWindowDimensions();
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
  // Already signed in: instead of the auth-header spot, settle onto the small
  // centred logo pair of the Home header (40px circles in a 44px row, 10px
  // below the status-bar inset - see components/BlueHeaderScreen.tsx).
  const HOME_SIZE = 40;
  const homeScale = HOME_SIZE / HOLDER;
  const homeTy = insets.top + 10 + 22 - (rowTop + HOLDER / 2);
  const toHome = destination === "home";
  // The caption starts under the splash logos and, on the way Home, shrinks up
  // into the header's name line (66px bar, pulled up 4px).
  const captionTop = rowTop + HOLDER + 24 + ((SPLASH_SCALE - 1) * HOLDER) / 2;
  const captionTravel = insets.top + 62 - captionTop;
  const captionGlide = [
    { translateY: Animated.add(
      caption.interpolate({ inputRange: [0, 1], outputRange: [8, 0] }),
      glide.interpolate({ inputRange: [0, 1], outputRange: [0, toHome ? captionTravel : 0] }),
    ) },
    { scale: glide.interpolate({ inputRange: [0, 1], outputRange: [1.2, toHome ? 1 : 1.2] }) },
  ];

  useEffect(() => {
    if (!ready) return;
    setBootRevealed(true);
    const ease = Easing.bezier(0.4, 0, 0.2, 1);
    Animated.parallel([
      Animated.timing(glide, { toValue: 1, duration: 820, easing: ease, useNativeDriver: true }),
      Animated.timing(captionOut, { toValue: 0, duration: 260, useNativeDriver: true }),
      Animated.timing(backdrop, { toValue: 0, duration: 520, delay: 300, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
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
                { translateY: glide.interpolate({ inputRange: [0, 1], outputRange: [0, homeTy] }) },
                { scale: glide.interpolate({ inputRange: [0, 1], outputRange: [SPLASH_SCALE, homeScale] }) },
              ]
            : [
                { translateY: glide.interpolate({ inputRange: [0, 1], outputRange: [0, travel] }) },
                { scale: glide.interpolate({ inputRange: [0, 1], outputRange: [SPLASH_SCALE, 1] }) },
              ],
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
        allowFontScaling={false}
        numberOfLines={1}
        style={[wordmarkStyle(), {
          position: "absolute",
          top: captionTop,
          left: 0,
          right: 0,
          // Home keeps the line, so it stays lit; elsewhere it fades away.
          opacity: toHome ? caption : Animated.multiply(caption, captionOut),
          transform: captionGlide,
        }]}
      >
        {WORDMARK}
      </Animated.Text>
    </View>
  );
}
