import { isLoaded, useFonts } from "expo-font";
import type { TextStyle } from "react-native";
import { Inter_400Regular } from "@expo-google-fonts/inter/400Regular";
import { Inter_500Medium } from "@expo-google-fonts/inter/500Medium";
import { Inter_600SemiBold } from "@expo-google-fonts/inter/600SemiBold";
import { Inter_700Bold } from "@expo-google-fonts/inter/700Bold";
import { Inter_800ExtraBold } from "@expo-google-fonts/inter/800ExtraBold";

const FACES = { Inter_400Regular, Inter_500Medium, Inter_600SemiBold, Inter_700Bold, Inter_800ExtraBold };

/** True once the app may draw text: the fonts loaded, or failed and the system font is used. */
export function useAppFonts() {
  const [loaded, error] = useFonts(FACES);
  return loaded || Boolean(error);
}

/** The Inter face for a fontWeight. Android cannot pick a weight inside a custom
 *  family, so each weight is its own family and fontWeight is reset to normal.
 *  Returns nothing until the face is loaded, keeping the system font and weight. */
export function appFont(weight?: TextStyle["fontWeight"]): TextStyle | undefined {
  const value = weight === "bold" ? 700 : Number(weight) || 400;
  const face: keyof typeof FACES =
    value >= 800 ? "Inter_800ExtraBold"
    : value >= 700 ? "Inter_700Bold"
    : value >= 600 ? "Inter_600SemiBold"
    : value >= 500 ? "Inter_500Medium"
    : "Inter_400Regular";
  return isLoaded(face) ? { fontFamily: face, fontWeight: "normal" } : undefined;
}
