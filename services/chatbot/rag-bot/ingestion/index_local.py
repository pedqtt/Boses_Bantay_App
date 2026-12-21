"""Temporary local index (JSON + numpy) for scoring the new design without touching Supabase."""
import json
import math
import re
from pathlib import Path

import numpy as np

import config
from .verify import norm
from . import facts as facts_mod

KIND_BOOST = {'question': 1.25, 'summary': 1.0, 'piece': 1.0, 'fact': 1.0}
PREFIX_DOC = 'search_document: '
PREFIX_QUERY = 'search_query: '


def embed(models, texts, prefix):
    vectors = []
    for i in range(0, len(texts), 16):
        result = models.embed(model=config.EMBED_MODEL, input=[prefix + t for t in texts[i:i + 16]], truncate=False, keep_alive=config.EMBED_KEEP_ALIVE)
        vectors.extend(result.embeddings)
    return np.array(vectors, dtype=np.float32)


def build(documents, models, path):
    """documents: list of (BuiltDocument, enrichments dict ord -> enrichment). Writes path (.json) and path.npy."""
    sections, units = [], []
    for built, enrich in documents:
        for s in built.sections:
            sid = len(sections)
            sections.append({'id': sid, 'source': built.source, 'title': built.title, 'heading': s['heading'],
                             'header': s['context_header'], 'content': s['content'], 'weight': s['search_weight'],
                             'pages': s['pages'], 'is_sample': built.is_sample})
            e = enrich.get(s['ord']) or {}
            for piece in s['pieces']:
                units.append({'section': sid, 'kind': 'piece', 'text': s['context_header'] + '\n' + piece})
            if e.get('summary'):
                units.append({'section': sid, 'kind': 'summary', 'text': e['summary']})
            if e.get('facts') and facts_mod.units_enabled():
                for line in facts_mod.fact_lines(s['heading'], e['facts']):
                    units.append({'section': sid, 'kind': 'fact', 'text': line})
            for q in e.get('questions', []):
                units.append({'section': sid, 'kind': 'question', 'text': q['text']})
    vectors = embed(models, [u['text'] for u in units], PREFIX_DOC)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    path = Path(path)
    path.write_text(json.dumps({'sections': sections, 'units': units}, ensure_ascii=False), encoding='utf-8')
    np.save(str(path) + '.npy', vectors)


class LocalIndex:
    def __init__(self, path):
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        self.sections, self.units = data['sections'], data['units']
        self.vectors = np.load(str(path) + '.npy')
        self.unit_words = [set(norm(u['text']).split()) for u in self.units]

    def search_variants(self, models, question, sections=4):
        """Fuse the resident's wording with the English-concept and two-part variants (existing query planner)."""
        from retrieval_pipeline import variant_plan
        plan = variant_plan(question)
        if len(plan) == 1:
            return self.search(models, question, sections)
        sections = sections + 2  # compare questions need evidence from two places
        merged = {}
        for text, weight in plan:
            for rank, (sec, sim) in enumerate(self.search(models, text, sections=6), 1):
                score, best = merged.get(sec['id'], (0.0, 0.0))
                merged[sec['id']] = (score + weight / (5 + rank), max(best, sim))
        top = sorted(merged.items(), key=lambda kv: -kv[1][0])[:sections]
        return [(self.sections[sid], sim) for sid, (_, sim) in top]

    def search(self, models, question, sections=4, k=5, kinds=None):
        qv = embed(models, [question], PREFIX_QUERY)[0]
        qv /= np.linalg.norm(qv)
        sims = self.vectors @ qv
        words = {w for w in norm(question).split() if len(w) >= 4}
        lex = np.array([len(words & uw) / max(1, len(words)) for uw in self.unit_words])
        vec_rank = np.argsort(-sims)[:40]
        lex_rank = [i for i in np.argsort(-lex)[:40] if lex[i] > 0]
        score = {}
        for rank, i in enumerate(vec_rank, 1):
            score[i] = score.get(i, 0) + 1 / (k + rank)
        for rank, i in enumerate(lex_rank, 1):
            score[i] = score.get(i, 0) + 1 / (k + rank)
        best = {}
        for i, sc in score.items():
            u = self.units[i]
            if kinds and u['kind'] not in kinds:
                continue
            sec = self.sections[u['section']]
            s = sc * sec['weight'] * KIND_BOOST.get(u['kind'], 1.0)
            if s > best.get(u['section'], (0, 0))[0]:
                best[u['section']] = (s, float(sims[i]))
        top = sorted(best.items(), key=lambda kv: -kv[1][0])[:sections]
        return [(self.sections[sid], sim) for sid, (_, sim) in top]
