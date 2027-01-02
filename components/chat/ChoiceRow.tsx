import { useState } from "react";
import { Pressable } from "react-native";
import { Text } from "@/components/AppText";
import { Ionicons } from "@/components/AppIcon";

/** The one look of a choice in the Barangay Bot chat: a plain pale blue row with an arrow, no border.
 *  Used for the documents on the opening page, the choices inside a document and the questions inside an answer.
 *  Plain styles, with the pressed colour kept in state: NativeWind's Pressable wrapper drops a style given as a function. */
export function ChoiceRow({ text, onPress, disabled, faded }: { text: string; onPress: () => void; disabled?: boolean; faded?: boolean }) {
  const [pressed, setPressed] = useState(false);
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={text} accessibilityState={{ disabled: Boolean(disabled) }}
      onPressIn={() => setPressed(true)} onPressOut={() => setPressed(false)} android_ripple={{ color: "transparent" }}
      style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 14, paddingHorizontal: 16, borderRadius: 16, backgroundColor: pressed ? "#E3E9F7" : "#EEF2FA", opacity: disabled ? 0.4 : faded ? 0.65 : 1 }}>
      <Text style={{ flex: 1, fontSize: 14, lineHeight: 20, color: "#0B1B4D" }}>{text}</Text>
      <Ionicons name="arrow-forward" size={15} color="#1650B0" />
    </Pressable>
  );
}
