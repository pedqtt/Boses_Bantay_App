import { liveDataCache } from "@/lib/live-data-cache";
import { useFocusEffect } from "expo-router";
import { useNavbarScroll } from "@/lib/navbar-scroll";
import { Text, TextInput } from "@/components/AppText";
import { Children, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Animated, View, Pressable, ActivityIndicator, StyleSheet } from "react-native";
import { useAuth } from "@/lib/auth-context";
import { ReportNotifications } from "@/components/reports/ReportNotifications";
import { BlueHeaderScreen } from "@/components/BlueHeaderScreen";
import { homeStyles } from "@/components/home/homeStyles";
import { Ionicons } from "@/components/AppIcon";
import { supabase, isSupabaseConfigured } from "@/lib/supabase";
import { DirectoryContactCard, PrimaryDirectoryHotline, type DirectoryContact } from "@/components/directory/DirectoryContactCard";
import { colors } from "@/lib/theme";

// Existing fixed hotline; published barangay contacts remain separate below.
const QC_HELPLINE: DirectoryContact = { id: "qc-helpline-122", name: "Quezon City Emergency Hotline", role: "", phone: "122", urgent: true };
type Filter = "all" | "emergency" | "services";
const TRACK_PADDING = 3;
export default function DirectoryScreen() {
  const navbarScroll = useNavbarScroll();
  const [contacts, setContacts] = useState<DirectoryContact[]>(() => liveDataCache.directory ?? []);
  const [loading, setLoading] = useState(liveDataCache.directory === null);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const requestId = useRef(0);
  const hasLoaded = useRef(liveDataCache.directory !== null);
  const fetchContacts = useCallback(async (refresh = false) => {
    const request = ++requestId.current;
    setLoading(!hasLoaded.current);
    setRefreshing(refresh);
    setLoadError(null);
    try {
      if (!isSupabaseConfigured || !supabase) throw Error("Hindi pa naka-configure ang directory. Pakikontak ang admin.");
      // This read-only view exposes published contacts to resident app users,
      // without granting the mobile client access to draft directory records.
      const { data, error } = await supabase.from("resident_emergency_contacts").select("*").order("contact_id", { ascending: true });
      if (error) throw error;
      if (request !== requestId.current) return;
      const nextContacts = (data ?? []).map(contact => ({ id: String(contact.contact_id), name: String(contact.agency_name || contact.name || "Contact"),
        role: String(contact.contact_person || contact.role || ""), phone: String(contact.phone_number || contact.phone || ""),
        urgent: String(contact.category).toLowerCase() === "emergency" || contact.urgent === true }));
      liveDataCache.directory = nextContacts;
      setContacts(nextContacts);
    } catch (error) {
      if (request !== requestId.current) return;
      console.warn("[directory] load failed", error);
      setLoadError("Hindi ma-update ang directory. Pakisuri ang internet at subukan muli.");
    } finally { if (request === requestId.current) { hasLoaded.current = true; setLoading(false); setRefreshing(false); } }
  }, []);
  useFocusEffect(useCallback(() => {
    if (!hasLoaded.current || !liveDataCache.directory?.length) void fetchContacts();
    if (!supabase) return () => { requestId.current++; };
    const channel = supabase.channel("directory-contacts-live").on("postgres_changes", { event: "*", schema: "public", table: "emergency_contacts" }, () => { void fetchContacts(); }).subscribe();
    return () => { requestId.current++; void supabase.removeChannel(channel); };
  }, [fetchContacts]));
  const [searching, setSearching] = useState(false);
  // The thumb of the filter bar glides to the chosen category.
  const [trackWidth, setTrackWidth] = useState(0);
  const thumb = useRef(new Animated.Value(0)).current;
  // The bell reads the notifications Home has already loaded.
  const { profile } = useAuth();
  const owner = profile?.id ?? "";
  const account = liveDataCache.accounts.get(owner);
  const categories: { id: Filter; label: string }[] = [
    { id: "all", label: "Lahat" }, { id: "emergency", label: "Emergency" }, { id: "services", label: "Serbisyo" },
  ];
  const segmentWidth = Math.max(0, (trackWidth - 2 * TRACK_PADDING) / categories.length);
  const selected = categories.findIndex(category => category.id === filter);
  useEffect(() => {
    Animated.spring(thumb, { toValue: selected, useNativeDriver: true, speed: 18, bounciness: 4 }).start();
  }, [selected, thumb]);
  const filtered = useMemo(() => {
    const text = query.trim().toLowerCase();
    const digits = text.replace(/[^0-9+]/g, "");
    return contacts.filter(contact => (filter === "all" || filter === "emergency" && contact.urgent || filter === "services" && !contact.urgent) &&
      (!text || `${contact.name} ${contact.role} ${contact.phone}`.toLowerCase().includes(text) || Boolean(digits && /^[+0-9\s().-]+$/.test(text) && contact.phone.replace(/[^0-9+]/g, "").includes(digits))));
  }, [contacts, query, filter]);
  const urgent = filtered.filter(contact => contact.urgent);
  const routine = filtered.filter(contact => !contact.urgent);
  return <ReportNotifications owner={owner} reports={account?.reports ?? []} notices={account?.notices ?? []} loading={false} error="" partial={false} refresh={() => {}}>{({ bell }) => <BlueHeaderScreen title="Directory" bell={bell}
    refreshing={refreshing} onRefresh={() => { void fetchContacts(true); }} onScroll={navbarScroll.onScroll} onScrollBeginDrag={navbarScroll.onScrollBeginDrag} bottomPadding={navbarScroll.bottomPadding}>
        <View style={[st.search, searching && st.searchOn]}>
          <Ionicons name="search-outline" size={18} color={searching ? colors.primary : "#64748B"} />
          <TextInput accessibilityLabel="Hanapin ang contact o serbisyo" value={query} onChangeText={setQuery} placeholder="Maghanap ng pangalan o numero" placeholderTextColor={colors.outline} returnKeyType="search" autoCorrect={false} onFocus={() => setSearching(true)} onBlur={() => setSearching(false)} style={st.input} />
          {query ? <Pressable accessibilityRole="button" accessibilityLabel="Burahin ang paghahanap" onPress={() => setQuery("")} style={st.clear}><Ionicons name="close-circle" size={18} color={colors.outline} /></Pressable> : null}
        </View>
        <View style={st.filters} onLayout={event => setTrackWidth(event.nativeEvent.layout.width)}>
          {segmentWidth > 0 && <Animated.View pointerEvents="none" style={[st.thumb, { width: segmentWidth, transform: [{ translateX: Animated.multiply(thumb, segmentWidth) }] }]} />}
          {categories.map(category => <Pressable key={category.id} accessibilityRole="button" accessibilityState={{ selected: filter === category.id }} onPress={() => setFilter(category.id)} style={st.filter}><Text style={[st.filterText, filter === category.id && st.filterTextOn]}>{category.label}</Text></Pressable>)}
        </View>
        <PrimaryDirectoryHotline contact={QC_HELPLINE} />
        {loadError && <View style={st.panel}><Text accessibilityRole="alert" style={st.panelText}>{loadError}</Text>{contacts.length > 0 && <Text style={st.panelNote}>Ang huling na-load na contacts ang ipinapakita.</Text>}<Pressable accessibilityRole="button" onPress={() => { void fetchContacts(true); }} style={st.panelButton}><Text style={homeStyles.linkText}>Subukan muli</Text></Pressable></View>}
        {loading ? <View style={st.loading}><ActivityIndicator color={colors.primary} /><Text style={st.panelNote}>Kinukuha ang directory...</Text></View> : !filtered.length && !loadError ? <View style={st.panel}><Text style={st.panelTitle}>{contacts.length ? "Walang tumugmang contact" : "Wala pang nakatalang contact"}</Text><Text style={st.panelText}>{contacts.length ? "Subukan ang ibang keyword o ipakita lahat ng contact." : "Dito lalabas ang mga contact na inilathala ng barangay."}</Text>{contacts.length > 0 && <Pressable accessibilityRole="button" onPress={() => { setQuery(""); setFilter("all"); }} style={st.panelButton}><Text style={homeStyles.linkText}>Ipakita lahat</Text></Pressable>}</View> : <View>
          {urgent.length > 0 && <ContactSection title="Emergency" count={urgent.length}>{urgent.map(contact => <DirectoryContactCard key={contact.id} contact={contact} />)}</ContactSection>}
          {routine.length > 0 && <ContactSection title="Serbisyo ng barangay" count={routine.length}>{routine.map(contact => <DirectoryContactCard key={contact.id} contact={contact} />)}</ContactSection>}
        </View>}
  </BlueHeaderScreen>}</ReportNotifications>;
}
function ContactSection({ title, count, children }: { title: string; count: number; children: import("react").ReactNode }) {
  return <View style={st.section}>
    {/* Same hairline that separates the sections on Home */}
    <View style={st.rule} />
    <View style={st.heading}>
      <Text accessibilityRole="header" style={[homeStyles.sectionTitle, { flex: 1 }]}>{title}</Text>
      {/* Same pill as Home's "Tingnan lahat"; it only shows the count, so it is not a button */}
      <View style={st.countPill}><Text style={st.countText}>{count} contact{count === 1 ? "" : "s"}</Text></View>
    </View>
    {/* One card per section with hairline dividers, like the reports list on Home */}
    <View style={st.group}>{Children.map(children, (child, index) => <View style={index > 0 && homeStyles.divider}>{child}</View>)}</View>
  </View>;
}
const st = StyleSheet.create({
  // Flat until in use, then outlined in navy.
  search: { flexDirection: "row", alignItems: "center", minHeight: 46, paddingLeft: 14, paddingRight: 2, borderRadius: 14, borderWidth: 1.5, borderColor: "#E3E8F2", backgroundColor: "#FFFFFF" },
  searchOn: { borderColor: "#021C84" },
  clear: { padding: 10 },
  input: { flex: 1, fontSize: 14, color: colors.onSurface, paddingHorizontal: 10, paddingVertical: 8 },
  filters: { flexDirection: "row", marginTop: 10, marginBottom: 14, padding: TRACK_PADDING, borderRadius: 14, backgroundColor: "#ECEFF6" },
  thumb: { position: "absolute", top: TRACK_PADDING, bottom: TRACK_PADDING, left: TRACK_PADDING, borderRadius: 11, backgroundColor: "#FFFFFF", borderWidth: 1, borderColor: "#DDE3EF" },
  filter: { flex: 1, minHeight: 34, alignItems: "center", justifyContent: "center" },
  filterText: { fontSize: 13, lineHeight: 18, fontWeight: "500", color: "#64748B" },
  filterTextOn: { fontWeight: "700", color: "#021C84" },
  section: { marginBottom: 20 },
  rule: { height: StyleSheet.hairlineWidth, backgroundColor: "#D9E0EC", marginBottom: 20 },
  heading: { ...homeStyles.sectionHeading, marginBottom: 8, minHeight: 0 },
  countPill: { ...homeStyles.link, minHeight: 26, paddingLeft: 10, paddingRight: 10, borderRadius: 13 },
  countText: { ...homeStyles.linkText, fontSize: 12, lineHeight: 16 },
  group: { ...homeStyles.card, borderRadius: 16, overflow: "hidden" },
  panel: { ...homeStyles.card, alignItems: "center", gap: 8, padding: 24, marginBottom: 20 },
  panelTitle: { fontSize: 16, lineHeight: 22, fontWeight: "600", color: "#172033", textAlign: "center" },
  panelText: { fontSize: 13, lineHeight: 21, color: "#64748B", textAlign: "center" },
  panelNote: { fontSize: 12, lineHeight: 18, color: "#64748B", textAlign: "center" },
  panelButton: { ...homeStyles.link, marginTop: 6, paddingHorizontal: 16 },
  loading: { alignItems: "center", gap: 10, paddingVertical: 36 },
});
