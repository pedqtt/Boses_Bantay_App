import { Text } from "@/components/AppText";
import { memo, useState } from "react";
import { Pressable, View } from "react-native";
import { Ionicons } from "@/components/AppIcon";
import type { ChatMessage } from "@/lib/api/chat";
import { colors } from "@/lib/theme";

const T = { ink: "#0B1B4D", blue: "#1650B0", pale: "#EEF2FA", white: "#FFFFFF" }; // the same values as the chat screen (app/(resident)/bot.tsx)
import { answerBlocks, answerForDisplay, isQuestionList, sameText, similarQuestion, sourceLocator, sourceName, unwrapExcerpt } from "@/lib/chat/citation-presentation";
import { ChoiceRow } from "@/components/chat/ChoiceRow";

/** Keep the answer readable; original source excerpts are available on demand. */
/** The answer's blocks without the question rows that repeat an earlier question; a list left empty goes, with the heading that introduced it. */
function visibleBlocks(blocks: ReturnType<typeof answerBlocks>, seen?: string[]): ReturnType<typeof answerBlocks> {
  if (!seen?.length) return blocks;
  const kept = blocks.map((block) => block.kind === "list" && isQuestionList(block.rows)
    ? { ...block, rows: block.rows.filter((row) => !seen.some((old) => similarQuestion(old, row.text.trim()))) } : block);
  return kept.filter((block, index) => {
    if (block.kind === "list" && !block.rows.length) return false;
    const next = kept[index + 1];
    return !(block.kind === "heading" && next && next.kind === "list" && !next.rows.length);
  });
}

function ChatResponseView({ message, choices, onChoose, isDisabled, faded, seen }: {
  message: ChatMessage;
  /** Questions the bot also offers as choices. When one is written in the answer as a list row, it is shown there as a tappable row. */
  choices?: string[]; onChoose?: (question: string) => void; isDisabled?: (question: string) => boolean; faded?: boolean;
  /** Changes whenever what `isDisabled` answers changes, so a finished answer is not drawn again on every streamed character. */
  version?: string;
  /** Questions already offered or asked earlier in the chat. Rows of the answer that repeat one are left out. */
  seen?: string[];
}) {
  const [expanded, setExpanded] = useState<number | null>(null);
  const [showSources, setShowSources] = useState(false);
  const offered = new Map((choices ?? []).map((question) => [sameText(question), question]));
  const citations = message.citations ?? [];
  // The same document page cited twice is listed once; the [2] of its twin opens that card.
  const alias = new Map<number, number>();
  const first = new Map<string, number>();
  const unique = citations.filter((citation, index) => {
    const id = citation.id ?? index + 1;
    const key = `${citation.documentTitle}|${citation.section}`;
    const earlier = first.get(key);
    if (earlier !== undefined) { alias.set(id, earlier); return false; }
    first.set(key, id);
    return true;
  });
  const documents = new Set(unique.map((citation) => citation.documentTitle)).size;
  const ids = new Set(citations.map((citation, index) => citation.id ?? index + 1));
  const tagalog = message.language === "tagalog" || /(?:^|\n)Pinagmulan:/.test(message.text);
  const answer = answerForDisplay(message.text, citations);
  // Source numbers are links, **bold** is kept, and every peso amount stands out so a fee is easy to find.
  const inline = (text: string) => text.split(/(\[\d+\]|\*\*[^*]+\*\*|₱\s?\d[\d,]*(?:\.\d+)?)/g).map((part, index) => {
    const source = /^\[(\d+)\]$/.exec(part);
    const id = source ? Number(source[1]) : null;
    if (id !== null && ids.has(id)) return (
      <Text key={index} onPress={() => { setShowSources(true); setExpanded(alias.get(id) ?? id); }} accessibilityRole="link"
        accessibilityLabel={`${tagalog ? "Tingnan ang pinagmulan" : "View source"} ${id}`}
        style={{ color: T.blue, fontWeight: "600" }}>{part}</Text>
    );
    if (/^\*\*[^*]+\*\*$/.test(part)) return <Text key={index} style={{ fontWeight: "600", color: T.ink }}>{part.slice(2, -2)}</Text>;
    if (part.startsWith("₱")) return <Text key={index} style={{ fontWeight: "600", color: T.ink }}>{part}</Text>;
    return part;
  });
  return (
    <View style={{ width: "100%", minWidth: 0, alignSelf: "stretch" }}>
      <View style={{ gap: 14 }}>
        {visibleBlocks(answerBlocks(answer), seen).map((block, index) => block.kind === "heading" ? (
          <Text key={index} accessibilityRole="header" style={{ fontSize: 17, lineHeight: 24, fontWeight: "600", letterSpacing: -0.2, color: T.ink, marginBottom: -4, marginTop: 4 }}>{inline(block.text)}</Text>
        ) : block.kind === "paragraph" ? (
          <Text key={index} selectable style={{ fontSize: 16, lineHeight: 26, color: colors.onSurface }}>{inline(block.text)}</Text>
        ) : (
          <View key={index} style={{ gap: 8 }}>
            {block.rows.map((row, rowIndex) => {
              // A list made only of questions is a list of choices: every row is tappable, offered by the bot or not.
              const asksOnly = isQuestionList(block.rows);
              const question = onChoose ? offered.get(sameText(row.text)) ?? (asksOnly ? row.text.trim() : undefined) : undefined;
              if (question) return <ChoiceRow key={rowIndex} text={question} onPress={() => onChoose!(question)} disabled={isDisabled?.(question)} faded={faded} />;
              return (
              <View key={rowIndex} style={{ flexDirection: "row", alignItems: "flex-start", gap: 8 }}>
                <Text style={{ minWidth: 22, fontSize: 15, lineHeight: 26, color: T.blue, fontWeight: "600" }}>{/^\d/.test(row.label) ? row.label : "•"}</Text>
                <Text selectable style={{ flex: 1, minWidth: 0, fontSize: 16, lineHeight: 26, color: colors.onSurface }}>{inline(row.text)}</Text>
              </View>
              );
            })}
          </View>
        ))}
      </View>
      {citations.length > 0 && (
        <View style={{ width: "100%", minWidth: 0, marginTop: 20, gap: 8 }}>
          <Pressable onPress={() => setShowSources(!showSources)} accessibilityRole="button" accessibilityState={{ expanded: showSources }} hitSlop={8}
            accessibilityLabel={tagalog ? "Pinagmulan" : "Sources"}
            style={{ flexDirection: "row", alignItems: "center", gap: 6, minHeight: 28 }}>
            <Text numberOfLines={1} style={{ flexShrink: 1, fontSize: 12, lineHeight: 18, color: colors.onSurfaceFaint }}>
              {tagalog ? "Pinagmulan" : "Sources"} · {unique.length === 1 ? [sourceName(unique[0].documentTitle), sourceLocator(unique[0].excerpt)].filter(Boolean).join(" · ") : documents === 1 ? `${sourceName(unique[0].documentTitle)} · ${unique.length} ${tagalog ? "bahagi" : "parts"}` : `${documents} ${tagalog ? "dokumento" : "documents"}`}
            </Text>
            <Ionicons name={showSources ? "chevron-up" : "chevron-down"} size={14} color={colors.onSurfaceFaint} />
          </Pressable>
          {showSources ? unique.map((citation, index) => {
            const id = citation.id ?? index + 1;
            const open = expanded === id;
            const excerpt = citation.excerpt ? unwrapExcerpt(citation.excerpt) : "";
            const where = [sourceLocator(citation.excerpt), citation.section].filter(Boolean).join(" · ");
            return (
              <View key={`${id}-${citation.documentTitle}`} style={{ width: "100%", minWidth: 0, flexGrow: 0, backgroundColor: T.pale, borderRadius: 16, overflow: "hidden" }}>
                <Pressable onPress={excerpt ? () => setExpanded(open ? null : id) : undefined}
                  disabled={!excerpt} accessibilityRole={excerpt ? "button" : undefined}
                  accessibilityState={excerpt ? { expanded: open } : undefined}
                  accessibilityLabel={`${tagalog ? "Pinagmulan" : "Source"} ${id}: ${sourceName(citation.documentTitle)}${where ? ", " + where : ""}`}
                  style={{ padding: 12, flexDirection: "row", alignItems: "flex-start", gap: 10, minHeight: 52 }}>
                  <View style={{ width: 28, height: 28, borderRadius: 14, backgroundColor: T.white, alignItems: "center", justifyContent: "center" }}>
                    <Text style={{ fontSize: 12, fontWeight: "600", color: T.blue }}>{id}</Text>
                  </View>
                  <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
                    <Text style={{ fontSize: 14, lineHeight: 20, fontWeight: "600", color: T.ink }} numberOfLines={open ? undefined : 2}>{sourceName(citation.documentTitle)}</Text>
                    {where ? <Text style={{ fontSize: 12, lineHeight: 17, color: colors.onSurfaceVariant }}>{where}</Text> : null}
                    {excerpt ? <Text style={{ fontSize: 12, lineHeight: 17, color: T.blue }}>{open ? (tagalog ? "Itago" : "Hide") : (tagalog ? "Basahin sa dokumento" : "Read in the document")}</Text> : null}
                  </View>
                  {excerpt ? <Ionicons name={open ? "chevron-up" : "chevron-down"} size={15} color={colors.onSurfaceFaint} style={{ marginTop: 6 }} /> : null}
                </Pressable>
                {open && excerpt ? (
                  <View style={{ width: "100%", minWidth: 0, maxWidth: 640, alignSelf: "flex-start", flexGrow: 0, flexShrink: 0, paddingHorizontal: 12, paddingBottom: 12 }}>
                    <View style={{ width: "100%", minWidth: 0, borderLeftWidth: 2, borderLeftColor: colors.primaryMuted, backgroundColor: colors.surfaceContainerHigh, padding: 12, borderRadius: 6 }}>
                      <Text style={{ fontSize: 12, lineHeight: 16, color: colors.onSurfaceVariant, marginBottom: 6 }}>{tagalog ? "Ito ang nakasulat sa dokumento" : "What the document says"}</Text>
                      <Text selectable style={{ width: "100%", alignSelf: "stretch", flexGrow: 0, flexShrink: 0, fontSize: 14, lineHeight: 22, color: colors.onSurfaceVariant }}>{excerpt}</Text>
                    </View>
                  </View>
                ) : null}
              </View>
            );
          }) : null}
        </View>
      )}
    </View>
  );
}

/** Drawn again only when its own message, choices, fade or `version` change, not on every update of the chat around it. */
export const ChatResponse = memo(ChatResponseView, (a, b) => a.message === b.message && a.choices === b.choices && a.faded === b.faded && a.version === b.version && a.seen === b.seen);
