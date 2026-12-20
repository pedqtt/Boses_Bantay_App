import { SubScreen } from "@/components/SubScreen";
import { Text, TextInput } from "@/components/AppText";
import { useCallback, useEffect, useRef, useState } from "react";
import { View, Pressable, Animated, Easing, useWindowDimensions, Image, ActivityIndicator, Alert, StyleSheet } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { router, useFocusEffect, useNavigation } from "expo-router";
import { Ionicons } from "@/components/AppIcon";
import * as ImagePicker from "expo-image-picker";
import { useAuth } from "@/lib/auth-context";
import { colors } from "@/lib/theme";
import { homeStyles } from "@/components/home/homeStyles";

// Uses the existing local demo submission flow; server-side review is not connected yet.
export default function VerifyIdScreen() {
  const [imageUri, setImageUri] = useState<string | null>(null);
  const [idNumber, setIdNumber] = useState("");
  const [consentGiven, setConsentGiven] = useState(false);
  const [loading, setLoading] = useState(false);
  const [picking, setPicking] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [focused, setFocused] = useState(false);
  const { profile, signIn } = useAuth();
  const status = profile?.barangayIdStatus ?? "unverified";
  const authorized = status === "pb_authorized";
  // Show progress after a fresh submit, or whenever the resident reopens this from Profile and already has a status.
  const viewing = submitted || status !== "unverified";

  // This screen was still showing the bottom tab bar the whole time,
  // unlike report.tsx and bot.tsx. Harmless while the keyboard is closed,
  // but the moment the resident taps into "Numero ng QC ID" and the
  // keyboard opens, the tab bar has nowhere to go but stay put right above
  // it - which is exactly what "submit button stuck to the navbar with no
  // space" was: the button, the tab bar, and the keyboard all stacked with
  // zero breathing room between them. Hiding the tab bar here, same recipe
  // as those two screens, removes the thing the button was colliding with.
  const navigation = useNavigation();
  const insets = useSafeAreaInsets();
  useFocusEffect(
    useCallback(() => {
      navigation.setOptions({ tabBarStyle: { display: "none" } });
      return () => {
        navigation.setOptions({ tabBarStyle: undefined });
      };
    }, [navigation])
  );

  async function pickPhoto(source: "camera" | "gallery") {
    if (picking || loading) return;
    setPicking(true);
    try {
      if (source === "camera") {
        const permission = await ImagePicker.requestCameraPermissionsAsync();
        if (!permission.granted) { Alert.alert("Kailangan ang camera", "I-allow ang camera sa Settings, o pumili na lang sa gallery."); return; }
      }
      const options: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], allowsEditing: true, aspect: [8, 5], quality: 0.7 };
      const result = source === "camera" ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
      if (!result.canceled && result.assets?.[0]?.uri) setImageUri(result.assets[0].uri);
    } catch { Alert.alert("Hindi mabuksan", "Subukan ulit."); }
    finally { setPicking(false); }
  }

  async function handleSubmit() {
    if (!imageUri) {
      Alert.alert("Wala pang litrato", "Kunan muna ng litrato ang inyong QC ID.");
      return;
    }

    if (!idNumber.trim()) {
      Alert.alert("Wala pang ID number", "Ilagay ang number na nasa inyong QC ID.");
      return;
    }

    if (!profile?.id) {
      Alert.alert("May problema", "Hindi makita ang account. Mag-log in ulit.");
      return;
    }

    if (!consentGiven) {
      Alert.alert("Kailangan ang pahintulot", "I-tsek muna ang pahintulot sa baba.");
      return;
    }

    setLoading(true);

    // TEMPORARY pass-through - replace this whole block with the real flow
    // once the backend exists:
    //   1. Upload `imageUri` to Supabase storage (barangay_ids bucket, or
    //      resident_documents per the DB plan).
    //   2. Write idNumber + the uploaded file path to the resident's row,
    //      with barangay_id_status/verification_status set to "pending"  -
    //      NOT authorized yet.
    //   3. router.replace("/(resident)/pending") so the resident waits for
    //      an actual officer to cross-reference the ID, matching the real
    //      barangay process (secretary review, then Captain sign-off).
    // For now there's no officer to do that cross-reference, so submitting
    // goes straight to "pb_authorized" and into the app.
    setTimeout(() => {
      setLoading(false);
      setSubmitted(true); // confirmation first; the resident taps through to Home
    }, 600); // brief delay so the loading state is visible, not a network call
  }

  const canSubmit = Boolean(imageUri) && Boolean(idNumber.trim()) && consentGiven;

  const pulse = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (!viewing || authorized) return;
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(pulse, { toValue: 1, duration: 1800, easing: Easing.inOut(Easing.ease), useNativeDriver: true }),
      Animated.timing(pulse, { toValue: 0, duration: 1800, easing: Easing.inOut(Easing.ease), useNativeDriver: true }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [viewing, authorized, pulse]);
  // One-time celebration when the verified view opens: the check pops and a small confetti burst fades out.
  const burst = useRef(new Animated.Value(0)).current;
  const pop = useRef(new Animated.Value(0.5)).current;
  useEffect(() => {
    if (!viewing || !authorized) return;
    Animated.parallel([
      Animated.spring(pop, { toValue: 1, friction: 4, tension: 120, useNativeDriver: true }),
      Animated.timing(burst, { toValue: 1, duration: 1100, easing: Easing.out(Easing.cubic), useNativeDriver: true }),
    ]).start();
  }, [viewing, authorized, burst, pop]);
  function goHome() {
    if (!profile) return;
    signIn({ ...profile, barangayIdStatus: "pb_authorized" });
    router.replace("/(resident)/home");
  }
  const { height } = useWindowDimensions();
  // Fill the screen below the header so the submit area sits at the bottom on tall phones.
  const minHeight = height - insets.top - 66 - 20 - (insets.bottom + 32);
  const busy = loading || picking;
  if (viewing) {
    return <SubScreen title="Verify QC ID" bottomPadding={insets.bottom + 32} onBack={() => { if (submitted) return; if (router.canGoBack()) router.back(); else router.replace("/(resident)/profile"); }}>
      <View style={s.wait} accessibilityLiveRegion="polite">
        <View style={s.clockWrap}>
          {authorized ? CONFETTI.map((c, i) => <Animated.View key={i} pointerEvents="none" style={[s.confetti, {
            width: c.size, height: c.size * (c.round ? 1 : 0.5), borderRadius: c.round ? c.size / 2 : 1, backgroundColor: c.color,
            opacity: burst.interpolate({ inputRange: [0, 0.15, 0.7, 1], outputRange: [0, 1, 1, 0] }),
            transform: [
              { translateX: burst.interpolate({ inputRange: [0, 1], outputRange: [0, Math.cos(c.angle) * c.dist] }) },
              { translateY: burst.interpolate({ inputRange: [0, 1], outputRange: [0, Math.sin(c.angle) * c.dist + 22] }) },
              { rotate: burst.interpolate({ inputRange: [0, 1], outputRange: ["0deg", `${c.spin}deg`] }) },
            ] }]} />) : null}
          <View style={[s.clock, authorized && s.clockDone]}>
            {authorized
              ? <Animated.View style={{ transform: [{ scale: pop }] }}><Ionicons name="checkmark" size={40} color="#2E8B63" /></Animated.View>
              : <Animated.View style={{ opacity: pulse.interpolate({ inputRange: [0, 1], outputRange: [1, 0.45] }) }}><Ionicons name="time-outline" size={40} color={colors.primary} /></Animated.View>}
          </View>
        </View>
        <Text style={s.waitTitle}>{authorized ? "Na-verify na ang QC ID" : "Naghihintay ng verification"}</Text>
        <Text style={s.waitText}>{authorized ? "Na-authorize na ang inyong account." : status === "secretary_verified" ? "Na-verify na ng secretary. Hinihintay ang Punong Barangay." : "Natanggap na ang inyong QC ID. Sinusuri pa ito."}</Text>
      </View>
      <View style={[s.summaryRow, { flexDirection: "column", alignItems: "stretch", gap: 0, paddingHorizontal: 18, paddingVertical: 16, marginBottom: 12 }]}>
        <View style={s.step}><View style={[s.dot, s.dotDone]}><Ionicons name="checkmark" size={12} color="#FFFFFF" /></View><Text style={s.stepText}>Naipasa ang ID</Text></View>
        <View style={s.line} />
        <View style={s.step}>{authorized ? <View style={[s.dot, s.dotDone]}><Ionicons name="checkmark" size={12} color="#FFFFFF" /></View> : <Animated.View style={[s.dot, s.dotActive, { opacity: pulse.interpolate({ inputRange: [0, 1], outputRange: [1, 0.55] }) }]} />}<Text style={[s.stepText, !authorized && { fontWeight: "700", color: colors.primary }]}>Sinusuri ang ID</Text></View>
        <View style={s.line} />
        <View style={s.step}>{authorized ? <View style={[s.dot, s.dotDone]}><Ionicons name="checkmark" size={12} color="#FFFFFF" /></View> : <View style={s.dot} />}<Text style={[s.stepText, !authorized && { color: "#94A3B8" }]}>Na-verify</Text></View>
      </View>
      {idNumber.trim() ? <View style={s.summaryRow}>
        {imageUri ? <Image source={{ uri: imageUri }} style={s.thumb} resizeMode="cover" accessibilityLabel="Naipasang larawan ng QC ID" /> : null}
        <View style={{ flex: 1 }}>
          <Text style={s.summaryLabel}>ID NUMBER</Text>
          <Text numberOfLines={1} style={s.summaryValue}>{idNumber.trim()}</Text>
        </View>
        {!authorized ? <View style={s.pill}><Text style={s.pillText}>Pending</Text></View> : null}
      </View> : null}
      <Pressable accessibilityRole="button" onPress={submitted ? goHome : () => { if (router.canGoBack()) router.back(); else router.replace("/(resident)/profile"); }} style={[s.submit, { marginTop: 18 }]}><Text style={s.submitText}>{submitted ? "Bumalik sa Home" : "Bumalik"}</Text></Pressable>
    </SubScreen>;
  }
  const done = [Boolean(imageUri), Boolean(idNumber.trim())];
  return <SubScreen title="Verify QC ID" keyboardAware bottomPadding={insets.bottom + 32}
    onBack={() => { if (loading) return; if (router.canGoBack()) router.back(); else router.replace("/(resident)/profile"); }}>
    <View style={[s.page, { minHeight }]}>
    <View style={s.top}>
    <View style={s.card}>
      <View style={s.heading}>
        <View style={[s.badge, done[0] && s.badgeDone]}>{done[0] ? <Ionicons name="checkmark" size={13} color="#FFFFFF" /> : <Text style={s.badgeText}>1</Text>}</View>
        <Text accessibilityRole="header" style={s.title}>Litrato ng ID</Text>
      </View>
      <View style={s.preview}>
        {imageUri
          ? <><Image source={{ uri: imageUri }} style={s.image} resizeMode="contain" accessibilityLabel="Napiling larawan ng QC ID" /><Pressable accessibilityRole="button" accessibilityLabel="Alisin ang litrato ng ID" disabled={busy} onPress={() => setImageUri(null)} hitSlop={8} style={[s.clear, busy && s.disabled]}><Ionicons name="close" size={16} color="#FFFFFF" /></Pressable></>
          : <Pressable accessibilityRole="button" accessibilityLabel="Kunan ng litrato ang ID" disabled={busy} onPress={() => void pickPhoto("camera")} style={s.frame}><View style={[s.corner, s.tl]} /><View style={[s.corner, s.tr]} /><View style={[s.corner, s.bl]} /><View style={[s.corner, s.br]} /><View style={s.scanIcon}><Ionicons name="scan-outline" size={26} color={colors.primary} /></View><Text style={s.frameTitle}>Kunan ang QC ID</Text><Text style={s.hint}>Buo at malinaw ang kuha</Text></Pressable>}
      </View>
      <View style={s.actions}>
        <Pressable accessibilityRole="button" accessibilityLabel="Kunan ng litrato ang ID" disabled={busy} onPress={() => void pickPhoto("camera")} style={[s.action, s.actionPrimary, busy && s.disabled]}>
          <Ionicons name="camera-outline" size={18} color="#FFFFFF" /><Text style={s.actionPrimaryText}>{imageUri ? "Ulitin" : "Camera"}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" accessibilityLabel="Pumili ng ID sa gallery" disabled={busy} onPress={() => void pickPhoto("gallery")} style={[s.action, s.actionSecondary, busy && s.disabled]}>
          <Ionicons name="images-outline" size={18} color={colors.primary} /><Text style={s.actionSecondaryText}>Gallery</Text>
        </Pressable>
      </View>

    </View>

    <View style={s.card}>
      <View style={s.heading}>
        <View style={[s.badge, done[1] && s.badgeDone]}>{done[1] ? <Ionicons name="checkmark" size={13} color="#FFFFFF" /> : <Text style={s.badgeText}>2</Text>}</View>
        <Text accessibilityRole="header" style={s.title}>ID number</Text>
      </View>
      <View style={[s.inputBox, focused && s.inputFocused]}>
        <Ionicons name="card-outline" size={18} color={focused ? colors.primary : "#64748B"} />
        <TextInput accessibilityLabel="ID number ng QC ID" value={idNumber} onChangeText={setIdNumber} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} editable={!loading} placeholder="Hal. BGY-2026-00123" placeholderTextColor="#64748B" autoCapitalize="characters" autoCorrect={false} maxLength={100} returnKeyType="done" style={s.input} />
        {idNumber && !loading ? <Pressable accessibilityRole="button" accessibilityLabel="Burahin ang ID number" hitSlop={10} onPress={() => setIdNumber("")} style={s.erase}><Ionicons name="close-circle" size={18} color="#94A3B8" /></Pressable> : null}
      </View>
      <Text style={[s.hint, { textAlign: "left", marginTop: 8 }]}>Kopyahin ang number na nasa ID.</Text>
    </View>

    </View>

    <View style={s.bottom}>
    <Pressable accessibilityRole="checkbox" accessibilityLabel="Pahintulot na gamitin ang litrato at ID number para ma-verify" accessibilityState={{ checked: consentGiven, disabled: loading }} disabled={loading} onPress={() => setConsentGiven(v => !v)} style={[s.consent, consentGiven && s.consentOn]}>
      <Ionicons name={consentGiven ? "checkbox" : "square-outline"} size={22} color={consentGiven ? colors.primary : "#64748B"} />
      <Text style={s.consentText}>Sang-ayon akong gamitin ang litrato at ID number ko para ma-verify ang account ko.</Text>
    </Pressable>

    <Pressable accessibilityRole="button" accessibilityState={{ disabled: busy || !canSubmit, busy: loading }} onPress={handleSubmit} disabled={busy || !canSubmit} style={[s.submit, (!canSubmit || busy) && s.submitDisabled]}>
      {loading ? <ActivityIndicator color="white" /> : <><Text style={s.submitText}>Isumite</Text><Ionicons name="arrow-forward" size={18} color="white" /></>}
    </Pressable>
    </View>
    </View>
  </SubScreen>;
}

const CONFETTI = Array.from({ length: 16 }, (_, i) => ({
  angle: (i / 16) * Math.PI * 2 + (i % 2 ? 0.2 : 0),
  dist: 52 + (i % 3) * 14,
  size: 5 + (i % 3) * 2,
  round: i % 2 === 0,
  spin: (i % 2 ? 1 : -1) * (180 + i * 20),
  color: ["#021C84", "#5065AE", "#2E8B63", "#9BB1DA", "#E0A63A"][i % 5],
}));

const s = StyleSheet.create({
  confetti: { position: "absolute" },
  step: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 28 },
  stepText: { fontSize: 13, lineHeight: 19, fontWeight: "500", color: "#172033" },
  dot: { width: 20, height: 20, borderRadius: 10, borderWidth: 2, borderColor: "#DCE3EF", alignItems: "center", justifyContent: "center" },
  dotDone: { backgroundColor: "#2E8B63", borderColor: "#2E8B63" },
  dotActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  line: { width: 2, height: 14, marginLeft: 9, backgroundColor: "#DCE3EF" },
  wait: { alignItems: "center", paddingTop: 32, paddingBottom: 24 },
  clockWrap: { width: 110, height: 110, alignItems: "center", justifyContent: "center" },
  clockDone: { backgroundColor: "#EAF5EE", borderColor: "#CFE6D8" },
  clock: { width: 88, height: 88, borderRadius: 44, backgroundColor: "#EEF3FC", borderWidth: 1, borderColor: "#DCE5F7", alignItems: "center", justifyContent: "center" },
  waitTitle: { fontSize: 18, lineHeight: 26, fontWeight: "700", color: "#0B1B4D", marginTop: 18, letterSpacing: -0.3 },
  waitText: { fontSize: 13, lineHeight: 20, color: "#64748B", textAlign: "center", marginTop: 6, paddingHorizontal: 20 },
  summaryRow: { ...homeStyles.card, borderRadius: 16, flexDirection: "row", alignItems: "center", gap: 12, padding: 12 },
  pill: { paddingHorizontal: 10, minHeight: 24, borderRadius: 12, backgroundColor: "#FFF4E0", alignItems: "center", justifyContent: "center" },
  pillText: { fontSize: 11, lineHeight: 16, fontWeight: "600", color: "#9A6200" },
  thumb: { width: 56, height: 36, borderRadius: 6, backgroundColor: "#DCE5F7" },
  summaryLabel: { fontSize: 9, lineHeight: 13, letterSpacing: 0.8, color: "#94A3B8" },
  summaryValue: { fontSize: 14, lineHeight: 20, fontWeight: "700", letterSpacing: 0.4, color: "#0B1B4D" },
  card: { ...homeStyles.card, borderRadius: 16, padding: 16 },
  heading: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: 24, marginBottom: 14 },
  badge: { width: 22, height: 22, borderRadius: 11, backgroundColor: colors.residentTint, alignItems: "center", justifyContent: "center" },
  badgeDone: { backgroundColor: colors.primary },
  badgeText: { fontSize: 11, lineHeight: 16, fontWeight: "700", color: colors.primary },
  title: { fontSize: 13, lineHeight: 18, fontWeight: "700", color: "#52617A", letterSpacing: 0.4, textTransform: "uppercase" },
  hint: { fontSize: 11, lineHeight: 17, color: "#64748B", textAlign: "center" },
  preview: { width: "100%", aspectRatio: 1.586, borderRadius: 14, overflow: "hidden", backgroundColor: "#EEF3FC", borderWidth: 1, borderColor: "#DCE5F7" },
  frame: { flex: 1, alignItems: "center", justifyContent: "center", padding: 14, gap: 3 },
  scanIcon: { width: 52, height: 52, borderRadius: 26, backgroundColor: "#FFFFFF", borderWidth: 1, borderColor: "#C9D4EC", alignItems: "center", justifyContent: "center", marginBottom: 8 },
  frameTitle: { fontSize: 14, lineHeight: 20, fontWeight: "700", color: "#0B1B4D" },
  corner: { position: "absolute", width: 24, height: 24, borderColor: colors.primary },
  tl: { top: 12, left: 12, borderTopWidth: 3, borderLeftWidth: 3, borderTopLeftRadius: 6 },
  tr: { top: 12, right: 12, borderTopWidth: 3, borderRightWidth: 3, borderTopRightRadius: 6 },
  bl: { bottom: 12, left: 12, borderBottomWidth: 3, borderLeftWidth: 3, borderBottomLeftRadius: 6 },
  br: { bottom: 12, right: 12, borderBottomWidth: 3, borderRightWidth: 3, borderBottomRightRadius: 6 },
  image: { width: "100%", height: "100%" },
  actions: { flexDirection: "row", gap: 10, marginTop: 12 },
  action: { flex: 1, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 7, minHeight: 44, borderRadius: 12, paddingHorizontal: 10 },
  actionPrimary: { backgroundColor: colors.primary },
  actionSecondary: { backgroundColor: "#FFFFFF", borderWidth: 1, borderColor: "#C9D4EC" },
  actionPrimaryText: { fontSize: 13, lineHeight: 19, fontWeight: "600", color: "#FFFFFF" },
  actionSecondaryText: { fontSize: 13, lineHeight: 19, fontWeight: "600", color: colors.primary },
  disabled: { opacity: 0.55 },
  clear: { position: "absolute", top: 8, right: 8, width: 28, height: 28, borderRadius: 14, backgroundColor: "rgba(11,27,77,0.75)", alignItems: "center", justifyContent: "center" },
  page: { justifyContent: "space-between", gap: 20 },
  top: { gap: 12 },
  bottom: {},
  inputBox: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 12, borderRadius: 12, backgroundColor: "#FAFBFD", borderWidth: 1, borderColor: "#DCE3EF" },
  inputFocused: { borderColor: colors.primary, backgroundColor: "#FFFFFF" },
  input: { flex: 1, minWidth: 0, minHeight: 52, paddingVertical: 10, fontSize: 16, lineHeight: 23, fontWeight: "500", letterSpacing: 0.4, color: "#172033" },
  consent: { flexDirection: "row", alignItems: "center", gap: 10, minHeight: 60, marginBottom: 12, paddingHorizontal: 16, paddingVertical: 10, borderRadius: 14, borderWidth: 1, borderColor: "#DFE5EF", backgroundColor: "#FFFFFF" },
  consentOn: { borderColor: colors.primary, backgroundColor: "#F4F7FD" },
  erase: { width: 28, height: 28, alignItems: "center", justifyContent: "center" },
  consentText: { flex: 1, fontSize: 12, lineHeight: 19, color: "#52617A" },
  submit: { minHeight: 50, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 10, borderRadius: 14, backgroundColor: colors.primary, paddingHorizontal: 16 },
  submitDisabled: { opacity: 0.45 },
  submitText: { fontSize: 14, lineHeight: 21, fontWeight: "600", color: "#FFFFFF" },
});
