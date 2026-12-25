"""Turns documents into search passages. One passage = one section (or part of a long one), and every passage starts with
[document title > article > section], so it still says what it is about when it is read alone. Nothing here is tied to a
particular document: headings are found by their form (markdown #, Article/Section N, numbered titles, ALL-CAPS lines, Q:)."""
import os, re
from collections import Counter
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

MAX, OVERLAP, SMALL = 900, 120, 120
_MD = re.compile(r"^(#{1,6})\s+(.+)")
_PART = re.compile(r"^(?:ARTICLE|CHAPTER|TITLE|PART|ARTIKULO|KABANATA|BAHAGI)\s+(?:[IVXLC]+|\d+)\b", re.I)
_SEC = re.compile(r"^(?:SECTION|SEC\.?|SEKSYON|SEK\.?)\s*\d+[A-Z]?\b", re.I)
_NUM = re.compile(r"^(\d{1,2})\.\s+([A-Z][^.;:]{2,70})$")
_QA = re.compile(r"^(?:Q|T|Tanong|Question)\s*\d*\s*[:.]\s*(.+)", re.I)
_NOISE = re.compile(r"\b(sample|testing|republic of|page \d)", re.I)


def _strip_repeated(pages):
    """Remove running headers, footers and page numbers: edge lines that come back on most pages."""
    norm = lambda l: re.sub(r"\d+", "#", re.sub(r"\s+", " ", l.strip().lower()))
    split = [[l for l in p.split("\n") if l.strip()] for p in pages]
    if len(split) < 2:
        return split
    edge = Counter(n for ls in split for n in {norm(l) for l in ls[:2] + ls[-2:]})
    bad = {n for n, c in edge.items() if c >= max(2, 0.6 * len(split))}
    return [[l for i, l in enumerate(ls) if not ((i < 2 or i >= len(ls) - 2) and norm(l) in bad)] for ls in split]


def _title(pages, source):
    for l in [l.strip(" #*") for l in pages[0].split("\n") if l.strip()][:8]:
        l = re.sub(r"\s*[-–|]?\s*page \d+.*$", "", l, flags=re.I)
        l = re.sub(r"\([^)]*\)?", "", l).strip()
        if len(l.split()) >= 3 and not _NOISE.search(l):
            return l[:100]
    return os.path.splitext(os.path.basename(source))[0].replace("_", " ")


def _short(line):
    """'Section 4. Duration. 3 minutes' -> 'Section 4. Duration'"""
    m = re.match(r"^(\S+\s*[IVXLC\d]+[A-Z]?[.:]?\s*[-–—]?\s*[^.\n]{0,80})", line)
    return re.sub(r"\s*\([^)]*\)?\s*$", "", (m.group(1) if m else line)).strip(" .:-–—")[:100]


def _headings(lines):
    """[(line index, level, title)]. Numbered titles count only if they run 1, 2, 3... once: otherwise they are list items."""
    found = []
    for i, (l, _) in enumerate(lines):
        s = l.strip()
        if m := _MD.match(s): found.append((i, 1 if len(m.group(1)) == 1 else 2, m.group(2).strip(" #*")))
        elif _PART.match(s): found.append((i, 1, _short(s)))
        elif _SEC.match(s): found.append((i, 2, _short(s)))
        elif m := _QA.match(s): found.append((i, 2, m.group(1).strip()[:120]))
    if found:
        return found
    nums = [(i, int(m.group(1)), l.strip()) for i, (l, _) in enumerate(lines) if (m := _NUM.match(l.strip()))]
    if len(nums) >= 3 and [n for _, n, _ in nums] == list(range(1, len(nums) + 1)):
        return [(i, 2, t) for i, _, t in nums]
    for i, (l, _) in enumerate(lines):
        s = l.strip()
        if 4 <= len(s) <= 70 and s == s.upper() and sum(c.isalpha() for c in s) >= 4 and s[-1] not in ".,;" and not _NOISE.search(s):
            found.append((i, 2, s))
    return found


def chunk_file(pages, source):
    """pages: list of page texts. Returns Documents with source, page (0-based) and heading."""
    if not any(p.strip() for p in pages):
        return []
    title = _title(pages, source)
    lines = [(l, n) for n, ls in enumerate(_strip_repeated(pages)) for l in ls]
    heads = _headings(lines)
    if heads and heads[0][1] == 1 and not any(h[1] == 1 for h in heads[1:]) and len(heads) > 1:
        title, first = heads[0][2][:100], heads[0][0]  # a single top heading is the document's title
        lines, heads = lines[:first] + lines[first + 1:], [(i - 1, lv, t) for i, lv, t in heads[1:]]
    sections, part = [], ""  # (part, section title, lines)
    if not heads or heads[0][0] > 0:
        sections.append(["", "", lines[:heads[0][0]] if heads else lines])
    for (i, lv, t), nxt in zip(heads, [h[0] for h in heads[1:]] + [len(lines)]):
        if lv == 1:
            part = t
        sections.append([part, "" if lv == 1 else t, lines[i:nxt]])
    merged = []
    for part, sec, ls in sections:  # sections of one article are read together, up to MAX; orphans join their neighbour
        size = lambda x: sum(len(l) + 1 for l, _ in x)
        last = merged[-1] if merged else None
        if last and size(last[2]) + size(ls) <= MAX and ((part and part == last[0]) or (last[0] == part and size(last[2]) < SMALL and not last[1])):
            last[2] += ls
            last[1] = "" if part else (sec or last[1])
        else:
            merged.append([part, sec, list(ls)])
    cut = RecursiveCharacterTextSplitter(chunk_size=MAX, chunk_overlap=OVERLAP, separators=["\n\n", "\n", ". ", " ", ""], add_start_index=True)
    out = []
    for part, sec, ls in merged:
        body = "\n".join(l.rstrip() for l, _ in ls)
        starts, pos = [], 0
        for l, n in ls:
            starts.append((pos, n)); pos += len(l.rstrip()) + 1
        pieces = cut.split_documents([Document(page_content=body)])
        for k, p in enumerate(pieces):
            page = max((s for s in starts if s[0] <= p.metadata.get("start_index", 0)), default=(0, 0))[1]
            path = " > ".join(x for x in (title, part, sec) if x) + (", continued" if k else "")
            out.append(Document(page_content=f"[{path}]\n{p.page_content.strip()}", metadata={"source": source, "page": page, "heading": part or sec or title}))
    return [d for d in out if re.search(r"\w", d.page_content.split("\n", 1)[-1])]


def chunk_all(docs):
    """docs: loader output, one Document per page."""
    files = {}
    for d in docs:
        files.setdefault(d.metadata.get("source", "?"), []).append(d.page_content)
    return [c for src, pages in files.items() for c in chunk_file(pages, src)]
