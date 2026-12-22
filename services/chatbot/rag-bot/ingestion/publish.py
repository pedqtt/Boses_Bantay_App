"""Stage 7: save a built document as a new DRAFT version in the kb_ tables. Publishing is a separate staff step.

Needs a database client that may write (the Web Admin document service uses its server-side credentials).
Nothing here becomes visible to residents until kb_publish_version() runs.
"""
import hashlib
import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import config
from . import enrich as enrich_mod
from . import translate as translate_mod
from . import facts as facts_mod, verify
from .index_local import embed, PREFIX_DOC
from .parse import load_units
from .pipeline import build_document, PIPELINE_VERSION

LANG = {'english': 'en', 'tagalog': 'tl', 'taglish': 'taglish'}


def _vec(v):
    return [float(x) for x in v]


def _fee(text):
    import re
    m = re.search(r'(\d[\d,]*(?:\.\d+)?)', text or '')
    return float(m.group(1).replace(',', '')) if m else None


def enrich_section_with_facts(section, models, title):
    """The AI step for one section: summaries, questions and a draft card, then quote-checked facts that complete the card
    and list any amount or time no fact covers. Every card value is checked against the section again at the end."""
    use_facts = facts_mod.enabled()
    e = enrich_mod.enrich_section(section, models, title)  # cards from facts alone scored lower (fee precision 82% vs 95%), so both are kept
    e['card'], e['card_errors'] = verify.clean_card(e.get('card'), section['content'])
    e['facts'], e['uncovered'] = [], []
    if use_facts and not e.get('error'):
        try:
            accepted, _rejected, info = facts_mod.extract(section, models, title)
        except Exception as error:
            info, accepted = {'error': type(error).__name__}, []
        if not info.get('error'):
            e['facts'], e['uncovered'] = accepted, info.get('uncovered_figures', [])
            e['card'], more = verify.clean_card(facts_mod.complete_card(e['card'], accepted, section), section['content'])
            e['card_errors'] = e['card_errors'] + more
            if accepted and facts_mod.tagalog_enabled() and not translate_mod.enabled():
                try:
                    text, notes = enrich_mod.tagalog_from_facts(section, accepted, models, title, e.get('summary') or '')
                except Exception:
                    text, notes = '', []
                if text and len(notes) <= len(e.get('tl_warnings') or []) + (0 if e.get('summary_tl') else 99):
                    e['summary_tl'], e['tl_warnings'] = text, notes  # keep whichever Tagalog draft has fewer problems
    if translate_mod.enabled() and not e.get('error'):
        try:
            text, notes = enrich_mod.translated_tagalog(section, models, title, summary=e.get('summary') or '', facts=e.get('facts') or [])
        except Exception:
            text, notes = '', []
        if text:
            e['summary_tl'], e['tl_warnings'] = text, notes
        else:  # keep the AI model's own Tagalog if there is one, and say so
            e['tl_warnings'] = (e.get('tl_warnings') or []) + ['The translator did not give a usable summary' + ('; this one is from the AI model.' if e.get('summary_tl') else '; write one or leave it out.')]
    return e


def previous_work(database, doc_id):
    """What staff already reviewed in the document's current (or latest) version, keyed by section content hash.
    An unchanged section keeps its summaries, questions, facts, card and approvals, so re-uploads only need review of what changed."""
    try:
        doc = database.table('kb_documents').select('current_version_id').eq('id', doc_id).limit(1).execute().data
        version_id = (doc[0].get('current_version_id') if doc else None)
        if not version_id:
            last = database.table('kb_document_versions').select('id').eq('document_id', doc_id).eq('status', 'ready') \
                .order('version_no', desc=True).limit(1).execute().data
            version_id = last[0]['id'] if last else None
        if not version_id:
            return {}
        report = (database.table('kb_document_versions').select('parse_report').eq('id', version_id).limit(1).execute().data or [{}])[0].get('parse_report') or {}
        sections = database.table('kb_sections').select('id,content_hash,summary').eq('version_id', version_id).execute().data or []
        units = database.table('kb_search_units').select('section_id,kind,language,content,review_state').eq('version_id', version_id).execute().data or []
        cards = database.table('kb_cards').select('section_id,service_name,fee_note,office_hours,processing_time,requirements,steps,office,status') \
            .eq('version_id', version_id).execute().data or []
    except Exception:
        return {}  # carrying work forward is a saving, never a reason for an upload to fail
    out = {}
    for sec in sections:
        mine = [u for u in units if u['section_id'] == sec['id']]
        tl = next((u for u in mine if u['kind'] == 'summary' and u.get('language') == 'tl'), None)
        card = next((c for c in cards if c['section_id'] == sec['id'] and c['status'] != 'retired'), None)
        out[sec['content_hash']] = {
            'summary': sec.get('summary') or '',
            'summary_tl': tl['content'] if tl else '', 'tl_state': (tl or {}).get('review_state') or 'auto',
            'questions': [{'language': {'en': 'english', 'tl': 'tagalog', 'taglish': 'taglish'}.get(u.get('language'), 'english'), 'text': u['content']}
                          for u in mine if u['kind'] == 'question'],
            'card': ({'service_name': card['service_name'], 'fee': card.get('fee_note'), 'office_hours': card.get('office_hours'),
                      'processing_time': card.get('processing_time'), 'requirements': card.get('requirements') or [],
                      'steps': card.get('steps') or [], 'office': card.get('office')} if card else None),
            'card_status': (card or {}).get('status') or 'draft',
            'facts': (report.get('facts') or {}).get(sec['id']) or [], 'uncovered': (report.get('uncovered') or {}).get(sec['id']) or [],
            'tl_warnings': (report.get('tagalog') or {}).get(sec['id']) or [], 'carried': True}
    return out


def index_document(database, models, filename, data, title=None, doc_type=None, enrich=True, progress=None):
    """Parse, clean, split, label, enrich, embed and store. Returns a review summary (ids, counts, warnings)."""
    note = progress or (lambda stage, pct: None)
    suffix = Path(filename).suffix.lower()
    note('parse', 5)
    with TemporaryDirectory() as directory:
        path = Path(directory) / ('upload' + suffix)
        path.write_bytes(data)
        units = load_units(path)
    built = build_document(filename, units, title=title)
    if not built.sections:
        raise ValueError('No readable text was found in this file. Scanned PDFs need a text copy.')
    sha = hashlib.sha256(data).hexdigest()

    existing = database.table('kb_documents').select('id').eq('title', built.title).limit(1).execute().data
    if existing:
        doc_id = existing[0]['id']
        last = database.table('kb_document_versions').select('version_no').eq('document_id', doc_id).order('version_no', desc=True).limit(1).execute().data
        version_no = (last[0]['version_no'] + 1) if last else 1
        carried = previous_work(database, doc_id)
    else:
        carried = {}
        doc_id = str(uuid.uuid4())
        version_no = 1
        database.table('kb_documents').insert({'id': doc_id, 'title': built.title, 'doc_type': doc_type or suffix.lstrip('.'),
                                               'is_sample': built.is_sample, 'status': 'draft'}).execute()
    version_id = str(uuid.uuid4())
    storage_path = f'{doc_id}/{version_no}/{sha}{suffix}'
    database.table('kb_document_versions').insert({
        'id': version_id, 'document_id': doc_id, 'version_no': version_no, 'storage_path': storage_path, 'file_sha256': sha,
        'mime_type': 'application/pdf' if suffix == '.pdf' else 'text/plain', 'page_count': len(units),
        'pipeline_version': PIPELINE_VERSION, 'embedding_model': config.EMBED_MODEL, 'parse_report': {'warnings': built.warnings},
        'status': 'processing'}).execute()
    try:
        database.storage.from_('kb-originals').upload(storage_path, data, {'content-type': 'application/octet-stream', 'upsert': 'true'})
    except Exception as error:  # keeping the original is best effort; indexing still works without it
        built.warnings.append(f'Original file was not stored ({type(error).__name__}).')

    section_rows, texts, meta, cards, cards_expected = [], [], [], [], 0
    tl_warnings, enrich_errors, facts_by_section, uncovered = {}, {}, {}, {}
    tl_states, card_states, carried_count = {}, {}, 0
    total = len(built.sections)
    for position, s in enumerate(built.sections):
        note('enrich', 10 + int(60 * position / total))
        sid = str(uuid.uuid4())
        e = {}
        if enrich and not s['is_boilerplate'] and s['content_hash'] in carried:
            e = carried[s['content_hash']]  # unchanged since the reviewed version: keep its work and approvals
            tl_states[sid], card_states[sid] = e['tl_state'], e['card_status']
            carried_count += 1
        elif enrich and not s['is_boilerplate']:
            try:
                e = enrich_section_with_facts(s, models, built.title)
            except Exception as error:  # never silent: staff see which sections have no summary, questions or card
                e = {'error': type(error).__name__}
            if e.get('error'):
                enrich_errors[sid] = 'The AI step failed for this section (' + str(e['error']) + '); it has no summary, example questions or card. Upload again to retry.'
        first, last = (s['pages'] or [None])[0], (s['pages'] or [None])[-1]
        section_rows.append({'id': sid, 'version_id': version_id, 'ord': s['ord'], 'heading': s['heading'], 'heading_path': [s['heading']],
                             'content': s['content'], 'context_header': s['context_header'], 'summary': e.get('summary') or None,
                             'page_start': first, 'page_end': last, 'is_boilerplate': s['is_boilerplate'],
                             'search_weight': s['search_weight'], 'content_hash': s['content_hash']})
        for piece in s['pieces']:
            texts.append(s['context_header'] + '\n' + piece)
            meta.append((sid, 'piece', None, s['search_weight']))
        if e.get('summary'):
            texts.append(e['summary'])
            meta.append((sid, 'summary', None, s['search_weight']))
        if e.get('summary_tl'):  # approved together with the version; staff see and can edit it in the review screen
            texts.append(e['summary_tl'])
            meta.append((sid, 'summary', 'tl', s['search_weight']))
        if e.get('facts') and facts_mod.units_enabled():
            for line in facts_mod.fact_lines(s['heading'], e['facts']):
                texts.append(line)
                meta.append((sid, 'fact', 'en', s['search_weight']))
        if e.get('facts'):
            facts_by_section[sid] = [{k: f.get(k) for k in ('type', 'value', 'applies_to', 'quote')} for f in e['facts']]
        if e.get('uncovered'):
            uncovered[sid] = e['uncovered']
        if e.get('tl_warnings'):
            tl_warnings[sid] = e['tl_warnings']
        for q in e.get('questions', []):
            texts.append(q['text'])
            meta.append((sid, 'question', LANG.get(q.get('language')), s['search_weight']))
        if e.get('card'):
            cards.append((sid, e['card']))
    note('embed', 75)
    database.table('kb_sections').insert(section_rows).execute()
    vectors = embed(models, texts, PREFIX_DOC)
    unit_rows = [{'id': str(uuid.uuid4()), 'section_id': sid, 'version_id': version_id, 'kind': kind, 'language': lang, 'content': text,
                  'embedding': _vec(v), 'search_weight': weight, 'is_live': False,
                  'review_state': tl_states.get(sid, 'auto') if (kind == 'summary' and lang == 'tl') else 'auto'}
                 for (sid, kind, lang, weight), text, v in zip(meta, texts, vectors)]
    for i in range(0, len(unit_rows), 100):
        database.table('kb_search_units').insert(unit_rows[i:i + 100]).execute()
    if cards:
        card_vectors = embed(models, [c['service_name'] for _, c in cards], PREFIX_DOC)
        database.table('kb_cards').insert([{
            'id': str(uuid.uuid4()), 'document_id': doc_id, 'version_id': version_id, 'section_id': sid, 'service_name': c['service_name'],
            'fee_amount': _fee(c.get('fee')), 'fee_note': c.get('fee'), 'office_hours': c.get('office_hours'),
            'processing_time': c.get('processing_time'), 'requirements': c.get('requirements') or [], 'steps': c.get('steps') or [],
            'office': c.get('office'), 'status': card_states.get(sid, 'draft'), 'embedding': _vec(v)} for (sid, c), v in zip(cards, card_vectors)]).execute()
    questioned = {sid for sid, kind, _, _ in meta if kind == 'question'}
    body = [r for r in section_rows if not r['is_boilerplate']]
    # Share of body sections the AI step fully handled: no error, a summary and example questions.
    health = round(sum(r['id'] in questioned and bool(r['summary']) and r['id'] not in enrich_errors for r in body) / len(body), 2) if (body and enrich) else None
    database.table('kb_document_versions').update({'status': 'ready', 'health_score': health,
                                                 'parse_report': {'warnings': built.warnings, 'tagalog': tl_warnings, 'enrich_errors': enrich_errors,
                                                                  'facts': facts_by_section, 'uncovered': uncovered, 'carried_sections': carried_count}}).eq('id', version_id).execute()
    note('done', 100)
    return {'document_id': doc_id, 'version_id': version_id, 'version_no': version_no, 'title': built.title, 'is_sample': built.is_sample,
            'sections': len(section_rows), 'carried_sections': carried_count, 'search_units': len(unit_rows), 'draft_cards': len(cards), 'health_score': health,
            'warnings': built.warnings + ([f'{len(enrich_errors)} section(s) failed the AI step; see the review screen.'] if enrich_errors else [])}


def publish(database, version_id):
    database.rpc('kb_publish_version', {'p_version_id': version_id}).execute()


def rollback(database, document_id):
    database.rpc('kb_rollback', {'p_document_id': document_id}).execute()
