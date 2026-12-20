import { Text } from "@/components/AppText";
import { useEffect, useRef, useState } from "react";
import { View, Pressable, Linking, Alert, StyleSheet } from "react-native";
import { Ionicons } from "@/components/AppIcon";
import * as Clipboard from "expo-clipboard";
import { colors } from "@/lib/theme";
// Directory's emergency red: brighter than the app's maroon so it reads as
// urgent beside the navy header. Passes 4.5:1 on white and on its own tint.
export const EMERGENCY_RED = "#C4202F";
const EMERGENCY_TINT = "#FDECEE";
export type DirectoryContact = { id: string; name: string; role: string; phone: string; urgent: boolean };
/** Presentation only: keep the original number for dialing and copying. */
export function displayDirectoryPhone(phone: string): string {
  const digits = phone.replace(/[\s()-]/g, "");
  if (/^09\d{9}$/.test(digits)) return `${digits.slice(0, 4)} ${digits.slice(4, 7)} ${digits.slice(7)}`;
  if (/^\+639\d{9}$/.test(digits)) return `+63 ${digits.slice(3, 6)} ${digits.slice(6, 9)} ${digits.slice(9)}`;
  return phone;
}
async function callContact(contact: DirectoryContact) {
  const phone = contact.phone.replace(/[^0-9+]/g, "");
  if (!phone) return;
  try { await Linking.openURL(`tel:${phone}`); }
  catch { Alert.alert("Hindi mabuksan ang tawag", "Maaari mong kopyahin ang numero at gamitin ang dialer ng telepono."); }
}
function useCopyNumber(phone: string) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  async function copy() {
    if (!phone.trim()) return;
    try {
      await Clipboard.setStringAsync(phone); setCopied(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1800);
    } catch { Alert.alert("Hindi makopya", "Pakisubukan muli."); }
  }
  return { copied, copy };
}
export function PrimaryDirectoryHotline({ contact }: { contact: DirectoryContact }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={`Tumawag sa ${contact.name}, ${contact.phone}`}
    onPress={() => { void callContact(contact); }} className="active:opacity-85" style={styles.hotline}>
    <Text style={styles.hotlineNumber}>{contact.phone}</Text>
    <View style={styles.hotlineIdentity}>
      <Text style={styles.hotlineLabel}>EMERGENCY HOTLINE</Text>
      <Text style={styles.hotlineName}>{contact.name}</Text>
    </View>
    <View pointerEvents="none" style={styles.hotlineAction}><Ionicons name="call" size={19} color="#FFFFFF" /></View>
  </Pressable>;
}
export function DirectoryContactCard({ contact }: { contact: DirectoryContact }) {
  const { copied, copy } = useCopyNumber(contact.phone);
  const hasPhone = Boolean(contact.phone.replace(/[^0-9+]/g, ""));
  const accent = contact.urgent ? EMERGENCY_RED : colors.primary;
  const tint = contact.urgent ? EMERGENCY_TINT : "#EEF2FB";
  return <View style={styles.card}>
    <Pressable accessibilityRole="button" accessibilityLabel={`Tumawag sa ${contact.name}, ${contact.phone}`} disabled={!hasPhone}
      onPress={() => { void callContact(contact); }} className="active:opacity-70" style={styles.contactBody}>
      <Text style={styles.name}>{contact.name}</Text>
      {contact.role ? <Text style={styles.role}>{contact.role}</Text> : null}
      <Text accessibilityLiveRegion="polite" style={[styles.phone, { color: copied ? "#16703F" : accent }, !hasPhone && styles.noPhone]}>{copied ? "Nakopya na ang numero" : hasPhone ? displayDirectoryPhone(contact.phone) : "Walang nakatalang numero"}</Text>
    </Pressable>
    {hasPhone && <Pressable accessibilityRole="button" accessibilityLabel={copied ? "Nakopya na" : `Kopyahin ang numero ng ${contact.name}`}
      onPress={() => { void copy(); }} className="active:opacity-60" style={styles.copy}>
      <Ionicons name={copied ? "checkmark" : "copy-outline"} size={18} color={copied ? "#16703F" : "#64748B"} />
    </Pressable>}
    <Pressable accessibilityRole="button" accessibilityLabel={`Tumawag sa ${contact.name}`} accessibilityState={{ disabled: !hasPhone }} disabled={!hasPhone}
      onPress={() => { void callContact(contact); }} className="active:opacity-70"
      style={[styles.call, { backgroundColor: hasPhone ? tint : "#F1F3F7" }]}>
      <Ionicons name="call" size={19} color={hasPhone ? accent : colors.outline} />
    </Pressable>
  </View>;
}
const styles = StyleSheet.create({
  // A row inside its section's card; the section draws the border.
  card: { flexDirection: "row", alignItems: "center", gap: 4, paddingLeft: 14, paddingRight: 10, paddingVertical: 9 },
  contactBody: { flex: 1, minWidth: 0 },
  name: { fontSize: 14, lineHeight: 19, fontWeight: "600", color: "#0B1B4D" },
  role: { fontSize: 12, lineHeight: 16, color: "#64748B" },
  phone: { fontSize: 14, lineHeight: 20, fontWeight: "600", marginTop: 1, fontVariant: ["tabular-nums"] },
  noPhone: { fontSize: 12, lineHeight: 18, fontWeight: "400", color: colors.onSurfaceVariant },
  copy: { width: 38, height: 38, borderRadius: 19, alignItems: "center", justifyContent: "center" },
  call: { width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center" },
  hotline: { flexDirection: "row", alignItems: "center", gap: 12, backgroundColor: "#FFF3F4", borderWidth: 1, borderColor: "#F6CDD2", borderRadius: 16, paddingLeft: 14, paddingRight: 10, paddingVertical: 10, marginBottom: 20 },
  hotlineLabel: { color: EMERGENCY_RED, fontSize: 10, lineHeight: 14, letterSpacing: 0.8, fontWeight: "700" },
  hotlineIdentity: { flex: 1, minWidth: 0, borderLeftWidth: 1, borderLeftColor: "#F2BFC6", paddingLeft: 12 },
  hotlineNumber: { color: EMERGENCY_RED, fontSize: 32, lineHeight: 40, letterSpacing: -0.8, fontWeight: "800", fontVariant: ["tabular-nums"] },
  hotlineName: { color: "#4A1C22", fontSize: 12, lineHeight: 17, fontWeight: "600" },
  hotlineAction: { width: 42, height: 42, borderRadius: 21, alignItems: "center", justifyContent: "center", backgroundColor: EMERGENCY_RED },
});
