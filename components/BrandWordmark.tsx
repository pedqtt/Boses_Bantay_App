import { StyleSheet } from "react-native";
import { appFont } from "@/lib/fonts";

export const WORDMARK = "BOSES BANTAY · BARANGAY MILAGROSA";

/** The small name line under the header logos. The splash draws its caption
 *  with this same style so it can glide into place and hand over unnoticed.
 *  Call during render: the font is only picked up once it has loaded. */
export function wordmarkStyle() {
  return [styles.text, appFont("600")];
}

const styles = StyleSheet.create({
  text: { textAlign: "center", fontSize: 9, lineHeight: 13, fontWeight: "600", letterSpacing: 1.6, color: "#FFFFFF", includeFontPadding: false },
});
