import { StyleSheet } from "react-native";
import { colors } from "@/lib/theme";

// Shared visual rules for the Home content and its notification preview.
export const homeStyles = StyleSheet.create({
  card: { backgroundColor: "#FFFFFF", borderWidth: 1, borderColor: "#DFE5EF", borderRadius: 20 },
  sectionHeading: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 14, minHeight: 24 },
  sectionTitle: { fontSize: 17, lineHeight: 24, fontWeight: "700", color: "#0B1B4D", letterSpacing: -0.3 },
  itemTitle: { fontSize: 15, lineHeight: 22, fontWeight: "600", color: "#172033" },
  itemIcon: { width: 40, height: 40, borderRadius: 12, backgroundColor: colors.residentTint, alignItems: "center", justifyContent: "center" },

  divider: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: "#E3E8F0" },
  link: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 2, minHeight: 34, paddingLeft: 14, paddingRight: 9, borderRadius: 17, borderWidth: 1, borderColor: "#C9D4EC", backgroundColor: "#FFFFFF" },
  linkText: { fontSize: 13, lineHeight: 18, fontWeight: "600", color: "#021C84" },
  metadata: { fontSize: 11, lineHeight: 18, color: "#64748B" },
});
