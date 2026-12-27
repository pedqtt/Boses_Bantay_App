import { Text } from "@/components/AppText";
import { Pressable, View } from "react-native";
import type { Correction } from "@/lib/api/chat";
import { colors } from "@/lib/theme";

const WORDS = {
  english: {
    corrected: "We corrected an earlier answer", checking: "An earlier answer is being checked", changed: "The information was updated",
    asked: "You asked", told: "Earlier answer", right: "Correct answer",
    wait: "Please do not rely on it yet. Ask at the Barangay Hall for the correct amount.",
    again: "The earlier answer may be wrong. Please ask again to get the updated one.",
    pay: "Please confirm the amount at the Barangay Hall before you pay.", ok: "OK, got it", ask: "Ask again",
  },
  tagalog: {
    corrected: "May itinama po kami sa naunang sagot", checking: "Tinitingnan pa po ang isang naunang sagot", changed: "Na-update po ang impormasyon",
    asked: "Tanong ninyo", told: "Naunang sagot", right: "Tamang sagot",
    wait: "Huwag po muna itong sundin. Magtanong po sa Barangay Hall para sa tamang halaga.",
    again: "Maaaring mali po ang naunang sagot. Magtanong po ulit para sa bagong sagot.",
    pay: "Kumpirmahin po muna ang halaga sa Barangay Hall bago magbayad.", ok: "OK po", ask: "Magtanong ulit",
  },
};

/** Tells the resident that an answer they received earlier was wrong, and what is right. */
export function CorrectionNotice({ item, busy, onDone, onAsk }: { item: Correction; busy: boolean; onDone: () => void; onAsk: () => void }) {
  const say = WORDS[item.answer.language === "english" ? "english" : "tagalog"];
  const fact = (label: string, value: string, strong = false) => (
    <View style={{ gap: 2 }}>
      <Text style={{ fontSize: 12, lineHeight: 17, color: colors.onSurfaceVariant }}>{label}</Text>
      <Text selectable style={{ fontSize: 15, lineHeight: 23, fontWeight: strong ? "600" : "400", color: colors.onSurface }}>{value}</Text>
    </View>
  );
  return (
    <View accessibilityLiveRegion="polite" style={{ width: "100%", maxWidth: 560, alignSelf: "center", gap: 12, padding: 16, borderRadius: 18, borderWidth: 1, borderColor: colors.primaryMuted, backgroundColor: "#FFFFFF" }}>
      <Text accessibilityRole="header" style={{ fontSize: 16, lineHeight: 23, fontWeight: "700", color: colors.onPrimaryContainer }}>{say[item.state]}</Text>
      {fact(say.asked, item.answer.question)}
      {fact(say.told, item.answer.fees.join(", "))}
      {item.state === "corrected" && item.text ? fact(say.right, item.text, true) : null}
      <Text style={{ fontSize: 14, lineHeight: 21, color: colors.onSurfaceVariant }}>{item.state === "corrected" ? say.pay : item.state === "checking" ? say.wait : say.again}</Text>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        {item.state === "changed" ? (
          <Pressable onPress={onAsk} disabled={busy} accessibilityRole="button" className="active:opacity-70"
            style={{ minHeight: 44, justifyContent: "center", paddingHorizontal: 18, borderRadius: 14, backgroundColor: colors.primary, opacity: busy ? 0.5 : 1 }}>
            <Text style={{ fontSize: 14, fontWeight: "600", color: colors.onPrimary }}>{say.ask}</Text>
          </Pressable>
        ) : null}
        <Pressable onPress={onDone} accessibilityRole="button" className="active:opacity-70"
          style={{ minHeight: 44, justifyContent: "center", paddingHorizontal: 18, borderRadius: 14, backgroundColor: colors.residentTint }}>
          <Text style={{ fontSize: 14, fontWeight: "600", color: colors.onPrimaryContainer }}>{say.ok}</Text>
        </Pressable>
      </View>
    </View>
  );
}
