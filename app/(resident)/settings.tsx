import { SubScreen } from "@/components/SubScreen";
import { useNavbarScroll } from "@/lib/navbar-scroll";
import { useCallback, useRef, useState } from "react";
import { FONT_SIZE_OPTIONS, type FontSizePreference } from "@/lib/typography";
import { TypographyPreview, useTypography } from "@/lib/typography-context";
import { Text } from "@/components/AppText";
import { View, Pressable, Switch, StyleSheet, ActivityIndicator, Alert, type ScrollViewInstance } from "react-native";
import { router, useFocusEffect } from "expo-router";
import { Ionicons } from "@/components/AppIcon";
import { colors } from "@/lib/theme";
import { homeStyles } from "@/components/home/homeStyles";
import { BOT_BUTTON_SIZES, type BotButtonSize, DEFAULT_PREFERENCES, getBotButtonSize, updateAppPreferences, useAppPreferences } from "@/lib/app-preferences";

export default function SettingsScreen() {
  const navbarScroll = useNavbarScroll();
  const { preferences, loaded, error } = useAppPreferences();
  const text = useTypography();
  const scrollRef = useRef<ScrollViewInstance>(null);
  const [resetDone, setResetDone] = useState(false);
  const [draftSize, setDraftSize] = useState<FontSizePreference>(text.size);
  const [draftBotSize, setDraftBotSize] = useState<BotButtonSize>(preferences.botButtonSize);
  useFocusEffect(useCallback(() => { setDraftBotSize(preferences.botButtonSize); }, [preferences.botButtonSize]));
  const pendingBotSize = draftBotSize !== preferences.botButtonSize;
  useFocusEffect(useCallback(() => { setDraftSize(text.size); }, [text.size]));
  const pendingSize = draftSize !== text.size;
  const controlsDefault = preferences.showBot && preferences.fadeBotWhenIdle && preferences.notificationsEnabled && preferences.botButtonSize === "standard";
  const allDefault = controlsDefault && text.size === "standard" && draftSize === "standard" && draftBotSize === "standard";
  function confirmReset() {
    Alert.alert("Ibalik sa default?", "I-o-on muli ang notifications, floating Bot, at idle fade. Ibabalik din sa Karaniwan ang laki ng Bot button. Para sa text size, pipiliin ang Karaniwan sa preview. Pindutin pa rin ang Apply para gamitin ito.", [
      { text: "Kanselahin", style: "cancel" },
      { text: "Ibalik", onPress: () => {
        updateAppPreferences(DEFAULT_PREFERENCES);
        setDraftSize("standard"); setDraftBotSize("standard"); setResetDone(true);
        if (text.size !== "standard") scrollRef.current?.scrollTo({ y: 0, animated: true });
      } },
    ]);
  }
  const botDisabled = !loaded || !preferences.showBot;
  return <SubScreen title="Settings" scrollRef={scrollRef}
    onBack={() => { if (router.canGoBack()) router.back(); else router.replace("/(resident)/profile"); }}
    onScroll={navbarScroll.onScroll} onScrollBeginDrag={navbarScroll.onScrollBeginDrag} bottomPadding={navbarScroll.bottomPadding}>
      <Text accessibilityRole="header" style={s.sectionTitle}>Pagbabasa</Text>
      <View style={s.card}>
        <Text style={s.rowTitle}>Laki ng text</Text>
        <View accessibilityRole="radiogroup" accessibilityLabel="Laki ng text" style={s.segments}>
          {FONT_SIZE_OPTIONS.map(option => <Segment key={option.id} label={option.label} selected={draftSize === option.id} disabled={!text.loaded} onPress={() => setDraftSize(option.id)} />)}
        </View>
        <Text style={s.active}>Aktibo: <Text style={s.activeValue}>{FONT_SIZE_OPTIONS.find(o => o.id === text.size)?.label ?? text.size}</Text>{pendingSize ? "  ·  Preview: " + (FONT_SIZE_OPTIONS.find(o => o.id === draftSize)?.label ?? draftSize) : ""}</Text>
        <View style={s.preview} testID="font-size-preview">
          <TypographyPreview size={draftSize}><Text variant="section" style={{ fontWeight: "600", color: "#172033" }}>Mga update sa inyong report</Text><Text variant="body" style={{ color: "#374151", marginTop: 6 }}>Dito ninyo makikita ang mga update sa inyong report.</Text></TypographyPreview>
        </View>
        <ApplyRow label="I-apply ang laki ng text" cancelLabel="Kanselahin ang napiling laki" pending={pendingSize} disabled={!text.loaded || !pendingSize} onApply={() => text.setSize(draftSize)} onCancel={() => setDraftSize(text.size)} />
      </View>
      {text.error ? <Text accessibilityRole="alert" style={s.error}>{text.error}</Text> : null}

      <View style={s.rule} />
      <Text accessibilityRole="header" style={s.sectionTitle}>Notifications</Text>
      <View style={s.list}>
        <PreferenceRow icon="notifications-outline" title="Mga abiso sa app" description="Badge at preview sa Home. Bukas pa rin ang inbox kapag naka-off." value={preferences.notificationsEnabled} disabled={!loaded} onChange={notificationsEnabled => updateAppPreferences({ notificationsEnabled })} />
      </View>

      <View style={s.rule} />
      <Text accessibilityRole="header" style={s.sectionTitle}>Barangay Bot</Text>
      <View style={s.list}>
        <PreferenceRow icon="chatbubble-ellipses-outline" title="Floating chatbot" description="Nasa Home pa rin ang Bot kapag nakatago." value={preferences.showBot} disabled={!loaded} onChange={showBot => updateAppPreferences({ showBot })} />
        <View style={s.divider} />
        <PreferenceRow icon="contrast-outline" title="Pahinain kapag idle" description="Lumalabo kapag hindi ginagamit." value={preferences.fadeBotWhenIdle} disabled={botDisabled} onChange={fadeBotWhenIdle => updateAppPreferences({ fadeBotWhenIdle })} />
        <View style={s.divider} />
        <View style={[s.botSize, !preferences.showBot && { opacity: 0.5 }]}>
          <Text style={s.rowTitle}>Laki ng button</Text>
          <View accessibilityRole="radiogroup" accessibilityLabel="Laki ng floating Bot button" style={s.segments}>
            {BOT_BUTTON_SIZES.map(option => <Segment key={option.id} label={option.label} selected={draftBotSize === option.id} disabled={botDisabled} onPress={() => setDraftBotSize(option.id)} />)}
          </View>
          <Text style={s.active}>Aktibo: <Text style={s.activeValue}>{BOT_BUTTON_SIZES.find(o => o.id === preferences.botButtonSize)?.label}</Text>{pendingBotSize ? "  ·  Preview: " + BOT_BUTTON_SIZES.find(o => o.id === draftBotSize)?.label : ""}</Text>
          <View style={s.botPreview}><View style={{ width: getBotButtonSize(draftBotSize), height: getBotButtonSize(draftBotSize), borderRadius: getBotButtonSize(draftBotSize) / 2, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center", opacity: preferences.showBot ? 1 : 0.4 }}><Ionicons name="chatbubble-ellipses" size={Math.round(getBotButtonSize(draftBotSize) * 0.42)} color="#FFFFFF" /></View></View>
          <ApplyRow label="I-apply ang laki ng Bot button" cancelLabel="Kanselahin ang napiling laki ng Bot" pending={pendingBotSize} disabled={botDisabled || !pendingBotSize} onApply={() => updateAppPreferences({ botButtonSize: draftBotSize })} onCancel={() => setDraftBotSize(preferences.botButtonSize)} />
        </View>
      </View>

      <View style={s.rule} />
      <Text accessibilityRole="header" style={s.sectionTitle}>Seguridad</Text>
      <View style={s.list}>
        <Pressable accessibilityRole="button" onPress={() => router.push("/(resident)/change-password")} style={s.row}><View style={s.icon}><Ionicons name="lock-closed-outline" size={20} color={colors.primary} /></View><Text style={[s.rowTitle, { flex: 1 }]}>Change password</Text><Ionicons name="chevron-forward" size={17} color="#64748B" /></Pressable>
      </View>

      {error ? <Text accessibilityRole="alert" style={s.error}>{error}</Text> : null}
      {!loaded && <ActivityIndicator color={colors.primary} style={{ marginTop: 16 }} />}
      {resetDone && controlsDefault && !error && <Text accessibilityLiveRegion="polite" style={s.resetFeedback}>Naibalik na ang default na settings.</Text>}
      <Pressable accessibilityRole="button" accessibilityLabel="Ibalik sa default ang preferences" accessibilityState={{ disabled: !loaded || !text.loaded || allDefault }} disabled={!loaded || !text.loaded || allDefault} onPress={confirmReset} style={s.reset}>
        <Text style={[s.resetText, allDefault && { color: "#64748B" }]}>{allDefault ? "Naka-default na" : "Ibalik sa default"}</Text>
      </Pressable>
  </SubScreen>;
}
function Segment({ label, selected, disabled, onPress }: { label: string; selected: boolean; disabled: boolean; onPress: () => void }) {
  return <Pressable accessibilityRole="radio" accessibilityLabel={label} accessibilityState={{ checked: selected, disabled }} disabled={disabled} onPress={onPress} style={[s.segment, selected && s.segmentSelected]}><Text style={[s.segmentText, selected && s.segmentTextSelected]}>{label}</Text></Pressable>;
}
function ApplyRow({ label, cancelLabel, pending, disabled, onApply, onCancel }: { pending: boolean; label: string; cancelLabel: string; disabled: boolean; onApply: () => void; onCancel: () => void }) {
  return <View style={[s.applyRow, !pending && { opacity: 0.45 }]}>
    <Pressable accessibilityRole="button" accessibilityLabel={cancelLabel} disabled={!pending} onPress={onCancel} style={s.cancel}><Text style={s.cancelText}>Kanselahin</Text></Pressable>
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled }} disabled={disabled} onPress={onApply} style={s.apply}><Text style={s.applyText}>I-apply</Text></Pressable>
  </View>;
}
function PreferenceRow({ icon, title, description, value, disabled, onChange }: { icon: keyof typeof Ionicons.glyphMap; title: string; description: string; value: boolean; disabled: boolean; onChange: (value: boolean) => void }) {
  return <View style={[s.row, disabled && { opacity: 0.5 }]}><View style={s.icon}><Ionicons name={icon} size={20} color={colors.primary} /></View><View style={{ flex: 1, minWidth: 0 }}><Text style={s.rowTitle}>{title}</Text><Text style={s.description}>{description}</Text></View><Switch accessibilityLabel={title} accessibilityHint={description} value={value} disabled={disabled} onValueChange={onChange} trackColor={{ false: "#DCE2ED", true: "#C5D2F6" }} thumbColor={value ? colors.primary : "#FFFFFF"} /></View>;
}
const s = StyleSheet.create({
  rule: { height: StyleSheet.hairlineWidth, backgroundColor: "#D9E0EC", marginVertical: 20 },
  sectionTitle: { ...homeStyles.sectionTitle, marginBottom: 12 },
  card: { ...homeStyles.card, borderRadius: 16, padding: 16 }, list: { ...homeStyles.card, borderRadius: 16, paddingHorizontal: 16 },
  row: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 14 }, icon: { ...homeStyles.itemIcon, backgroundColor: "#F1F3F7" },
  rowTitle: { fontSize: 14, lineHeight: 22, fontWeight: "600", color: "#172033" }, description: { fontSize: 12, lineHeight: 18, color: "#64748B", marginTop: 2 },
  divider: { height: StyleSheet.hairlineWidth, backgroundColor: "#E3E8F0" },
  segments: { flexDirection: "row", flexWrap: "wrap", gap: 4, padding: 3, marginTop: 10, borderRadius: 14, backgroundColor: "#ECEFF6" },
  segment: { flexGrow: 1, minHeight: 40, paddingHorizontal: 10, alignItems: "center", justifyContent: "center", borderRadius: 11, borderWidth: 1, borderColor: "transparent" },
  segmentSelected: { backgroundColor: "#FFFFFF", borderColor: "#DFE5EF" },
  segmentText: { fontSize: 12, lineHeight: 18, fontWeight: "500", color: "#52617A" }, segmentTextSelected: { color: colors.primary, fontWeight: "600" },
  active: { fontSize: 12, lineHeight: 18, color: "#64748B", marginTop: 10 }, activeValue: { fontWeight: "600", color: colors.primary },
  preview: { marginTop: 14, padding: 14, borderRadius: 12, backgroundColor: "#F7F9FD" },
  botSize: { paddingVertical: 14 }, botPreview: { alignItems: "center", paddingTop: 14 },
  applyRow: { flexDirection: "row", gap: 8, marginTop: 14 }, cancel: { minHeight: 44, paddingHorizontal: 16, alignItems: "center", justifyContent: "center" }, cancelText: { fontSize: 14, fontWeight: "500", color: "#52617A" },
  apply: { flex: 1, minHeight: 44, borderRadius: 12, alignItems: "center", justifyContent: "center", backgroundColor: colors.primary }, applyText: { fontSize: 14, fontWeight: "600", color: "#FFFFFF" },
  error: { color: "#9B3E27", fontSize: 12, lineHeight: 20, marginTop: 12 },
  resetFeedback: { fontSize: 12, lineHeight: 18, color: "#397354", textAlign: "center", marginTop: 16 },
  reset: { minHeight: 48, alignItems: "center", justifyContent: "center", marginTop: 8 }, resetText: { fontSize: 14, fontWeight: "600", color: colors.primary },
});
