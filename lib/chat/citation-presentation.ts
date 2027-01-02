/** Presentation only: preserve source identity and factual content. */
export type DisplayCitation = {
  id?: number;
  documentTitle: string;
  section: string;
  excerpt?: string;
};

export function unwrapExcerpt(text: string): string {
  // PDF extraction often inserts a line break after every word/visual line.
  // Keep paragraph breaks and explicit list entries, but join prose with spaces.
  const paragraphs = text.replace(/\r\n?/g, "\n").replace(/\u2028/g, "\n").replace(/\u2029/g, "\n\n").split(/\n[ \t]*\n+/).map((paragraph) =>
    paragraph.trim().split("\n").map((line) => line.trim()).filter(Boolean)
      .reduce((result, line) => result + (result ? (/^(?:[-*•]|\d+[.)])\s/.test(line) ? "\n" : " ") : "") + line, "")
  ).filter(Boolean);
  const result: string[] = [];
  const isolatedWord = (paragraph: string) => /^\S+$/.test(paragraph) && !/^(?:[-*•]|\d+[.)])$/.test(paragraph);
  for (let index = 0; index < paragraphs.length;) {
    let end = index;
    while (end < paragraphs.length && isolatedWord(paragraphs[end])) end++;
    // Some PDF extractors put blank lines between EVERY word. Three or more
    // isolated-word blocks form an extraction run, not useful paragraph breaks.
    // Leave ordinary paragraph boundaries and explicit list entries intact.
    if (end - index >= 3) {
      result.push(paragraphs.slice(index, end).join(" "));
      index = end;
    } else {
      result.push(paragraphs[index]);
      index++;
    }
  }
  return result.join("\n\n");
}

function literal(text: string): string {
  return text.replace(/\\([\\`*_{}\[\]<>#|])/g, "$1").replace(/\s+/g, " ").trim();
}

export function answerWithoutSourceList(text: string, citations: DisplayCitation[]): string {
  if (!citations.length) return text;
  const match = /(?:^|\n)[ \t]*(?:Sources|Pinagmulan):[ \t]*\n([\s\S]*)$/i.exec(text);
  if (!match) return text;
  const rows = match[1].split("\n").map((line) => line.trim()).filter(Boolean);
  // Only hide a source-only tail that exactly matches the structured cards.
  // An unexpected note or unmatched citation stays visible instead of being lost.
  const expected = new Set(citations.map((c, index) => literal(
    `[${c.id ?? index + 1}] ${c.documentTitle}${c.section ? ", " + c.section : ""}`
  )));
  if (!rows.length || !rows.every((line) => expected.has(literal(line)))) return text;
  return text.slice(0, match.index).trimEnd();
}

/** The mobile screen uses Bagong Chat instead of an in-answer menu footer. */
export function answerForDisplay(text: string, citations: DisplayCitation[]): string {
  return answerWithoutSourceList(text, citations).split("\n").filter((line) =>
    !/^\s*(?:Back to categories:\s*Menu(?:\s*\/\s*Mga Paksa)?|Bumalik sa mga kategorya:\s*Mga Paksa)\s*$/i.test(line)
  ).join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

export type AnswerBlock = { kind: "paragraph"; text: string } | { kind: "heading"; text: string } | { kind: "list"; rows: { label: string; text: string }[] };

export function answerBlocks(text: string): AnswerBlock[] {
  const blocks: AnswerBlock[] = [];
  let prose: string[] = [];
  const flush = () => {
    if (prose.length) blocks.push({ kind: "paragraph", text: prose.join(" ") });
    prose = [];
  };
  for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trim();
    if (!line) { flush(); continue; }
    // A title: "# Heading", a line that is all **bold**, or a short lead-in ending with a colon and followed by a list.
    const title = /^#{1,4}\s+(.+)$/.exec(line) ?? /^\*\*([^*]+?)\*\*:?$/.exec(line);
    if (title) { flush(); blocks.push({ kind: "heading", text: title[1].replace(/:$/, "") }); continue; }
    const row = /^(\d+[.)]|[-*•])\s+(.+)$/.exec(line);
    if (row) {
      flush();
      const previous = blocks[blocks.length - 1];
      const item = { label: row[1], text: row[2] };
      if (previous?.kind === "list") previous.rows.push(item);
      else blocks.push({ kind: "list", rows: [item] });
    } else prose.push(line);
  }
  flush();
  // A short paragraph ending with a colon that introduces a list reads as a title of that list.
  return blocks.map((block, index) => block.kind === "paragraph" && /:$/.test(block.text) && block.text.length <= 60 && blocks[index + 1]?.kind === "list"
    ? { kind: "heading" as const, text: block.text.slice(0, -1) } : block);
}

/** A question compared without case, punctuation or spacing. */
export const sameText = (text: string) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/** Which of the offered choices are already written in the answer itself, as list rows? Those are shown once, in the answer. */
export function choicesInAnswer(answer: string, choices: string[]): Set<string> {
  const written = new Set(answerBlocks(answer).flatMap((block) => block.kind === "list" ? block.rows.map((row) => sameText(row.text)) : []));
  return new Set(choices.filter((choice) => written.has(sameText(choice))));
}

/** A document file name as a reader would say it: no ".pdf", underscores and dashes as spaces. */
export function sourceName(title: string): string {
  return title.replace(/\.(pdf|docx?|txt)$/i, "").replace(/[_]+/g, " ").replace(/\s{2,}/g, " ").trim() || title;
}

const LOCATOR = /\b(?:(?:Section|Sec\.|Article|Art\.)\s*(?:No\.?\s*)?(?:\d+[A-Za-z]?(?:\.\d+)*|[IVXLC]+)|(?:Ordinance|Resolution|Executive Order|Memorandum Circular)\s*(?:No\.?\s*)?[\dA-Za-z][\w.\-/]*(?:,?\s*(?:Series|s\.)\s*(?:of\s*)?\d{4})?)/i;

/** Where in the document an excerpt comes from, read from the excerpt's own words: "Section 5", "Article III", "Ordinance No. 12, Series of 2019".
 *  Empty when the excerpt names nothing. The first such mention is used, because an excerpt starts at its own section. Done once per source, when it is opened or listed. */
export function sourceLocator(excerpt?: string): string {
  if (!excerpt) return "";
  const head = excerpt.slice(0, 400);
  const found = head.match(LOCATOR);
  if (!found) return "";
  let label = found[0].replace(/\s+/g, " ").replace(/[,.;:]+$/, "").trim()
  label = label.replace(/\b(section|article|ordinance|resolution|executive order|memorandum circular|series)\b/gi, (word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase()).replace(/\bNO\./g, "No.");
  // Only a Section or Article carries a title of its own; for an ordinance or resolution the words after the number are body text.
  if (!/^(?:section|sec\.|article|art\.)/i.test(label)) return label;
  const rest = head.slice((found.index ?? 0) + found[0].length).match(/^[ \t]*[.:\-–—)]*[ \t]*([A-Za-z][^\n.:]{2,40})/);
  const title = rest ? rest[1].trim() : "";
  if (!title) return label;
  return `${label} · ${title === title.toUpperCase() ? title.charAt(0) + title.slice(1).toLowerCase() : title}`;
}

const FILLER = new Set(["ang", "ng", "sa", "ba", "po", "mga", "na", "at", "ay", "ko", "ako", "ito", "the", "a", "an", "of", "is", "are", "do", "does", "to", "for", "in", "on", "and", "what", "ano", "paano", "how", "can", "i", "my"]);
const wordsOf = (text: string) => sameText(text).split(" ").filter((word) => word.length > 1 && !FILLER.has(word));

/** The same question, or the same one in other words? Equal after tidying, or the words that carry meaning overlap by three quarters. No topic list is involved. */
export function similarQuestion(a: string, b: string): boolean {
  if (sameText(a) === sameText(b)) return true;
  const one = new Set(wordsOf(a)), two = new Set(wordsOf(b));
  if (!one.size || !two.size) return false;
  let shared = 0;
  one.forEach((word) => { if (two.has(word)) shared++; });
  // Also the same when one is the short form of the other. An earlier question of any length inside a longer one ("magkano clearance" inside
  // "Magkano ang bayad sa barangay clearance?") counts, and so does a one-word earlier question ("requirements?") that the longer one answers.
  const oldIsShort = one.size <= two.size;
  const covered = shared === (oldIsShort ? one.size : two.size);
  return shared / Math.max(one.size, two.size) >= 0.75 || (covered && (shared >= 2 || oldIsShort));
}

/** A list in an answer that is made only of questions is a list of choices. */
export const isQuestionList = (rows: { text: string }[]) => rows.length > 0 && rows.every((row) => /\?\s*$/.test(row.text.trim()));

/** The question rows of an answer that are worth showing: those not already offered or asked earlier in the chat (`seen`). */
export function freshQuestionRows(answer: string, seen: string[]): string[] {
  return answerBlocks(answer).flatMap((block) => block.kind === "list" && isQuestionList(block.rows) ? block.rows.map((row) => row.text.trim()) : [])
    .filter((row) => !seen.some((old) => similarQuestion(old, row)));
}

/** Every question row an answer wrote, fresh or not, to remember what was offered. */
export function allQuestionRows(answer: string): string[] {
  return answerBlocks(answer).flatMap((block) => block.kind === "list" && isQuestionList(block.rows) ? block.rows.map((row) => row.text.trim()) : []);
}
