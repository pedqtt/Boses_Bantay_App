import type { ReactNode, Ref } from "react";
import { Pressable, ScrollView, StyleSheet, View, type ScrollViewInstance, type ScrollViewProps } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { Text } from "@/components/AppText";
import { Ionicons } from "@/components/AppIcon";
import { colors } from "@/lib/theme";

type Props = Pick<ScrollViewProps, "onScroll" | "onScrollBeginDrag"> & {
  title: string;
  onBack: () => void;
  bottomPadding: number;
  /** Forms: keeps the focused field above the keyboard. */
  keyboardAware?: boolean;
  scrollRef?: Ref<ScrollViewInstance>;
  children: ReactNode;
};

/** A page opened from a tab: a plain blue bar with just the back arrow and the title. */
export function SubScreen({ title, onBack, bottomPadding, keyboardAware = false, scrollRef, children, onScroll, onScrollBeginDrag }: Props) {
  const insets = useSafeAreaInsets();
  const scrollProps = {
    onScroll, onScrollBeginDrag, scrollEventThrottle: 16, showsVerticalScrollIndicator: false, keyboardShouldPersistTaps: "handled" as const,
    contentContainerStyle: { padding: 20, paddingBottom: bottomPadding },
  };
  return <View style={s.screen}>
    <View style={[s.header, { paddingTop: insets.top }]}>
      <View style={s.bar}>
        <Pressable accessibilityRole="button" accessibilityLabel="Bumalik" onPress={onBack} style={s.back}><Ionicons name="chevron-back" size={24} color="#FFFFFF" /></Pressable>
        <Text numberOfLines={1} accessibilityRole="header" style={s.title}>{title}</Text>
      </View>
    </View>
    {keyboardAware
      ? <KeyboardAwareScrollView bottomOffset={24} {...scrollProps}>{children}</KeyboardAwareScrollView>
      : <ScrollView ref={scrollRef} {...scrollProps}>{children}</ScrollView>}
  </View>;
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.residentBackground },
  header: { backgroundColor: "#021C84" },
  // Same height as the tab headers when they are folded.
  bar: { minHeight: 66, flexDirection: "row", alignItems: "center", paddingHorizontal: 56, paddingTop: 10, paddingBottom: 12 },
  back: { position: "absolute", left: 8, top: 10, width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  title: { flex: 1, textAlign: "center", fontSize: 20, fontWeight: "700", color: "#FFFFFF" },
});
