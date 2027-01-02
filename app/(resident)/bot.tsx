import { Text, TextInput } from "@/components/AppText";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { View, Pressable, StyleSheet, ScrollView, Keyboard, type ScrollViewInstance, AccessibilityInfo, Animated as RNAnimated } from "react-native";
import Animated, {
  useSharedValue,
  useAnimatedStyle,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
  Easing,
  useReducedMotion,
} from "react-native-reanimated";
import { KeyboardChatScrollView, KeyboardStickyView } from "react-native-keyboard-controller";
import { SafeAreaView, useSafeAreaInsets } from "react-native-safe-area-context";
import { router, useFocusEffect, useNavigation } from "expo-router";
import { Ionicons } from "@/components/AppIcon";
import { type StarterCard, sendBotMessage, createBotSession, openBotSession, CHAT_CATEGORIES, CHAT_GREETING, CHAT_CHOICE_LABELS, findCorrections, rateAnswer, type Rating, type ChatMessage, type Correction } from "@/lib/api/chat";
import { ScreenBackground } from "@/components/ScreenBackground";
import { colors } from "@/lib/theme";
import { ChatResponse } from "@/components/chat/ChatResponse";
import { ChoiceRow } from "@/components/chat/ChoiceRow";
import { CorrectionNotice } from "@/components/chat/CorrectionNotice";
import { afterTyped, beforeSend, noCard, openCard, type CardContext } from "@/lib/chat/cardContext";
import { cardsInMemory, loadCachedCards, saveCachedCards } from "@/lib/api/cardCache";
import { forgetFeeAnswer, loadFeeAnswers, rememberFeeAnswer } from "@/lib/api/feeAnswers";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import { allQuestionRows, answerForDisplay, freshQuestionRows, similarQuestion, unwrapExcerpt } from "@/lib/chat/citation-presentation";



// One look for the whole screen. Values are the ones the resident Home page uses (app/(resident)/home.tsx, components/home/homeStyles.ts).
//  - Everything is a plain pale blue fill with no border, radius 16: the choice rows (they carry an arrow), your own bubble, the source card, the Dislike panel.
//  - The only outline is on the message box, because that is where you type (it turns blue when focused). The main button is filled blue.
//  - Text: 12 small notes, 14 rows and buttons, 16 answers, 17 headings, 24 greeting. Regular weight; 600 for headings, buttons and emphasis.
//  - Space: 4, 8, 12, 16, 20 (the side margin) and 24.
//  - Disabled 40% visible, older choices 65%.
/** The one entrance of the whole screen: a calm fade with a small rise (8), 240 ms, slowing at the end. The opening page, your messages,
 *  the bot's replies and the thinking dots all use it, so everything arrives the same way. Not used when the phone asks for reduced motion. */
const APPEAR = (values: { targetHeight: number }) => {
  "worklet";
  void values;
  const config = { duration: 240, easing: Easing.out(Easing.cubic) };
  return {
    initialValues: { opacity: 0, transform: [{ translateY: 8 }] },
    animations: { opacity: withTiming(1, config), transform: [{ translateY: withTiming(0, config) }] },
  };
};

/** The bot keeps only the last 10 questions of a chat as context. After the 10th answer the chat suggests, once and without a number,
 *  starting a new one for clearer answers. Nothing is blocked: the resident can keep going. */
const MAX_QUESTIONS = 10;
const CHAT_FULL = { tagalog: "Para po sa mas malinaw na sagot, magsimula po ng bagong chat.", english: "For clearer answers, please start a new chat." };

const BOT_COLORS = { surface: colors.residentBackground };
const T = { ink: "#0B1B4D", muted: "#64748B", faint: "#8593AD", blue: "#1650B0", border: "#DFE5EF", pale: "#EEF2FA", white: "#FFFFFF", radius: 16 };

/** The one button of the screen. Filled blue for the main action, white with a soft border for the other. */
function PillButton({ label, onPress, main, disabled }: { label: string; onPress: () => void; main?: boolean; disabled?: boolean }) {
  const [pressed, setPressed] = useState(false);
  return (
    <Pressable onPress={onPress} disabled={disabled} accessibilityRole="button" accessibilityLabel={label}
      onPressIn={() => setPressed(true)} onPressOut={() => setPressed(false)} android_ripple={{ color: "transparent" }}
      style={{ minHeight: 40, paddingHorizontal: 18, borderRadius: 20, alignItems: "center", justifyContent: "center", borderWidth: 1,
        borderColor: main ? T.blue : "transparent", backgroundColor: main ? T.blue : pressed ? "#E3E9F7" : T.pale, opacity: disabled ? 0.4 : main && pressed ? 0.85 : 1 }}>
      <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "600", color: main ? T.white : T.blue }}>{label}</Text>
    </Pressable>
  );
}

/** The bot's "working" mark, like Claude's: one soft blue dot that breathes. It shows while the bot searches and again, smaller,
 *  under the text while it writes. Static when the phone asks for reduced motion. */
function PulseDot({ size = 10 }: { size?: number }) {
  const reduce = useReducedMotion();
  const level = useSharedValue(1);
  useEffect(() => {
    if (reduce) return;
    level.value = withRepeat(withSequence(withTiming(0.35, { duration: 700, easing: Easing.inOut(Easing.quad) }), withTiming(1, { duration: 700, easing: Easing.inOut(Easing.quad) })), -1);
  }, [reduce]);
  const style = useAnimatedStyle(() => ({ opacity: level.value, transform: [{ scale: 0.8 + 0.2 * level.value }] }));
  return <Animated.View style={[{ width: size, height: size, borderRadius: size / 2, backgroundColor: T.blue }, style]} />;
}

/** Send button as its own component so it can own a tiny press-scale
 *  spring (Reanimated) - a purely tactile touch, not just an opacity
 *  fade, so sending a message has a little physical "give" to it. */
function SendButton({
  onPress,
  disabled,
}: {
  onPress: () => void;
  disabled: boolean;
}) {
  const scale = useSharedValue(1);
  const style = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));

  return (
    <Animated.View style={style}>
      <Pressable
        onPress={onPress}
        onPressIn={() => {
          scale.value = withTiming(0.88, { duration: 90 });
        }}
        onPressOut={() => {
          scale.value = withTiming(1, { duration: 150, easing: Easing.out(Easing.back(1.5)) });
        }}
        disabled={disabled} hitSlop={4}
        accessibilityRole="button"
        accessibilityLabel="Ipadala ang tanong"
        style={{ width: 36, height: 36, borderRadius: 18, alignItems: "center", justifyContent: "center", backgroundColor: disabled ? T.border : T.blue }}
      >
        <Ionicons name="arrow-up" size={18} color={disabled ? T.faint : T.white} />
      </Pressable>
    </Animated.View>
  );
}

/** Opening screen, in the manner of current chat apps: one short greeting with the starter questions right under it, as quiet rows. */
function ChatEmptyState({ height, starters, cards, waiting, onPickStarter, onPickCard }: { height: number; starters: string[]; cards: StarterCard[]; waiting: boolean; onPickStarter: (question: string) => void; onPickCard: (card: StarterCard) => void }) {
  // The spacing is a share of the free height, so the page keeps the same balance on every phone (drawn at 360 x 780: the list
  // 104 above the message box, the greeting 72 above the list). Minimums keep it tidy on small screens; if the content is taller
  // than the space (small phone, large system text, keyboard open) the page scrolls instead of overlapping.
  const reduce = useReducedMotion();
  const fade = useSharedValue(reduce ? 1 : 0);
  const measured = height > 0;
  useEffect(() => { if (measured && !reduce) fade.value = withTiming(1, { duration: 260, easing: Easing.out(Easing.quad) }); }, [reduce, measured]);
  const fadeStyle = useAnimatedStyle(() => ({ opacity: fade.value }));
  const bottomGap = Math.round(Math.min(120, Math.max(24, height * 0.174)));
  const midGap = Math.round(Math.min(90, Math.max(24, height * 0.12)));
  return (
    <Animated.View style={[fadeStyle, { width: "100%", maxWidth: 560, alignSelf: "center", flexGrow: 1, justifyContent: "flex-end", paddingBottom: bottomGap }]}>
      <View style={{ alignItems: "center", paddingTop: 16, paddingBottom: midGap }}>
        <View style={{ width: 48, height: 48, borderRadius: 24, backgroundColor: T.pale, alignItems: "center", justifyContent: "center", marginBottom: 18 }}>
          <Ionicons name="chatbubble-ellipses-outline" size={24} color={T.blue} />
        </View>
        <Text style={{ fontSize: 24, lineHeight: 31, fontWeight: "600", letterSpacing: -0.4, color: T.ink, textAlign: "center" }}>{CHAT_GREETING}</Text>
      </View>

      {cards.length > 0 ? (
        <View>
          <Text accessibilityRole="header" style={{ fontSize: 17, lineHeight: 24, fontWeight: "600", letterSpacing: -0.3, color: T.ink, marginBottom: 12 }}>Mga puwedeng itanong</Text>
          <View style={{ gap: 8 }}>
            {cards.map((card) => <ChoiceRow key={card.id} text={card.title} onPress={() => onPickCard(card)} />)}
          </View>
        </View>
      ) : starters.length > 0 ? (
        <View>
          <Text accessibilityRole="header" style={{ fontSize: 17, lineHeight: 24, fontWeight: "600", letterSpacing: -0.3, color: T.ink, marginBottom: 12 }}>Mga puwedeng itanong</Text>
          <View style={{ gap: 8 }}>
            {starters.map((question) => <ChoiceRow key={question} text={question} onPress={() => onPickStarter(question)} />)}
          </View>
        </View>
      ) : waiting ? (
        <View accessibilityLabel="Kinukuha ang mga puwedeng itanong" accessibilityState={{ busy: true }}>
          <View style={{ height: 20, width: 190, borderRadius: 6, backgroundColor: T.pale, marginBottom: 12 }} />
          <View style={{ gap: 8 }}>
            {[0, 1, 2].map((n) => <View key={n} style={{ height: 50, borderRadius: T.radius, backgroundColor: T.pale }} />)}
          </View>
        </View>
      ) : null}
    </Animated.View>
  );
}

function suggestionHeading(message: ChatMessage): string {
  const suggestions = message.suggestions ?? [];
  const step = message.currentStep ?? (message.status === "menu"
    ? suggestions.length === CHAT_CATEGORIES.length ? "categories" : suggestions.length === 5 ? "detail" : "topics"
    : "answer");
  const key = step === "categories" ? "categories" : step === "topics" ? "topics" : step === "detail" ? "details" : "related";
  return CHAT_CHOICE_LABELS[key][message.language ?? "taglish"];
}


// Why a Dislike. The same keys as in the bot and the database.
const REASONS = [["wrong", "Wrong information", "Mali ang info"], ["incomplete", "Missing details", "May kulang"], ["off_topic", "Not what I asked", "Iba ang sagot"],
  ["unclear", "Hard to understand", "Mahirap intindihin"], ["outdated", "Out of date", "Luma na"], ["tagalog", "Poor Tagalog", "Mali ang Tagalog"], ["other", "Something else", "Iba pa"]] as const;

/** Like or Dislike for one answer, with an optional reason for a Dislike. Pressing it again takes it back. */
function Rate({ message, sessionId }: { message: ChatMessage; sessionId: string | null }) {
  const [rating, setRating] = useState<Rating>(null);
  const [reason, setReason] = useState<string>();
  const [asking, setAsking] = useState(false); // the reasons are open; nothing is sent until Send
  const [state, setState] = useState<"ready" | "sending" | "failed">("ready");
  const english = message.language === "english";
  const pop = useRef(new RNAnimated.Value(1)).current; // the thumb of a Like grows and settles once
  async function cheer() {
    if (await AccessibilityInfo.isReduceMotionEnabled()) return;
    pop.setValue(0.6);
    RNAnimated.spring(pop, { toValue: 1, friction: 3, tension: 160, useNativeDriver: true }).start();
  }
  async function send(next: Rating, why?: string) {
    if (!sessionId || !message.rateId) return;
    setState("sending");
    try { await rateAnswer(sessionId, message.rateId, next, why); setRating(next); setReason(why); setAsking(false); setState("ready"); }
    catch { setState("failed"); }
  }
  const chip = (label: string, on: boolean, press: () => void, icon?: "thumbs-up" | "thumbs-down") => icon ? (
    <Pressable key={label} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ selected: on }} disabled={state === "sending"} onPress={press} hitSlop={6}
      style={{ width: 36, height: 36, borderRadius: 18, alignItems: "center", justifyContent: "center", backgroundColor: on ? T.pale : "transparent", opacity: state === "sending" ? 0.5 : 1 }}>
      <RNAnimated.View style={icon === "thumbs-up" ? { transform: [{ scale: pop }] } : undefined}><Ionicons name={on ? icon : `${icon}-outline`} size={17} color={on ? T.blue : T.faint} /></RNAnimated.View>
    </Pressable>
  ) : null;
  return (
    <View style={{ gap: 8, marginTop: 6 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 2, marginLeft: -8 }}>
        {chip(english ? "Helpful" : "Nakatulong", rating === "up", () => { setReason(undefined); if (rating !== "up") cheer(); send(rating === "up" ? null : "up"); }, "thumbs-up")}
        {chip(english ? "Not helpful" : "Hindi nakatulong", rating === "down" || asking, () => { if (rating === "down") { setReason(undefined); send(null); } else setAsking(!asking); }, "thumbs-down")}
      </View>
      {asking ? (
        <View style={{ gap: 8, padding: 16, borderRadius: T.radius, backgroundColor: T.pale }}>
          <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between", gap: 4 }}>
            <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "600", color: T.ink }}>{english ? "What was wrong?" : "Ano ang mali?"}</Text>
            <Text style={{ fontSize: 12, lineHeight: 20, color: T.muted }}>{english ? "Optional. Pick one." : "Optional. Pumili ng isa."}</Text>
          </View>
          {REASONS.map(([key, en, tl]) => (
            <Pressable key={key} accessibilityRole="radio" accessibilityState={{ selected: reason === key }} disabled={state === "sending"} onPress={() => setReason(reason === key ? undefined : key)}
              style={{ flexDirection: "row", alignItems: "center", gap: 12, minHeight: 44, paddingHorizontal: 16, borderRadius: T.radius, borderWidth: 1, borderColor: reason === key ? T.blue : "transparent", backgroundColor: T.white, opacity: state === "sending" ? 0.4 : 1 }}>
              <Text style={{ flex: 1, fontSize: 14, lineHeight: 20, color: T.ink }}>{english ? en : tl}</Text>
              {reason === key ? <Ionicons name="checkmark" size={16} color={T.blue} /> : null}
            </Pressable>
          ))}
          <View style={{ flexDirection: "row", justifyContent: "flex-end", alignItems: "center", gap: 8, marginTop: 4 }}>
            <PillButton label="Cancel" onPress={() => { setAsking(false); setReason(undefined); }} />
            <PillButton main label={state === "sending" ? (english ? "Sending" : "Ipinapadala") : english ? "Send report" : "Ipadala"} disabled={state === "sending"} onPress={() => send("down", reason)} />
          </View>
        </View>
      ) : null}
      {!asking && rating ? (
        <Text style={{ fontSize: 12, lineHeight: 18, color: T.muted }} accessibilityLiveRegion="polite">{rating === "up" ? (english ? "Thank you." : "Salamat po.") : english ? "Report sent to the barangay. Thank you." : "Naipadala na po. Salamat!"}</Text>
      ) : null}
      {state === "failed" ? <Text style={{ fontSize: 12, lineHeight: 18, color: T.muted }} accessibilityLiveRegion="polite">{english ? "Not sent. Please try again." : "Hindi naipadala. Subukan ulit po."}</Text> : null}
    </View>
  );
}

/** The Barangay Bot chat: a blue top bar, the opening choices, then the conversation with the composer below. */
export default function BotScreen() {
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

  function goBack() {
    if (router.canGoBack()) {
      router.back();
    } else {
      router.replace("/(resident)/home");
    }
  }

  const [messages, setMessages] = useState<ChatMessage[]>([
    { id: "welcome", from: "bot", text: CHAT_GREETING },
  ]);
  const sessionRef = useRef<string | null>(null);
  const [starters, setStarters] = useState<string[]>([]);
  const [cards, setCards] = useState<StarterCard[]>(() => cardsInMemory());
  const [waiting, setWaiting] = useState(true); // the first fetch of the opening questions is still running
  const requestBusyRef = useRef(false);
  const generationRef = useRef(0);
  const [input, setInput] = useState("");
  const [composerFocused, setComposerFocused] = useState(false);
  const [sending, setSending] = useState(false);
  const [streamingId, setStreamingId] = useState<string | null>(null);
  const [streamingText, setStreamingText] = useState("");
  const scrollRef = useRef<ScrollViewInstance>(null);
  const userY = useRef<Record<string, number>>({}); // where each of the resident's messages starts, so a new question can move up near the top
  const [viewport, setViewport] = useState(0); // 0 until the list is measured, so the opening page is not drawn at a guessed size and then moved
  const cardRef = useRef<CardContext>(noCard); // the document the resident opened and what may still be done with it (lib/chat/cardContext.ts)
  const mountedRef = useRef(true);
  useEffect(() => { mountedRef.current = true; return () => { mountedRef.current = false; generationRef.current += 1; }; }, []);

  // Open the chat session early so the empty screen can suggest real questions from the published documents.
  // Any failure is silent: the built-in category list stays as the fallback.
  function loadStarters() {
    const generation = generationRef.current;
    setStarters([]);
    if (sessionRef.current) { setWaiting(false); return; }
    setWaiting(true);
    openBotSession().then(({ sessionId, starters: items, cards: found }) => {
      if (!mountedRef.current || generation !== generationRef.current || sessionRef.current) return;
      sessionRef.current = sessionId;
      setStarters(items);
      setCards(found);
      setWaiting(false);
      saveCachedCards(found);
    }).catch(() => { if (mountedRef.current && generation === generationRef.current) setWaiting(false); });
  }
  useEffect(() => { loadStarters(); loadCachedCards().then((kept) => { if (mountedRef.current && kept.length) setCards((now) => now.length ? now : kept); }); }, []);

  // Answers with a fee are remembered on this phone. When the chat opens, ask if the barangay corrected any of them.
  // Any failure is silent, and the next visit asks again.
  const userRef = useRef<string | null>(null);
  const [corrections, setCorrections] = useState<Correction[]>([]);
  async function currentUser() {
    if (!userRef.current && isSupabaseConfigured) userRef.current = (await supabase.auth.getSession()).data.session?.user.id ?? null;
    return userRef.current;
  }
  async function loadCorrections() {
    try {
      const user = await currentUser();
      if (!user) return;
      const found = await findCorrections(await loadFeeAnswers(user));
      if (mountedRef.current) setCorrections(found);
    } catch { /* not shown this time */ }
  }
  useEffect(() => { loadCorrections(); }, []);
  function remember(reply: ChatMessage) {
    if (reply.about) currentUser().then((user) => { if (user) return rememberFeeAnswer(user, reply.about!); }).catch(() => {});
  }
  // A finished correction is forgotten once it was read. One that is still being checked comes back, so the result is shown too.
  function closeCorrection(item: Correction) {
    setCorrections((previous) => previous.filter((other) => other !== item));
    if (item.state !== "checking") currentUser().then((user) => { if (user) return forgetFeeAnswer(user, item.answer); }).catch(() => {});
  }

  // REDESIGNED — every earlier version of this (three of them: a fixed
  // insets formula, then a measure-on-show correction, then a measure-and-
  // guard version) was hand-rolled on top of RN's plain `Keyboard` module,
  // which only reports "shown"/"hidden" after the fact, off the JS bridge,
  // with no reliable signal for exactly where the keyboard is *during* its
  // open/close animation. Every fix was patching a different symptom of
  // that same root gap: overshoot when measured too early, drift when
  // measured against a still-animating previous state, bounce when a
  // measurement retriggered itself. There was no version of "measure once,
  // after a guessed delay" that could be exactly right on every device.
  //
  // `react-native-keyboard-controller` closes that gap instead of working
  // around it: `useKeyboardHandler`'s `onMove` fires on the UI thread, in
  // sync with the keyboard's own native animation, once per frame, with
  // its real current height at that exact instant - not a JS-bridge event
  // fired after the fact. `keyboardHeight` below is driven directly by
  // that, so the spacer's height *is* the keyboard's height, continuously,
  // for the entire open/close motion - not a single guessed correction
  // applied after the show event. This is what Expo's own current keyboard
  // handling guide recommends for exactly this shape of screen (a message
  // list with a fixed input below it): a trailing animated spacer whose
  // height tracks the keyboard frame-by-frame.
  //
  // Needs `<KeyboardProvider>` at the app root (app/_layout.tsx) and, since
  // this is a native module, a rebuild to actually run - won't work in a
  // stock Expo Go session, same as expo-media-library/react-native-view-
  // shot from SubmittedScreen's gallery-save feature already required.
  // The list and the message box follow the keyboard with react-native-keyboard-controller: the box is a KeyboardStickyView
  // (moves with the keyboard, frame by frame, on the UI thread) and the list is a KeyboardChatScrollView (lifts its content by the same amount).

  const appear = useReducedMotion() ? undefined : APPEAR;
  const [answered, setAnswered] = useState(0); // answers received in this chat, counted toward MAX_QUESTIONS
  const followRef = useRef(false); // the chat follows the newest text while the bot works
  const nearEnd = useRef(true);
  const streamingSeen = useRef(false);
  const pump = useRef<{ text: string; shown: number; timer: ReturnType<typeof setInterval> | null }>({ text: "", shown: 0, timer: null });
  const stopPump = () => { if (pump.current.timer) clearInterval(pump.current.timer); pump.current = { text: "", shown: 0, timer: null }; };
  useEffect(() => () => { if (pump.current.timer) clearInterval(pump.current.timer); }, []);
  /** Text that arrives in bursts is shown at an even pace: a little every 30 ms, faster when it falls behind. */
  const pushStreamText = (piece: string) => {
    const state = pump.current;
    state.text += piece;
    if (state.timer) return;
    state.timer = setInterval(() => {
      const now = pump.current;
      const behind = now.text.length - now.shown;
      if (behind <= 0) { if (now.timer) { clearInterval(now.timer); now.timer = null; } return; }
      now.shown += Math.max(2, Math.ceil(behind / 8));
      setStreamingText(now.text.slice(0, now.shown));
    }, 30);
  };
  const streamedIds = useRef(new Set<string>()); // replies that already appeared while streaming must not animate in a second time
  // When many residents ask at once the answer takes longer: after a few seconds the waiting line says so, calmly.
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (!sending) return;
    const timer = setTimeout(() => setSlow(true), 6000);
    return () => clearTimeout(timer);
  }, [sending]);
  const busy = sending || streamingId !== null;
  const askedTexts = new Set(messages.filter((item) => item.from === "user").map((item) => item.text));
  const lastId = messages[messages.length - 1]?.id;
  /** The offered questions that the answer does not already show as tappable rows of its own text. */
  // One set of suggestions per answer, and none twice in a chat. `seenFor` is what was already asked or offered before a message
  // (the document menu shown when a document is opened is not counted: it is the way into that document).
  const seenFor = useMemo(() => {
    const out = new Map<string, string[]>();
    let seen: string[] = [];
    for (const item of messages) {
      out.set(item.id, seen);
      if (item.from === "user") seen = [...seen, item.text];
      else if (item.status !== "choices") seen = [...seen, ...(item.suggestions ?? []), ...allQuestionRows(answerForDisplay(item.text, item.citations ?? []))];
    }
    return out;
  }, [messages]);
  const leftoverCache = useRef(new WeakMap<ChatMessage, string[]>()); // a message never changes, so it is read once, not on every update
  const leftover = (message: ChatMessage) => {
    const kept = leftoverCache.current.get(message);
    if (kept) return kept;
    const seen = seenFor.get(message.id) ?? [];
    const menu = message.status === "choices";
    const text = answerForDisplay(message.text, message.citations ?? []);
    const writtenRows = freshQuestionRows(text, menu ? [] : seen);
    // If the answer shows its own list of questions, that is the one set. Otherwise the bot's offered questions follow it.
    const found = writtenRows.length ? [] : (message.suggestions ?? []).filter((question) => menu || !seen.some((old) => similarQuestion(old, question)));
    leftoverCache.current.set(message, found);
    return found;
  };
  // Only the seeded welcome bubble exists and nothing's in flight - show
  // the hero instead of a one-line transcript.
  const isEmpty = messages.length === 1 && !busy;

  function handleNewChat() {
    Keyboard.dismiss();
    cardRef.current = noCard;
    setComposerFocused(false);
    generationRef.current += 1;
    sessionRef.current = null;
    requestBusyRef.current = false;
    stopPump();
    setAnswered(0);
    loadStarters();
    setMessages([
      { id: "welcome", from: "bot", text: CHAT_GREETING },
    ]);
    setInput("");
    setSending(false);
    setStreamingId(null);
    setStreamingText("");
  }

  // Reveals `message.text` a few characters at a time via recursive
  // setTimeout (easier to pace variably than setInterval), auto-scrolling
  // each tick, then commits the full message to `messages` once done.
  // `mountedRef` guards against setState after the screen unmounts mid-reveal.
  function streamInMessage(message: ChatMessage, closingMessage?: ChatMessage) {
    const generation = generationRef.current;
    setStreamingId(message.id);
    setStreamingText("");
    const full = unwrapExcerpt(answerForDisplay(message.text, message.citations ?? []));
    const chunk = Math.max(1, Math.round(full.length / 40));
    let shown = 0;

    const tick = () => {
      if (!mountedRef.current || generation !== generationRef.current) return;
      shown = Math.min(full.length, shown + chunk);
      setStreamingText(full.slice(0, shown));
      if (shown < full.length) {
        setTimeout(tick, 8);
      } else {
        streamedIds.current.add(message.id);
        setMessages((prev) => closingMessage ? [...prev, message, closingMessage] : [...prev, message]);
        requestBusyRef.current = false;
        setStreamingId(null);
        setStreamingText("");
      }
    };
    tick();
  }

  /** A document was chosen on the opening page: its title is the resident's message, and the bot's turn offers its choices.
   *  The choices are already on the phone, so nothing is sent and no question is used up. */
  function pickCard(card: StarterCard) {
    if (busy || requestBusyRef.current) return;
    Keyboard.dismiss();
    cardRef.current = openCard(card);
    const stamp = Date.now();
    const userMsg: ChatMessage = { id: `u-${stamp}`, from: "user", text: card.title };
    const choices: ChatMessage = { id: `c-${stamp}`, from: "bot", text: "Ano po ang gusto ninyong malaman?", status: "choices", suggestions: [...new Set([card.ask, ...card.topics.map((topic) => topic.ask)])] };
    setMessages((previous) => [...previous, userMsg, choices]);
    setTimeout(() => scrollRef.current?.scrollTo({ y: Math.max(0, 24 + (userY.current[userMsg.id] ?? 0) - 8), animated: true }), 150);
  }

  async function handleSend(overrideText?: string) {
    const text = (overrideText ?? input).trim();
    if (!text || busy || requestBusyRef.current) return;
    // Only a question typed right after opening a document tells the bot which document it is. Any tapped question clears that.
    const typed = overrideText === undefined;
    const before = beforeSend(cardRef.current, typed);
    cardRef.current = before.context;
    const typedCard = before.card;
    requestBusyRef.current = true;
    const generation = generationRef.current;
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, from: "user", text };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setSending(true);
    followRef.current = true; // while the bot thinks and writes, the chat follows the text, until the resident scrolls
    try {
      if (!sessionRef.current) sessionRef.current = await createBotSession();
      if (!mountedRef.current || generation !== generationRef.current) return;
      let receivedLiveClaim = false;
      const liveId = `bot-live-${Date.now()}`;
      streamingSeen.current = false;
      const reply = await sendBotMessage(text, sessionRef.current, (event) => {
        if (!mountedRef.current || generation !== generationRef.current) return;
        if (event.type === "reset") {
          receivedLiveClaim = false;
          stopPump();
          setStreamingId(null);
          setStreamingText("");
          setSending(true);
          return;
        }
        receivedLiveClaim = true;
        streamingSeen.current = true;
        setSending(false);
        setStreamingId(liveId);
        pushStreamText(event.text);
      }, typedCard);
      remember(reply); // also when the resident already left this chat
      if (!mountedRef.current || generation !== generationRef.current) return;
      if (typed) cardRef.current = afterTyped(); // the resident typed their own question, so the opened document stops adding its choices
      setSending(false);
      stopPump();
      const closing = answered + 1 === MAX_QUESTIONS; // exactly once, after the 10th answer
      setAnswered((count) => count + 1);
      const closingMessage: ChatMessage = { id: `limit-${Date.now()}`, from: "bot", text: CHAT_FULL[reply.language === "english" ? "english" : "tagalog"], status: "limit" };
      if (receivedLiveClaim) {
        if (streamingSeen.current) streamedIds.current.add(reply.id);
        setMessages((previous) => closing ? [...previous, reply, closingMessage] : [...previous, reply]);
        requestBusyRef.current = false;
        setStreamingId(null);
        setStreamingText("");
      } else {
        streamInMessage(reply, closing ? closingMessage : undefined);
      }
    } catch (error) {
      if (mountedRef.current && generation === generationRef.current) {
        requestBusyRef.current = false;
        stopPump();
        setSending(false);
        setStreamingId(null);
        setStreamingText("");
        setMessages((prev) => [...prev, {
          id: `error-${Date.now()}`, from: "bot",
          text: error instanceof Error ? error.message : "Hindi makakonekta sa bot. Subukan ulit po.",
          retryable: true, retryQuery: text, status: "service_failure",
        }]);
      }
    }
  }

  return (
    <SafeAreaView className="flex-1" edges={["bottom"]} style={{ backgroundColor: BOT_COLORS.surface }}>
      <ScreenBackground backgroundColor={BOT_COLORS.surface}>
        {/* The same brand blue bar as Home, with white icons and title. */}
        <View style={{ paddingTop: insets.top, backgroundColor: T.blue }}>
          <View style={{ height: 66, flexDirection: "row", alignItems: "center", justifyContent: "center", paddingHorizontal: 56 }}>
            <Pressable accessibilityRole="button" accessibilityLabel="Bumalik" onPress={goBack} style={{ position: "absolute", left: 8, top: 11, width: 44, height: 44, alignItems: "center", justifyContent: "center" }}>
              <Ionicons name="chevron-back" size={24} color={T.white} />
            </Pressable>
            <Text numberOfLines={1} accessibilityRole="header" style={{ textAlign: "center", fontSize: 17, fontWeight: "600", color: T.white }}>Barangay Bot</Text>
            <Pressable onPress={handleNewChat} disabled={busy || isEmpty} accessibilityRole="button" accessibilityLabel="Bagong chat" accessibilityHint="Magsimula ng bagong usapan" accessibilityState={{ disabled: busy || isEmpty }}
              style={{ position: "absolute", right: 8, top: 11, width: 44, height: 44, alignItems: "center", justifyContent: "center", opacity: busy || isEmpty ? 0.35 : 1 }}>
              <Ionicons name="create-outline" size={22} color={T.white} />
            </Pressable>
          </View>
        </View>

        <View className="flex-1">
          <KeyboardChatScrollView
            ref={scrollRef}
            keyboardLiftBehavior="whenAtEnd"
            className="flex-1 px-5"
            contentContainerStyle={isEmpty ? { flexGrow: 1 } : undefined}
            showsVerticalScrollIndicator={false}
            onLayout={(event) => setViewport(event.nativeEvent.layout.height)}
            scrollEventThrottle={32}
            onScrollBeginDrag={() => { followRef.current = false; }} // the resident took over: stop following
            onScroll={(event) => {
              const { contentOffset, contentSize, layoutMeasurement } = event.nativeEvent;
              nearEnd.current = contentSize.height - (contentOffset.y + layoutMeasurement.height) < 80;
              if (nearEnd.current && busy) followRef.current = true; // back at the bottom: follow again
              if (!busy && nearEnd.current) followRef.current = false;
            }}
            onContentSizeChange={() => { if (followRef.current) scrollRef.current?.scrollToEnd({ animated: false }); }}
          >
            {corrections.length > 0 ? (
              <View style={{ gap: 12, paddingTop: 16 }}>
                {corrections.map((item) => (
                  <CorrectionNotice key={`${item.answer.at}-${item.answer.question}`} item={item} busy={busy}
                    onDone={() => closeCorrection(item)} onAsk={() => { closeCorrection(item); handleSend(item.answer.question); }} />
                ))}
              </View>
            ) : null}
            {isEmpty ? (
              <ChatEmptyState height={viewport} starters={starters} cards={cards} waiting={waiting && cards.length === 0} onPickStarter={(question) => handleSend(question)} onPickCard={pickCard} />
            ) : (
              <View className="pt-6" style={{ gap: 20 }}>
                {messages.map((m) =>
                  m.from === "user" ? (
                    <Animated.View
                      key={m.id}
                      entering={appear}
                      onLayout={(event) => { userY.current[m.id] = event.nativeEvent.layout.y; }}
                      className="flex-row justify-end"
                      style={{ marginTop: 14 }}
                    >
                      <View
                        className="max-w-[85%] px-4 py-3"
                        style={{ backgroundColor: T.pale, borderRadius: 20, borderBottomRightRadius: 6 }}
                      >
                        <Text style={{ fontSize: 16, lineHeight: 24, color: T.ink }}>{m.text}</Text>
                      </View>
                    </Animated.View>
                  ) : (
                    <Animated.View
                      key={m.id}
                      entering={streamedIds.current.has(m.id) ? undefined : appear}
                      className="flex-row items-start"
                    >
                      <View className="flex-1" style={{ minWidth: 0 }}>
                        <ChatResponse message={m} choices={m.suggestions} onChoose={handleSend} faded={m.id !== lastId} version={`${busy}|${[...askedTexts].join("¦")}`} seen={m.status === "choices" ? undefined : seenFor.get(m.id)}
                          isDisabled={(question) => busy || askedTexts.has(question)} />
                        {m.rateId && m.id !== streamingId ? <Rate message={m} sessionId={sessionRef.current} /> : null}
                        {leftover(m).length ? (
                          <View style={{ marginTop: 20, gap: 8 }}>
                            {m.status === "choices" ? null : <Text style={{ fontSize: 12, lineHeight: 18, color: T.muted, marginBottom: 2 }}>{suggestionHeading(m)}</Text>}
                            {leftover(m).map((question) => (
                              <ChoiceRow key={question} text={question} disabled={busy || askedTexts.has(question)} faded={m.id !== lastId} onPress={() => handleSend(question)} />
                            ))}
                          </View>
                        ) : null}
                        {m.status === "limit" ? (
                          <View style={{ marginTop: 12, alignSelf: "flex-start" }}><PillButton main label={m.text === CHAT_FULL.english ? "New chat" : "Bagong chat"} onPress={handleNewChat} /></View>
                        ) : null}
                        {m.retryable && m.retryQuery ? (
                          <View style={{ marginTop: 12, alignSelf: "flex-start" }}><PillButton label="Ulitin" disabled={busy} onPress={() => { const again = m.retryQuery ?? ""; setMessages((previous) => previous.filter((item) => item.id !== m.id && !(item.from === "user" && item.text === again && previous.indexOf(item) === previous.findIndex((other) => other.id === m.id) - 1))); handleSend(again); }} /></View>
                        ) : null}
                      </View>
                    </Animated.View>
                  )
                )}

                {sending && (
                  <Animated.View entering={appear} className="flex-row items-start">
                    <View accessible accessibilityLiveRegion="polite" accessibilityLabel="Hinahanap ng bot ang sagot" style={{ flexDirection: "row", alignItems: "center", gap: 10, minHeight: 24 }}>
                      <PulseDot />
                      <Text style={{ fontSize: 12, lineHeight: 18, color: T.muted }}>{slow ? "Medyo matagal ngayon, sandali lang po…" : "Hinahanap sa mga dokumento…"}</Text>
                    </View>
                  </Animated.View>
                )}

                {streamingId && (
                  <Animated.View entering={appear} className="flex-row items-start">
                    <View className="flex-1" style={{ minWidth: 0 }}>
                      <ChatResponse message={{ id: streamingId, from: "bot", text: streamingText }} />
                      <View style={{ marginTop: 10, height: 12, justifyContent: "center" }}><PulseDot size={8} /></View>
                    </View>
                  </Animated.View>
                )}
                {/* Only a little room under the last answer, so the chat ends where the answer ends. */}
                <View style={{ height: 40 }} />
              </View>
            )}
          </KeyboardChatScrollView>

          <KeyboardStickyView offset={{ closed: 0, opened: insets.bottom }}>
            <View
              className="flex-row items-end mx-5 mb-3 pl-4 pr-1.5 py-1.5"
              style={{ borderRadius: 24, borderWidth: 1, borderColor: T.border, backgroundColor: T.white }}
            >
              <TextInput
                value={input}
                onChangeText={setInput}
                onFocus={() => setComposerFocused(true)}
                onBlur={() => setComposerFocused(false)}
                accessibilityLabel="Tanong para sa Barangay-Bot"
                placeholder={isEmpty ? "Mag-type ng tanong…" : "Mag-type ng tanong o numero…"}
                maxLength={4000}
                placeholderTextColor={T.faint}
                multiline
                underlineColorAndroid="transparent"
                style={{ maxHeight: 120, minHeight: 36, fontSize: 16, lineHeight: 22, color: T.ink, paddingTop: 7, paddingBottom: 7, paddingHorizontal: 0 }}
                className="flex-1"
              />
              {input.trim() ? <SendButton onPress={() => handleSend()} disabled={busy} /> : <View style={{ width: 36, height: 36 }} />}
            </View>

          </KeyboardStickyView>
        </View>
      </ScreenBackground>
    </SafeAreaView>
  );
}
