import { useEffect, useRef, useState, type ReactNode } from "react";
import { Animated, Easing, RefreshControl, StyleSheet, Text as PlainText, View, type FlatListProps, type NativeScrollEvent, type NativeSyntheticEvent } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { Text } from "@/components/AppText";
import { BrandLogoPair } from "@/components/auth/AuthScreenFrame";
import { WORDMARK, wordmarkStyle } from "@/components/BrandWordmark";
import { colors } from "@/lib/theme";

// Depth of the header's rounded bottom edge while it is open.
const CURVE = 14;
const BLUE = "#021C84";
// Slim lighter-blue rim along the header's lower edge, as a quiet separation from the page.
const BAND = "#2F55C9";
const BAND_WIDTH = 3;

type Props = {
  /** Small line above the title. */
  eyebrow?: string;
  title: string;
  /** Home keeps its logos once folded; other screens swap them for the title. */
  keepLogos?: boolean;
  /** Shown to the right of the title while the header is open. */
  aside?: ReactNode;
  bell: ReactNode;
  /** Home keeps the logos hidden until the splash has landed on them. */
  brandVisible?: boolean;
  /** Leave out onRefresh on screens with nothing to reload. */
  refreshing?: boolean;
  onRefresh?: () => void;
  onScroll?: (event: NativeSyntheticEvent<NativeScrollEvent>) => void;
  onScrollBeginDrag?: (event: NativeSyntheticEvent<NativeScrollEvent>) => void;
  bottomPadding: number;
  children?: ReactNode;
  /** For long lists: rows are drawn as they scroll in, instead of `children`. */
  list?: Pick<FlatListProps<any>, "data" | "renderItem" | "keyExtractor" | "ListHeaderComponent" | "ListEmptyComponent">;
};

/** The resident screens' shared header: logos and bell over one blue surface
 *  whose title folds into the top bar as the page is swiped up. */
export function BlueHeaderScreen({ eyebrow, title, keepLogos = false, aside, bell, brandVisible = true, refreshing = false, onRefresh, onScroll, onScrollBeginDrag, bottomPadding, children, list }: Props) {
  // Heights are measured so larger text sizes still collapse exactly.
  const [barHeight, setBarHeight] = useState(66);
  const [heroHeight, setHeroHeight] = useState(90);
  const [viewHeight, setViewHeight] = useState(0);
  const scrollY = useRef(new Animated.Value(0)).current;
  // Once the name line is on show, its two hairlines slide out from the words.
  const draw = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (!brandVisible) return;
    const slide = Animated.timing(draw, { toValue: 1, delay: 180, duration: 800, easing: Easing.bezier(0.22, 1, 0.36, 1), useNativeDriver: true });
    slide.start();
    return () => slide.stop();
  }, [brandVisible, draw]);
  const lineStyle = (side: 1 | -1) => ({ opacity: draw, transform: [{ translateX: draw.interpolate({ inputRange: [0, 1], outputRange: [side * 18, 0] }) }, { scaleX: draw }] });
  const scrolled = Animated.event([{ nativeEvent: { contentOffset: { y: scrollY } } }], { useNativeDriver: true, listener: onScroll as any });
  const collapse = Math.max(1, heroHeight);
  const headerHeight = barHeight + heroHeight;
  const fold = (from: number, to: number, output: number[]) => scrollY.interpolate({ inputRange: [from * collapse, to * collapse], outputRange: output, extrapolate: "clamp" });
  const rise = { transform: [{ translateY: fold(0, 1, [0, -collapse]) }] };
  const heroStyle = { opacity: fold(0, 0.6, [1, 0]), transform: [{ translateY: fold(0, 1, [0, -collapse * 0.55]) }, { scale: fold(0, 1, [1, 0.94]) }] };
  const insets = useSafeAreaInsets();
  const logoStyle = { opacity: fold(0.2, 0.55, [1, 0]), transform: [{ translateY: fold(0.2, 0.55, [0, -8]) }] };
  // Home keeps its logos, and they grow a little as the header folds.
  const keptLogoStyle = { transform: [{ scale: fold(0, 1, [1, 1.35]) }] };
  const compactStyle = { opacity: fold(0.6, 0.95, [0, 1]), transform: [{ translateY: fold(0.6, 0.95, [10, 0]) }] };
  // Squashing the rounded cap flattens the corners smoothly, on the native driver.
  const curveStyle = { transform: [{ scaleY: fold(0.3, 1, [1, 0]) }] };

  const scrollProps = {
    onScroll: scrolled, onScrollBeginDrag, scrollEventThrottle: 16, showsVerticalScrollIndicator: false, keyboardShouldPersistTaps: "handled" as const,
    // A half-finished swipe settles either fully open or fully folded.
    snapToOffsets: [0, collapse], snapToEnd: false,
    contentContainerStyle: { paddingHorizontal: 20, paddingTop: headerHeight + CURVE + 12, paddingBottom: bottomPadding, minHeight: viewHeight + collapse },
    refreshControl: onRefresh ? <RefreshControl refreshing={refreshing} onRefresh={onRefresh} progressViewOffset={headerHeight + CURVE} tintColor={colors.primary} colors={[colors.primary]} /> : undefined,
  };

  return <View style={s.screen}>
    {/* Room for the status bar, on the same blue */}
    <View style={{ height: insets.top }} />
    <View style={s.stage} onLayout={event => setViewHeight(event.nativeEvent.layout.height)}>
      {list
        ? <Animated.FlatList {...scrollProps} {...list} data={list.data ?? []} />
        : <Animated.ScrollView {...scrollProps}>{children}</Animated.ScrollView>}
      {/* One blue sheet behind the logos and the title */}
      <Animated.View pointerEvents="none" style={[s.sheet, { height: headerHeight }, rise]}>
        <Animated.View style={[s.curve, curveStyle]}><View style={s.curveCore} /></Animated.View>
      </Animated.View>
      <Animated.View pointerEvents="none" style={[s.hero, { top: barHeight }, heroStyle]} onLayout={event => setHeroHeight(Math.round(event.nativeEvent.layout.height))}>
        {/* Quiet name line under the logos, framed by two hairlines; it folds away with the title */}
        <View style={[s.nameLine, { opacity: brandVisible ? 1 : 0 }]}>
          <Animated.View style={[s.hairline, s.fromRight, lineStyle(1)]} />
          <PlainText allowFontScaling={false} numberOfLines={1} style={wordmarkStyle()}>{WORDMARK}</PlainText>
          <Animated.View style={[s.hairline, s.fromLeft, lineStyle(-1)]} />
        </View>
        <View style={[s.heroRow, aside ? s.heroRowTall : null]}>
          <View style={s.heroCopy}>
            {eyebrow ? <Text numberOfLines={2} style={s.eyebrow}>{eyebrow}</Text> : null}
            <Text variant="heading" accessibilityRole="header" numberOfLines={2} style={s.title}>{title}</Text>
          </View>
          {aside}
        </View>
      </Animated.View>
      <View pointerEvents="box-none" style={s.bar} onLayout={event => setBarHeight(Math.round(event.nativeEvent.layout.height))}>
        <View style={s.barRow}>
          <View style={s.brand}>
            {/* Both hidden until the splash has landed on Home's logos */}
            <View style={{ opacity: brandVisible ? 1 : 0 }}><Animated.View style={keepLogos ? keptLogoStyle : logoStyle}><BrandLogoPair size={40} /></Animated.View></View>
            {/* Takes the logos' place once the header has folded away */}
            {keepLogos ? null : <Animated.View pointerEvents="none" style={[s.compact, compactStyle]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
              <Text numberOfLines={1} style={s.compactTitle}>{title}</Text>
            </Animated.View>}
          </View>
          <View style={s.bell}><View style={s.bellRing}>{bell}</View></View>
        </View>
      </View>
    </View>
  </View>;
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: BLUE },
  stage: { flex: 1, overflow: "hidden", backgroundColor: colors.residentBackground },
  sheet: { backgroundColor: BLUE, position: "absolute", top: 0, left: 0, right: 0 },
  // Hangs just below the sheet; the 1px overlap hides any seam between the two.
  curve: { backgroundColor: BAND, position: "absolute", left: 0, right: 0, top: "100%", marginTop: -1, height: CURVE + 1, borderBottomLeftRadius: CURVE, borderBottomRightRadius: CURVE, transformOrigin: "top" },
  curveCore: { position: "absolute", left: 0, right: 0, top: 0, height: CURVE + 1 - BAND_WIDTH, backgroundColor: BLUE, borderBottomLeftRadius: CURVE, borderBottomRightRadius: CURVE },
  bar: { position: "absolute", top: 0, left: 0, right: 0, paddingHorizontal: 20, paddingTop: 10, paddingBottom: 12 },
  barRow: { minHeight: 44, justifyContent: "center" },
  // Logos sit dead centre; the bell floats at the right edge without pushing them.
  brand: { alignItems: "center", justifyContent: "center" },
  bell: { position: "absolute", right: 0, top: 0, bottom: 0, justifyContent: "center" },
  bellRing: { width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center" },
  compact: { position: "absolute", left: 48, right: 48, alignItems: "center" },
  compactTitle: { fontSize: 20, lineHeight: 28, fontWeight: "700", color: "#FFFFFF", letterSpacing: -0.4 },
  hero: { position: "absolute", left: 0, right: 0, paddingHorizontal: 20 },
  hairline: { flex: 1, height: StyleSheet.hairlineWidth, backgroundColor: "rgba(255,255,255,0.28)" },
  fromRight: { transformOrigin: "right" },
  fromLeft: { transformOrigin: "left" },
  nameLine: { flexDirection: "row", alignItems: "center", gap: 10, marginTop: -4, marginBottom: 14 },
  heroRow: { flexDirection: "row", alignItems: "center", gap: 16 },
  heroRowTall: { minHeight: 56 },
  heroCopy: { flex: 1, minWidth: 0, gap: 4 },
  eyebrow: { fontSize: 14, lineHeight: 20, fontWeight: "500", color: "#B8C6EE" },
  title: { fontWeight: "700", color: "#FFFFFF", letterSpacing: -0.5 },
});
