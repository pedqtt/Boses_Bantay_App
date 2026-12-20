"""Thin adapter: local menus first, document retrieval only for answer decisions."""
import re

from chat import ChatEvent, UNKNOWN, stream_answer
from chat_runtime import runtime_logger
from guide_schema import FRIENDLY_ERROR
import kb_retrieval
from menu_flow import load_kb, localized, remember_answer, category_menu, push, find_topic, detail_menu


def _unique_suggestions(items, limit=2):
    unique = []
    seen = set()
    for item in items or ():
        if not isinstance(item, str) or not item.strip():
            continue
        label = re.sub(r"\s+", " ", item).strip()
        key = re.sub(r"[^\w\s]", "", label.casefold())
        key = " ".join(key.split())
        if key and key not in seen:
            seen.add(key)
            unique.append(label)
        if len(unique) >= limit:
            break
    return unique


def stream_menu_answer(decision, state, database=None, models=None, kb=None, session_context=None, on_stream_event=None):
    kb = kb or load_kb()
    if decision.kind != 'answer':
        yield ChatEvent('text', decision.text)
        yield ChatEvent('done', sources=decision.sources, suggestions=decision.suggestions)
        return
    sources = ()
    suggestions = ()
    answer = ''
    try:
        for event in stream_answer(decision.query, database, models, language=decision.language, response_mode=decision.mode, session_context=session_context, on_stream_event=on_stream_event):
            if event.kind == 'text':
                answer += event.text
            elif event.kind == 'done':
                sources = event.sources
                suggestions = event.suggestions
        if answer == UNKNOWN:
            state.last_related_topics = []
            missing = {
                'english': "Sorry, I couldn't find that information in the available files. Please confirm with the Barangay Hall.",
                'tagalog': 'Paumanhin po, wala akong mahanap na impormasyong iyan sa mga available na file. Kumpirmahin po sa Barangay Hall.',
                'taglish': 'Sorry po, hindi ko mahanap ang information na iyan sa available files. Paki-confirm sa Barangay Hall.',
            }
            smart = kb_retrieval.suggest_for(decision.query, decision.language, database, models)
            if smart:
                hint = {'english': 'Maybe you meant one of these:', 'tagalog': 'Baka isa ito sa hinahanap mo:', 'taglish': 'Baka isa ito sa hinahanap mo:'}[decision.language]
                state.current_step = 'answer'
                state.last_related_topics = list(smart)
                answer = missing[decision.language] + '\n\n' + hint
                remember_answer(state, answer)
                yield ChatEvent('text', answer)
                yield ChatEvent('unanswered')
                yield ChatEvent('done', suggestions=tuple(smart))
                return
            topic = find_topic(kb, state)
            if topic and (state.history or state.last_answer_topic_id):
                name = localized(topic['name'], decision.language)
                label = {'english': f"I couldn't verify that detail about {name} in the available files. You may confirm it with the Barangay Hall. Which part would you like to check?", 'tagalog': f'Wala akong makitang suportadong detalye tungkol dito sa {name}. Maaaring kumpirmahin sa Barangay Hall. Aling bahagi ang gusto ninyong linawin?', 'taglish': f'Hindi ko ma-verify ang detail na iyon tungkol sa {name}. Puwedeng i-confirm sa Barangay Hall. Aling part ang gusto ninyong i-check?'}[decision.language]
                state.current_step = 'detail'
                answer = label + '\n\n' + detail_menu(kb, state)
            else:
                push(state)
                state.current_step = 'categories'
                state.selected_category = state.selected_topic = state.selected_detail = None
                answer = missing[decision.language] + '\n\n' + category_menu(kb, state)
            yield ChatEvent('text', answer)
            yield ChatEvent('unanswered')
            yield ChatEvent('done')
            return
        # The generator enforces concise prose. Do not truncate a validated
        # answer here: it can remove a conflicting claim or orphan its citation.
        source_parts = re.split(r'(?m)^(Sources|Pinagmulan):\s*$', answer, maxsplit=1)
        answer = source_parts[0].rstrip()
        if len(source_parts) == 3:
            answer += '\n\n' + source_parts[1] + ':\n\n' + source_parts[2].strip()
        if suggestions:
            answer = re.sub(r'(?ims)^\s*(?:related topics|mga kaugnay na paksa|mga puwede pang itanong|mga puwedeng itanong)\s*:\s*.*?(?=\n\s*(?:Sources|Pinagmulan)\s*:|$)', '', answer).strip()
        related = kb_retrieval.related_for(sources, decision.language, database, skip=(decision.query,), limit=3)
        suggestions = tuple(related) if related else tuple(_unique_suggestions(suggestions))
        state.last_related_topics = list(suggestions)
        remember_answer(state, answer, sources)
        yield ChatEvent('text', answer)
        yield ChatEvent('done', sources=sources, suggestions=suggestions)
    except Exception:
        runtime_logger().exception('menu_answer_failed')
        answer = FRIENDLY_ERROR[decision.language] + '\n\n' + localized(kb['back_option'], decision.language)
        remember_answer(state, answer)
        yield ChatEvent('text', answer)
        yield ChatEvent('done')
