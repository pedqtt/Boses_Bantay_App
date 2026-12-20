"""Stage 4: whole sections for the model, small pieces for search, each with a context header."""
import hashlib
import re

SECTION_MAX = 2500
PIECE_TARGET = 320


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def sentences(text):
    parts = []
    for block in re.split(r'\n+', text):
        block = block.strip()
        if not block:
            continue
        # Lines that look like list items or table rows stay whole.
        if len(block) < 200 or ':' in block[:60]:
            parts.append(block)
            continue
        parts.extend(s.strip() for s in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9(₱"])', block) if s.strip())
    return parts


def split_long(text, limit=SECTION_MAX):
    """Split an over-long section at paragraph or sentence ends, never mid-word."""
    if len(text) <= limit:
        return [text]
    out, current = [], ''
    for sentence in sentences(text):
        if current and len(current) + len(sentence) + 1 > limit:
            out.append(current.strip())
            current = ''
        current += sentence + '\n'
    if current.strip():
        out.append(current.strip())
    return out


def pieces(text, target=PIECE_TARGET):
    """Groups of 1-3 sentences, about `target` characters, for precise search."""
    out, group = [], []
    for sentence in sentences(text):
        group.append(sentence)
        if len(' '.join(group)) >= target or len(group) == 3:
            out.append(' '.join(group))
            group = []
    if group:
        if out and len(' '.join(group)) < 80:
            out[-1] += ' ' + ' '.join(group)
        else:
            out.append(' '.join(group))
    return out
