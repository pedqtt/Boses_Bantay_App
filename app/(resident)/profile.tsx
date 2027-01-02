import { useNavbarScroll } from "@/lib/navbar-scroll";
import { Text } from "@/components/AppText";
import { useState } from "react";
import { View, Pressable, StyleSheet, ActivityIndicator, Alert } from "react-native";
import { router } from "expo-router";
import { Ionicons } from "@/components/AppIcon";
import { useAuth } from "@/lib/auth-context";
import { signOut } from "@/lib/api/auth";
import { colors } from "@/lib/theme";
import { homeStyles } from "@/components/home/homeStyles";
import { BlueHeaderScreen } from "@/components/BlueHeaderScreen";
import { ReportNotifications } from "@/components/reports/ReportNotifications";
import { liveDataCache } from "@/lib/live-data-cache";

const STATUS = {
  unverified: { label: "Hindi pa verified", description: "I-submit ang inyong QC ID para sa verification.", icon: "shield-outline", background: "#FFF4DF", foreground: "#855A0B" },
  secretary_verified: { label: "Hinihintay ang authorization", description: "Na-verify na ng secretary. Hinihintay ang authorization ng Punong Barangay.", icon: "time-outline", background: "#FFF4DF", foreground: "#855A0B" },
  pb_authorized: { label: "Verified na", description: "Na-authorize na ng Punong Barangay ang inyong account.", icon: "shield-checkmark-outline", background: "#EAF5EE", foreground: "#246343" },
} as const;

export default function ProfileScreen() {
  const navbarScroll = useNavbarScroll();
  const { profile, signOut: clearSession } = useAuth();
  const [loggingOut, setLoggingOut] = useState(false);
  const status = profile?.barangayIdStatus ?? "unverified";
  const verification = STATUS[status] ?? STATUS.unverified;
  const name = [profile?.firstName, profile?.middleName, profile?.lastName].filter(part => part?.trim()).map(part => part!.trim()).join(" ") || profile?.fullName?.trim() || "Resident";
  const initials = [profile?.firstName, profile?.lastName].map(part => Array.from(part?.trim() || "")[0] || "").join("").toLocaleUpperCase();
  // The bell reads the notifications Home has already loaded.
  const owner = profile?.id ?? "";
  const account = liveDataCache.accounts.get(owner);
  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    try { await signOut(profile?.id); clearSession(); router.replace("/(auth)/login"); }
    catch { Alert.alert("Hindi makapag-log out", "Pakisubukan muli po."); }
    finally { setLoggingOut(false); }
  }
  return <ReportNotifications owner={owner} reports={account?.reports ?? []} notices={account?.notices ?? []} loading={false} error="" partial={false} refresh={() => {}}>{({ bell }) => <BlueHeaderScreen title="Profile" bell={bell}
    onScroll={navbarScroll.onScroll} onScrollBeginDrag={navbarScroll.onScrollBeginDrag} bottomPadding={navbarScroll.bottomPadding}>
      <View style={s.identityCard}>
        <View style={s.identity}>
          <View style={s.avatar}>{initials ? <Text style={s.initials}>{initials}</Text> : <Ionicons name="person-outline" size={26} color={colors.primary} />}</View>
          <View style={{ flex: 1, minWidth: 0 }}><Text style={s.name}>{name}</Text><Text style={s.resident}>Resident account</Text></View>
        </View>
        <View style={s.details}>
          <InfoRow icon="call-outline" label="Mobile number" value={profile?.phone || "Hindi pa nakatala"} />
          <View style={s.detailDivider} />
          <InfoRow icon="location-outline" label="Purok / address" value={profile?.purok || "Hindi pa nakatala"} />
        </View>
      </View>

      <View style={s.rule} />
      <Text accessibilityRole="header" style={s.sectionTitle}>QC ID</Text>
      <Pressable accessibilityRole="button" accessibilityLabel={`QC ID: ${verification.label}. Tingnan ang progress`} onPress={() => router.push("/(resident)/verify-id")} android_ripple={{ color: "#DFE7FC" }} style={s.verificationCard}>
        <View style={s.verificationHeading}>
          <View style={[s.statusIcon, { backgroundColor: verification.background }]}><Ionicons name={verification.icon} size={22} color={verification.foreground} /></View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={[s.statusLabel, { color: verification.foreground }]}>{verification.label}</Text>
            <Text numberOfLines={2} style={s.description}>{verification.description}</Text>
          </View>
        </View>
        <View style={[s.verifyAction, { backgroundColor: verification.background, borderColor: verification.background }]}><Text style={[s.verifyText, { color: verification.foreground }]}>{status === "unverified" ? "I-verify ang QC ID" : "Tingnan ang progress"}</Text><Ionicons name="arrow-forward" size={15} color={verification.foreground} /></View>
      </Pressable>

      <View style={s.rule} />
      <Text accessibilityRole="header" style={s.sectionTitle}>Settings</Text>
      <View style={s.settingsCard}>
        <SettingsRow icon="settings-outline" label="Settings" onPress={() => router.push("/(resident)/settings")} />
        <SettingsRow icon="help-circle-outline" label="Help & support" last />
      </View>

      <Pressable accessibilityRole="button" accessibilityState={{ disabled: loggingOut, busy: loggingOut }} disabled={loggingOut} onPress={handleLogout} android_ripple={{ color: "#FBE4E6" }} style={s.logout}>
        <View style={s.logoutIcon}>{loggingOut ? <ActivityIndicator size="small" color={colors.error} /> : <Ionicons name="log-out-outline" size={21} color={colors.error} />}</View><Text style={s.logoutText}>{loggingOut ? "Nagla-log out…" : "Log out"}</Text>
      </Pressable>
  </BlueHeaderScreen>}</ReportNotifications>;
}
function InfoRow({ icon, label, value }: { icon: keyof typeof Ionicons.glyphMap; label: string; value: string }) {
  return <View style={s.infoRow}><Ionicons name={icon} size={18} color="#64748B" style={{ marginTop: 2 }} /><View style={{ flex: 1, minWidth: 0 }}><Text style={s.fieldLabel}>{label}</Text><Text selectable style={s.fieldValue}>{value}</Text></View></View>;
}
function SettingsRow({ icon, label, onPress, last = false }: { icon: keyof typeof Ionicons.glyphMap; label: string; onPress?: () => void; last?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={onPress ? label : `${label}, malapit na`} accessibilityState={{ disabled: !onPress }} disabled={!onPress} onPress={onPress} android_ripple={{ color: "rgba(22,80,176,0.04)" }} style={[s.settingsRow, !last && s.settingsDivider]}>
    <View style={s.settingsIcon}><Ionicons name={icon} size={20} color={onPress ? colors.primary : "#64748B"} /></View><Text style={[s.settingsLabel, onPress && { color: "#172033" }]}>{label}</Text>{onPress ? <Ionicons name="chevron-forward" size={17} color="#64748B" /> : <Text style={s.comingSoon}>Malapit na</Text>}
  </Pressable>;
}
const s = StyleSheet.create({
  rule: { height: StyleSheet.hairlineWidth, backgroundColor: "#D9E0EC", marginBottom: 20 },
  identityCard: { ...homeStyles.card, borderRadius: 16, padding: 16, marginBottom: 20 }, identity: { flexDirection: "row", alignItems: "center", gap: 14 }, avatar: { width: 52, height: 52, borderRadius: 26, backgroundColor: colors.residentTint, alignItems: "center", justifyContent: "center" }, initials: { fontSize: 21, lineHeight: 28, fontWeight: "600", color: colors.primary }, name: { fontSize: 21, lineHeight: 29, fontWeight: "600", color: "#172033", letterSpacing: -0.3 }, resident: { fontSize: 12, lineHeight: 19, color: "#64748B", marginTop: 4 },
  details: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: "#E3E8F0", marginTop: 14, paddingTop: 14 }, infoRow: { flexDirection: "row", alignItems: "flex-start", gap: 12 }, fieldLabel: { fontSize: 11, lineHeight: 18, color: "#64748B", marginBottom: 3 }, fieldValue: { fontSize: 14, lineHeight: 22, color: "#172033", fontWeight: "500" }, detailDivider: { height: 10 },
  sectionTitle: { ...homeStyles.sectionTitle, marginBottom: 12 }, verificationCard: { ...homeStyles.card, borderRadius: 16, padding: 16, marginBottom: 20 }, verificationHeading: { flexDirection: "row", alignItems: "center", gap: 12 }, statusIcon: { width: 44, height: 44, borderRadius: 14, alignItems: "center", justifyContent: "center" }, statusLabel: { fontSize: 15, lineHeight: 22, fontWeight: "700" }, description: { fontSize: 12, lineHeight: 18, color: "#64748B", marginTop: 2 }, verifyAction: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 8, minHeight: 42, marginTop: 14, borderRadius: 12, borderWidth: 1, borderColor: "#C9D4EC", backgroundColor: "#FFFFFF" }, verifyText: { fontSize: 13, lineHeight: 19, fontWeight: "600", color: colors.primary },
  settingsCard: { ...homeStyles.card, borderRadius: 16, paddingHorizontal: 16, marginBottom: 20 }, settingsRow: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 12 }, settingsDivider: { borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: "#E3E8F0" }, settingsIcon: { ...homeStyles.itemIcon, backgroundColor: "#F1F3F7" }, settingsLabel: { flex: 1, fontSize: 14, lineHeight: 22, color: "#64748B" }, comingSoon: { fontSize: 10, lineHeight: 16, fontWeight: "500", color: "#64748B", backgroundColor: "#F1F3F7", paddingHorizontal: 8, paddingVertical: 4, borderRadius: 7 },
  logout: { ...homeStyles.card, borderRadius: 16, flexDirection: "row", alignItems: "center", gap: 12, padding: 12, overflow: "hidden" }, logoutIcon: { width: 38, height: 38, borderRadius: 12, backgroundColor: colors.errorContainer, alignItems: "center", justifyContent: "center" }, logoutText: { fontSize: 14, lineHeight: 22, fontWeight: "600", color: colors.error },
});
