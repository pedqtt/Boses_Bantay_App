import { BackButton } from "@/components/BackButton";
import { Text, TextInput } from "@/components/AppText";
import { useCallback, useEffect, useRef, useState } from "react";
import { View, Pressable, ScrollView, Keyboard, type ScrollViewInstance, AccessibilityInfo, Animated as RNAnimated } from "react-native";
import Animated, {
  useSharedValue,
  useAnimatedStyle,
  runOnJS,
  withDelay,
  withRepeat,
  withSequence,
  withTiming,
  Easing,
  FadeInUp,
  FadeIn,
} from "react-native-reanimated";
import { useKeyboardHandler } from "react-native-keyboard-controller";
import { SafeAreaView } from "react-native-safe-area-context";
import { router, useFocusEffect, useNavigation } from "expo-router";
import { Ionicons } from "@/components/AppIcon";
import { sendBotMessage, createBotSession, openBotSession, CHAT_CATEGORIES, CHAT_GREETING, CHAT_CLOSING, CHAT_CHOICE_LABELS, findCorrections, rateAnswer, type Rating, type ChatMessage, type Correction } from "@/lib/api/chat";
import { ScreenBackground } from "@/components/ScreenBackground";
import { colors } from "@/lib/theme";
import { ChatResponse } from "@/components/chat/ChatResponse";
import { CorrectionNotice } from "@/components/chat/CorrectionNotice";
import { forgetFeeAnswer, loadFeeAnswers, rememberFeeAnswer } from "@/lib/api/feeAnswers";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";
import { answerForDisplay, unwrapExcerpt } from "@/lib/chat/citation-presentation";


const AnimatedAppText = Animated.createAnimatedComponent(Text);

// UPDATED - this used to be its own page-local palette (Imperial Blue /
// White Convolvulus), scoped to bot.tsx only. That reference palette is
// now lib/theme.ts's app-wide primary/surface tokens (see that file's
// header comment), so this screen reads off the shared tokens directly
// instead of keeping a second hardcoded copy of the same three hex values -
// one place to change either color from now on, not two.
const BOT_COLORS = {
  accent: colors.primary,
  accentTint: colors.residentTint,
  // Lighter than the app-wide colors.surface (#F5F2F3) on purpose - now
  // that the header above is pure white with a hairline border, the
  // shared surface tone read as noticeably dull/gray by comparison, and
  // this screen is mostly empty page background around a plain message
  // list, so there's more of that flat tone visible at once here than on
  // denser card-based screens. ScreenBackground's `backgroundColor` prop
  // exists specifically for this - a per-screen override, not a change
  // to the shared token.
  surface: colors.residentBackground,
};

// 40px, not the old 24px - big enough to actually anchor the row as "a
// participant speaking," not a decorative dot that reads as an
// afterthought next to a full paragraph of reply text. No shadow on it -
// separation comes from the tint fill alone.
function BotAvatar() {
  return (
    <View
      className="items-center justify-center"
      style={{ width: 32, height: 32, borderRadius: 11, marginRight: 10, backgroundColor: colors.residentTint }}
    >
      {/* Sparkles instead of a chat bubble - a chat-bubble icon inside a
          chat screen is redundant (the screen already says what it is);
          sparkles is the more legible "this reply is AI-generated" mark,
          the same shorthand Claude/ChatGPT's own apps use. */}
      <Ionicons name="sparkles" size={16} color={BOT_COLORS.accent} />
    </View>
  );
}

/** One dot of the three-dot "typing" indicator, bouncing on its own repeat
 *  loop with a staggered start (`delay`) so the three read as one rolling
 *  wave instead of blinking in unison. Reanimated, same library
 *  SubmittedScreen's checkmark already uses — no new dependency. */
function TypingDot({ delay }: { delay: number }) {
  const offset = useSharedValue(0);

  useEffect(() => {
    offset.value = withDelay(
      delay,
      withRepeat(
        withSequence(
          withTiming(-4, { duration: 320, easing: Easing.out(Easing.ease) }),
          withTiming(0, { duration: 320, easing: Easing.in(Easing.ease) })
        ),
        -1
      )
    );
  }, []);

  const style = useAnimatedStyle(() => ({ transform: [{ translateY: offset.value }] }));

  return (
    <Animated.View
      style={[{ width: 6, height: 6, borderRadius: 3, backgroundColor: BOT_COLORS.accent }, style]}
    />
  );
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
        disabled={disabled}
        accessibilityRole="button"
        accessibilityLabel="Ipadala ang tanong"
        className="w-11 h-11 rounded-full items-center justify-center"
        style={{ backgroundColor: disabled ? BOT_COLORS.accentTint : BOT_COLORS.accent }}
      >
        <Ionicons name="arrow-up" size={19} color={disabled ? colors.primaryMuted : colors.onPrimary} />
      </Pressable>
    </Animated.View>
  );
}

function TypingDots() {
  return (
    <View className="flex-row items-center gap-1.5 pt-2 pb-1">
      <TypingDot delay={0} />
      <TypingDot delay={120} />
      <TypingDot delay={240} />
    </View>
  );
}

/** Opening screen: the existing greeting and six vertical category options. */
function ChatEmptyState({ starters, onPickStarter }: { starters: string[]; onPickStarter: (question: string) => void }) {
  return (
    <View style={{ width: "100%", maxWidth: 560, alignSelf: "center", paddingTop: 24, paddingBottom: 28 }}>
      <Animated.View entering={FadeIn.duration(300)} style={{ alignItems: "center", marginBottom: 16 }}>
        <View style={{ width: 52, height: 52, borderRadius: 18, backgroundColor: BOT_COLORS.accentTint, alignItems: "center", justifyContent: "center" }}>
          <Ionicons name="sparkles" size={25} color={BOT_COLORS.accent} />
        </View>
      </Animated.View>
      <AnimatedAppText entering={FadeInUp.duration(300).easing(Easing.out(Easing.cubic))}
        style={{ fontSize: 24, lineHeight: 32, fontWeight: "600", letterSpacing: -.4, textAlign: "center", color: colors.onSurface, paddingHorizontal: 12 }}>
        {CHAT_GREETING}
      </AnimatedAppText>
      <Text style={{ fontSize: 14, lineHeight: 21, color: colors.onSurfaceVariant, textAlign: "center", marginTop: 8, marginBottom: 24, paddingHorizontal: 12 }}>
        {CHAT_CLOSING}
      </Text>

      {starters.length > 0 ? (
        <View style={{ gap: 12 }}>
          <Text style={{ fontSize: 12, lineHeight: 18, fontWeight: "600", color: colors.onSurfaceVariant, paddingHorizontal: 2 }}>Things you can ask</Text>
          {starters.map((question, i) => (
            <Animated.View key={question} entering={FadeInUp.duration(260).delay(80 + i * 32).easing(Easing.out(Easing.cubic))}>
              <Pressable onPress={() => onPickStarter(question)} accessibilityRole="button" accessibilityLabel={question}
                className="active:opacity-70"
                style={{ width: "100%", flexDirection: "row", alignItems: "center", gap: 12, borderRadius: 18, backgroundColor: colors.residentTint, borderWidth: 1, borderColor: colors.residentAccentOutline, paddingVertical: 16, paddingHorizontal: 16 }}>
                <Text style={{ flex: 1, fontSize: 14, lineHeight: 20, fontWeight: "600", color: colors.onPrimaryContainer }}>{question}</Text>
                <Ionicons name="chevron-forward" size={16} color={BOT_COLORS.accent} />
              </Pressable>
            </Animated.View>
          ))}
        </View>
      ) : null}
    </View>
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
const REASONS = [["wrong", "Wrong information", "Maling impormasyon"], ["incomplete", "Missing details", "May kulang"], ["off_topic", "Not what I asked", "Iba ang sagot"],
  ["unclear", "Hard to understand", "Mahirap intindihin"], ["outdated", "Out of date", "Luma na"], ["tagalog", "Poor Tagalog", "Pangit ang Tagalog"], ["other", "Something else", "Iba pa"]] as const;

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
  const chip = (label: string, on: boolean, press: () => void, icon?: "thumbs-up" | "thumbs-down") => (
    <Pressable key={label} accessibilityRole="button" accessibilityState={{ selected: on }} disabled={state === "sending"} onPress={press} hitSlop={8}
      style={{ flexDirection: "row", alignItems: "center", gap: 6, minHeight: 36, paddingHorizontal: 12, borderRadius: 18, borderWidth: 1, borderColor: on ? colors.primary : colors.outlineVariant, opacity: state === "sending" ? 0.5 : 1 }}>
      {icon ? <RNAnimated.View style={icon === "thumbs-up" ? { transform: [{ scale: pop }] } : undefined}><Ionicons name={on ? icon : `${icon}-outline`} size={14} color={on ? colors.primary : colors.onSurfaceVariant} /></RNAnimated.View> : null}
      <Text className="text-[12px] font-semibold" style={{ color: on ? colors.primary : colors.onSurfaceVariant }}>{label}</Text>
    </Pressable>
  );
  return (
    <View style={{ gap: 8, marginTop: 12 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
        {chip(english ? "Helpful" : "Nakatulong", rating === "up", () => { setReason(undefined); if (rating !== "up") cheer(); send(rating === "up" ? null : "up"); }, "thumbs-up")}
        {chip(english ? "Not helpful" : "Hindi nakatulong", rating === "down" || asking, () => { if (rating !== "down") setAsking(!asking); }, "thumbs-down")}
      </View>
      {asking ? (
        <View style={{ gap: 8, padding: 12, borderRadius: 14, borderWidth: 1, borderColor: colors.outlineVariant }}>
          <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between", gap: 4 }}>
            <Text className="text-[13px] font-semibold">{english ? "What was wrong?" : "Ano ang mali?"}</Text>
            <Text className="text-[12px] text-ink-soft">{english ? "Optional. Pick one." : "Hindi kailangan. Pumili ng isa."}</Text>
          </View>
          {REASONS.map(([key, en, tl]) => (
            <Pressable key={key} accessibilityRole="radio" accessibilityState={{ selected: reason === key }} disabled={state === "sending"} onPress={() => setReason(reason === key ? undefined : key)}
              style={{ flexDirection: "row", alignItems: "center", gap: 10, minHeight: 44, paddingHorizontal: 12, borderRadius: 10, borderWidth: 1, borderColor: reason === key ? colors.primary : colors.outlineVariant }}>
              <Ionicons name={reason === key ? "checkmark-circle" : "ellipse-outline"} size={18} color={reason === key ? colors.primary : colors.onSurfaceVariant} />
              <Text className="text-[13px]" style={{ flex: 1 }}>{english ? en : tl}</Text>
            </Pressable>
          ))}
          <View style={{ flexDirection: "row", justifyContent: "flex-end", alignItems: "center", gap: 8 }}>
            <Pressable accessibilityRole="button" onPress={() => { setAsking(false); setReason(undefined); }} hitSlop={8} style={{ minHeight: 40, justifyContent: "center", paddingHorizontal: 12 }}>
              <Text className="text-[13px] text-ink-soft">{english ? "Cancel" : "Kanselahin"}</Text>
            </Pressable>
            <Pressable accessibilityRole="button" disabled={state === "sending"} onPress={() => send("down", reason)} style={{ minHeight: 40, justifyContent: "center", paddingHorizontal: 18, borderRadius: 20, backgroundColor: colors.primary, opacity: state === "sending" ? 0.6 : 1 }}>
              <Text className="text-[13px] font-semibold" style={{ color: "#fff" }}>{state === "sending" ? (english ? "Sending" : "Ipinapadala") : english ? "Send report" : "Ipadala"}</Text>
            </Pressable>
          </View>
        </View>
      ) : null}
      {!asking && rating ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          <Text className="text-[12px] text-ink-soft" accessibilityLiveRegion="polite">{rating === "up" ? (english ? "Thank you." : "Salamat po.") : english ? "Report sent to the barangay. Thank you." : "Naipadala na sa barangay. Salamat po."}</Text>
          {chip(english ? "Undo" : "Bawiin", false, () => { setReason(undefined); send(null); })}
        </View>
      ) : null}
      {state === "failed" ? <Text className="text-[12px] text-ink-soft" accessibilityLiveRegion="polite">{english ? "Not sent. Please try again." : "Hindi naipadala. Pakisubukan muli."}</Text> : null}
    </View>
  );
}

/**
 * FIXED — was a static header that owned its own tab-root hero treatment
 * (24px title, avatar circle, full subtitle sentence) even though this
 * screen isn't a tab root at all; it's pushed on top of one, the same way
 * every screen in the report flow is pushed on top of Reports. Rebuilt on
 * that flow's own BahagiHeader convention instead of inventing a second
 * "in-flow" header shape: icon-only back chevron, thin vertical rule,
 * title (now 22px semibold, matching Reports' bigger scale rather than
 * the flow's own 17px bold). Bottom-only shadow, same values
 * BahagiHeader uses, back on the header for separation from the
 * transcript below - the composer further down still separates itself
 * with a flat border instead, no shadow there. Same design concept this
 * app already has for "I'm a step inside something," reused here instead
 * of redrawn.
 *
 * Bubbles: only the resident's own messages get one now. The bot's replies
 * are plain text next to a small avatar, no border or fill — the
 * Claude-app convention of "your words are contained, mine are just said,"
 * which also reads as calmer over a long answer than a gray box would.
 * Trust framing (AI tag, "can be wrong") moved out of the header into a
 * caption under the input bar, same placement Claude's own app uses for
 * "Claude can make mistakes" — read once, at the point of sending, not
 * repeated as header furniture every time the screen opens.
 *
 * Typing: two dynamic pieces, not one. While waiting on the network, three
 * dots bounce in a rolling wave (TypingDots) instead of a static spinner —
 * "something is happening" read at a glance. Once a reply lands, it isn't
 * dropped in all at once; `streamInMessage` reveals it a few characters at
 * a time with a blinking caret, the same token-by-token feel Claude's own
 * responses have, before the full message joins the permanent list. The
 * input itself is `multiline` and grows with what's typed (capped at
 * ~5 lines) instead of a fixed single-line pill.
 */
export default function BotScreen() {
  const navigation = useNavigation();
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
  const requestBusyRef = useRef(false);
  const generationRef = useRef(0);
  const [input, setInput] = useState("");
  const [composerFocused, setComposerFocused] = useState(false);
  const [sending, setSending] = useState(false);
  const [streamingId, setStreamingId] = useState<string | null>(null);
  const [streamingText, setStreamingText] = useState("");
  const scrollRef = useRef<ScrollViewInstance>(null);
  const mountedRef = useRef(true);
  useEffect(() => { mountedRef.current = true; return () => { mountedRef.current = false; generationRef.current += 1; }; }, []);

  // Open the chat session early so the empty screen can suggest real questions from the published documents.
  // Any failure is silent: the built-in category list stays as the fallback.
  function loadStarters() {
    const generation = generationRef.current;
    setStarters([]);
    if (sessionRef.current) return;
    openBotSession().then(({ sessionId, starters: items }) => {
      if (!mountedRef.current || generation !== generationRef.current || sessionRef.current) return;
      sessionRef.current = sessionId;
      setStarters(items);
    }).catch(() => {});
  }
  useEffect(() => { loadStarters(); }, []);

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
  const keyboardHeight = useSharedValue(0);

  const scrollToEndSoon = useCallback(() => {
    setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 16);
  }, []);

  useKeyboardHandler(
    {
      onMove: (event) => {
        "worklet";
        keyboardHeight.value = Math.max(event.height, 0);
      },
      onEnd: (event) => {
        "worklet";
        if (event.height > 0) runOnJS(scrollToEndSoon)();
      },
    },
    [scrollToEndSoon]
  );

  const keyboardSpacerStyle = useAnimatedStyle(() => ({ height: keyboardHeight.value }));

  const busy = sending || streamingId !== null;
  // Only the seeded welcome bubble exists and nothing's in flight - show
  // the hero instead of a one-line transcript.
  const isEmpty = messages.length === 1 && !busy;

  function handleNewChat() {
    Keyboard.dismiss();
    setComposerFocused(false);
    generationRef.current += 1;
    sessionRef.current = null;
    requestBusyRef.current = false;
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
  function streamInMessage(message: ChatMessage) {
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
      scrollRef.current?.scrollToEnd({ animated: true });
      if (shown < full.length) {
        setTimeout(tick, 8);
      } else {
        setMessages((prev) => [...prev, message]);
        requestBusyRef.current = false;
        setStreamingId(null);
        setStreamingText("");
      }
    };
    tick();
  }

  async function handleSend(overrideText?: string) {
    const text = (overrideText ?? input).trim();
    if (!text || busy || requestBusyRef.current) return;
    requestBusyRef.current = true;
    const generation = generationRef.current;
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, from: "user", text };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setSending(true);
    setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 100);
    try {
      if (!sessionRef.current) sessionRef.current = await createBotSession();
      if (!mountedRef.current || generation !== generationRef.current) return;
      let receivedLiveClaim = false;
      const liveId = `bot-live-${Date.now()}`;
      const reply = await sendBotMessage(text, sessionRef.current, (event) => {
        if (!mountedRef.current || generation !== generationRef.current) return;
        if (event.type === "reset") {
          receivedLiveClaim = false;
          setStreamingId(null);
          setStreamingText("");
          setSending(true);
          return;
        }
        receivedLiveClaim = true;
        setSending(false);
        setStreamingId(liveId);
        setStreamingText((previous) => previous + event.text);
        scrollRef.current?.scrollToEnd({ animated: true });
      });
      remember(reply); // also when the resident already left this chat
      if (!mountedRef.current || generation !== generationRef.current) return;
      setSending(false);
      if (receivedLiveClaim) {
        setMessages((previous) => [...previous, reply]);
        requestBusyRef.current = false;
        setStreamingId(null);
        setStreamingText("");
      } else {
        streamInMessage(reply);
      }
    } catch (error) {
      if (mountedRef.current && generation === generationRef.current) {
        requestBusyRef.current = false;
        setSending(false);
        setStreamingId(null);
        setStreamingText("");
        setMessages((prev) => [...prev, {
          id: `error-${Date.now()}`, from: "bot",
          text: error instanceof Error ? error.message : "Hindi makakonekta sa Barangay-Bot. Subukan muli.",
          retryable: true, retryQuery: text, status: "service_failure",
        }]);
      }
    }
  }

  return (
    <SafeAreaView className="flex-1" edges={["top", "bottom"]} style={{ backgroundColor: "#FFFFFF" }}>
      <ScreenBackground backgroundColor={BOT_COLORS.surface}>
        <View style={{ backgroundColor: "#FFFFFF", paddingHorizontal: 20, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: "#E5E7EB" }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
            <BackButton showLabel={false} onPress={goBack} />
            <Text variant="screenTitle" accessibilityRole="header" style={{ flex: 1, fontSize: 24, lineHeight: 32, fontWeight: "700", color: "#14244B", letterSpacing: -0.5 }}>Barangay Bot</Text>
            <Pressable onPress={handleNewChat} disabled={busy || isEmpty} accessibilityRole="button" accessibilityLabel="Bagong chat" accessibilityHint="Simulan muli ang usapan at bumalik sa mga kategorya" accessibilityState={{ disabled: busy || isEmpty }} style={{ minWidth: 64, minHeight: 48, alignItems: "center", justifyContent: "center", gap: 3, opacity: busy || isEmpty ? 0.45 : 1 }}><Ionicons name="create-outline" size={22} color={colors.primary} /><Text style={{ fontSize: 10, lineHeight: 15, fontWeight: "600", color: colors.primary }}>Bagong Chat</Text></Pressable>
          </View>
        </View>

        <View className="flex-1">
          <ScrollView
            ref={scrollRef}
            className="flex-1 px-5"
            contentContainerStyle={isEmpty ? { flexGrow: 1 } : undefined}
            showsVerticalScrollIndicator={false}
            onContentSizeChange={() => { if (busy) scrollRef.current?.scrollToEnd({ animated: true }); }}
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
              <ChatEmptyState starters={starters} onPickStarter={(question) => handleSend(question)} />
            ) : (
              <View className="pt-6 pb-8" style={{ gap: 28 }}>
                {messages.map((m) =>
                  m.from === "user" ? (
                    <Animated.View
                      key={m.id}
                      entering={FadeInUp.duration(260).easing(Easing.out(Easing.cubic))}
                      className="flex-row justify-end"
                    >
                      {/* Bottom-right corner pulled in - one soft "tail"
                          corner instead of a fully symmetric pill, so the
                          bubble reads as flowing out of the composer below
                          it rather than a discrete shape dropped on screen. */}
                      <View
                        className="max-w-[85%] px-4 py-3"
                        style={{
                          backgroundColor: BOT_COLORS.accent,
                          borderRadius: 22,
                          borderBottomRightRadius: 6,
                        }}
                      >
                        <Text className="text-[15px] leading-6 text-white">{m.text}</Text>
                      </View>
                    </Animated.View>
                  ) : (
                    <Animated.View
                      key={m.id}
                      entering={FadeInUp.duration(280).easing(Easing.out(Easing.cubic))}
                      className="flex-row items-start"
                    >
                      <BotAvatar />
                      {/* pt-2.5, not pt-0.5 - re-centered against the 40px
                          avatar (was tuned for the old 24px one). */}
                      <View className="flex-1" style={{ minWidth: 0, paddingTop: 4 }}>
                        <ChatResponse message={m} />
                        {m.rateId && m.id !== streamingId ? <Rate message={m} sessionId={sessionRef.current} /> : null}
                        {m.suggestions?.length ? (
                          <View style={{ marginTop: 24, paddingTop: 16, borderTopWidth: 1, borderTopColor: colors.outlineVariant, gap: 12 }}>
                            <Text className="text-[12px] font-semibold text-ink-soft" style={{ marginBottom: 2 }}>{suggestionHeading(m)}</Text>
                            {m.suggestions.map((question, index) => (
                              <Pressable key={question} accessibilityRole="button" accessibilityLabel={question}
                                disabled={busy} onPress={() => handleSend(question)}
                                className="rounded-2xl px-4 active:opacity-70" style={{ flexDirection: "row", alignItems: "center", gap: 12, backgroundColor: BOT_COLORS.accentTint, borderWidth: 1, borderColor: "rgba(2,31,148,0.10)", paddingVertical: 13, opacity: busy ? 0.5 : 1 }}>
                                {m.status === "menu" ? (
                                  <View style={{ width: 26, height: 26, borderRadius: 9, alignItems: "center", justifyContent: "center", backgroundColor: "#FFFFFF" }}>
                                    <Text style={{ fontSize: 12, lineHeight: 16, fontWeight: "600", color: BOT_COLORS.accent }}>{index + 1}</Text>
                                  </View>
                                ) : null}
                                <Text className="text-[14px]" style={{ flex: 1, color: BOT_COLORS.accent }}>{question}</Text>
                                <Ionicons name="chevron-forward" size={15} color={BOT_COLORS.accent} />
                              </Pressable>
                            ))}
                          </View>
                        ) : null}
                        {m.retryable && m.retryQuery ? (
                          <Pressable accessibilityRole="button" accessibilityLabel="Retry document lookup" disabled={sending}
                            onPress={() => setInput(m.retryQuery ?? "")} className="mt-3 self-start rounded-xl px-4 py-3"
                            style={{ backgroundColor: BOT_COLORS.accentTint, opacity: sending ? 0.5 : 1 }}>
                            <Text style={{ color: BOT_COLORS.accent }}>Subukan muli</Text>
                          </Pressable>
                        ) : null}
                      </View>
                    </Animated.View>
                  )
                )}

                {sending && (
                  <Animated.View entering={FadeIn.duration(200)} className="flex-row items-start">
                    <BotAvatar />
                    <View className="pt-3">
                      <TypingDots />
                      <Text className="text-[12px] text-ink-soft mt-2">Hinahanap sa mga aprubadong dokumento...</Text>
                    </View>
                  </Animated.View>
                )}

                {streamingId && (
                  <Animated.View entering={FadeIn.duration(150)} className="flex-row items-start">
                    <BotAvatar />
                    <Text className="flex-1 text-[15px] leading-6 text-ink pt-2.5">
                      {streamingText}
                      <Text className="text-ink-faint">▍</Text>
                    </Text>
                  </Animated.View>
                )}
              </View>
            )}
          </ScrollView>

          <View>
            {/* Composer as a floating island, not a flush edge-to-edge bar:
                margin on all sides so it doesn't touch the screen edges.
                No shadow anywhere on this screen - separation from the
                page comes from the white fill and a flat 1.5px accent-tint
                border alone, not simulated elevation. */}
            <View
              className="flex-row items-end gap-2 bg-white mx-5 mb-1 px-3 py-2"
              style={{
                borderRadius: 20,
                borderWidth: 1,
                borderColor: composerFocused ? colors.primary : "#D9E1EF",
              }}
            >
              <TextInput
                value={input}
                onChangeText={setInput}
                onFocus={() => { setComposerFocused(true); setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 150); }}
                onBlur={() => setComposerFocused(false)}
                accessibilityLabel="Tanong para sa Barangay-Bot"
                placeholder="Pumili ng numero o magtanong…"
                maxLength={4000}
                placeholderTextColor={colors.outline}
                multiline
                style={{ maxHeight: 120, minHeight: 44 }}
                className="flex-1 px-2 py-2 text-[15px] leading-6 text-ink"
              />
              <SendButton onPress={() => handleSend()} disabled={busy || !input.trim()} />
            </View>

            {/* Same placement/role Claude's own app gives this line — a
                standing footnote under the composer, read once at the point
                of sending, not header furniture repeated every visit. */}
            <Text className="text-[11px] text-ink-faint text-center px-10 pb-2 pt-1">
              Maaaring magkamali ang Barangay-Bot. Para sa opisyal na detalye, bisitahin o tawagan ang barangay hall.
            </Text>
          </View>

          {/* The actual dock: an empty view whose height tracks the
              keyboard frame-by-frame (see useKeyboardHandler above). Placed
              after the composer, not as padding on it - height on a
              trailing sibling reserves real layout space the same way
              padding did, but reads simpler paired with a value that's
              already "the keyboard's height" rather than a derived gap. */}
          <Animated.View style={keyboardSpacerStyle} />
        </View>
      </ScreenBackground>
    </SafeAreaView>
  );
}
