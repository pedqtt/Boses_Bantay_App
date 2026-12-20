"""Bounded, configurable bilingual query preparation; no facts or model calls."""
import json
import math
import os
import re
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=1)
def glossary():
    path=Path(os.getenv('BB_RETRIEVAL_GLOSSARY',str(Path(__file__).with_name('retrieval_glossary.json'))))
    data=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data.get('shorthand'),dict) or not isinstance(data.get('concepts'),list):
        raise ValueError('Invalid retrieval glossary')
    return data

def normalize_message(message):
    replacements=glossary()['shorthand']
    # Lowercase shorthand only: do not rewrite official acronyms, names or numbers.
    return re.sub(r'\b[\w-]+\b',lambda match:replacements.get(match[0],match[0]) if match[0].islower() else match[0],message)

def query_variants(question):
    return [text for text,_ in variant_plan(question)]

def variant_plan(question):
    """Search variants with fusion weights: resident wording 1, English concept terms 2, question parts 0.5."""
    standalone=normalize_message(question)
    folded=standalone.casefold()
    matched=[concept for concept in glossary()['concepts'] if any(re.search(r'(?<!\w)'+re.escape(alias)+r'(?!\w)',folded) for alias in concept['aliases'])]
    parts=question_parts(standalone)
    if not matched:return [(standalone,1.0),*[(part,.5) for part in parts]]
    # Search-only expansion. These labels are never answer evidence.
    original_terms=set(re.findall(r'[a-z0-9]+',folded))
    expansions=[]
    for concept in matched:
        for phrase in (concept['english'],concept['tagalog']):
            key=' '.join(re.findall(r'[a-z0-9]+',phrase.casefold()))
            if key and not all(term in original_terms for term in key.split()) and phrase not in expansions:
                expansions.append(phrase)
    expanded=standalone+'\nSearch terms: '+'; '.join(expansions) if expansions else standalone
    # Preserve the resident wording and add only distinct search terms in one request.
    # An English-only variant of the matched concepts lets the English-centric embedding
    # find English passages for Tagalog/Taglish wording (search only, never evidence).
    english=' '.join(concept['english'] for concept in matched)
    from chat_runtime import fallback_language
    extra=[english] if english and fallback_language(standalone)!='english' else []
    return [(expanded[:4000],1.0),*[(text,2.0) for text in extra],*[(part,.5) for part in parts]]

QUESTION_WORDS=r'(?:what|when|where|which|who|how|is|are|can|does|do|ano|anong|kailan|saan|sino|paano|magkano|ilan|ilang|gaano|puwede|pwede|may)'
def question_parts(question):
    """Two-part questions ("X, and what is Y?") as separate searches so each part finds its own passage."""
    if len(question)>300:return []
    pieces=re.split(r'(?:,\s*|\s+)(?:and|at|tsaka|saka|pati)\s+(?='+QUESTION_WORDS+r'\b)',question.strip(),maxsplit=1,flags=re.I)
    if len(pieces)!=2 or any(len(re.findall(r'\w{3,}',piece))<2 for piece in pieces):return []
    return [piece.strip(' ,?')+'?' for piece in pieces]

def ngrams(text):
    words=re.findall(r'[^\W_]+',text.casefold())
    return {word[i:i+3] for word in words for i in range(max(0,len(word)-2))}

# Small k: with a few dozen chunks, a top hit in one variant must beat a weak
# 'hub' chunk that appears low in every variant (k=60 is meant for long lists).
RRF_K=max(1,int(os.getenv('RRF_K','5')))

def rank_passages(lists,question,limit,weights=None):
    """RRF plus a small morphology tie-break; not a cross-encoder score."""
    passages,scores={},{}
    for index,results in enumerate(lists):
        weight=weights[index] if weights else 1.0
        seen=set()
        for rank,passage in enumerate(results,1):
            key=passage.source_id
            if key in seen:continue
            seen.add(key);passages.setdefault(key,passage)
            scores[key]=scores.get(key,0)+weight/(RRF_K+rank)
    candidates=sorted(scores,key=lambda key:-scores[key])[:30]
    terms=ngrams(question)
    def score(key):
        overlap=len(terms & ngrams(passages[key].content))/max(1,len(terms))
        return scores[key]+.002*overlap
    return [passages[key] for key in sorted(candidates,key=lambda key:-score(key))[:limit]]
