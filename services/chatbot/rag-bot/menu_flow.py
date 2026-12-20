"""Deterministic navigation. Knowledge-base JSON supplies all menu vocabulary.

This module never imports a model or database client and never provides policy facts.
"""
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import json
from pathlib import Path
import os
import re
import unicodedata
import time
import uuid

KB_PATH = Path(__file__).with_name('menu_kb.json')


@dataclass
class ChatState:
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    generation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    updated_at: float = field(default_factory=time.time)
    created_at: float = field(default_factory=time.time)
    last_answer_topic_id: str | None = None
    history: list = field(default_factory=list)
    store_version: int = 0
    current_step: str = 'categories'
    selected_category: str | None = None
    selected_topic: str | None = None
    selected_detail: str | None = None
    language: str = 'english'
    opened: bool = False
    last_answer: str = ''
    last_sources: tuple = ()
    last_related_topics: list = field(default_factory=list)
    trail: list = field(default_factory=list)

    @property
    def selected_category_id(self):
        return self.selected_category

    @selected_category_id.setter
    def selected_category_id(self, value):
        self.selected_category = value

    @property
    def selected_topic_id(self):
        return self.selected_topic

    @selected_topic_id.setter
    def selected_topic_id(self, value):
        self.selected_topic = value

    @property
    def nav_stack(self):
        return self.trail

    @nav_stack.setter
    def nav_stack(self, value):
        self.trail = value



@dataclass(frozen=True)
class MenuDecision:
    kind: str
    text: str = ''
    query: str = ''
    language: str = 'taglish'
    mode: str = 'concise'
    sources: tuple = ()
    suggestions: tuple = ()
    intent: str = 'in_scope_question'


def load_kb(path=None):
    kb = json.loads(Path(path or KB_PATH).read_text(encoding='utf-8'))
    ids = set()
    for category in kb['categories']:
        if category['id'] in ids or not category['topics']:
            raise ValueError('Categories need unique ids and at least one topic.')
        ids.add(category['id'])
        for item in [category, *category['topics']]:
            if not all(isinstance(item['name'][locale], str) and item['name'][locale].strip() for locale in ['english', 'tagalog']):
                raise ValueError('Menu names require English and Tagalog text.')
    if not ids:
        raise ValueError('The category knowledge base cannot be empty.')
    return kb


def normalized(value):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', value).casefold()))


def localized(value, language):
    return value.get(language, value['english'])


def aliases(item):
    return {normalized(value) for value in [*item['name'].values(), *item.get('aliases', [])]}


def phrase_in(phrase, message):
    return (' ' + normalized(phrase) + ' ') in (' ' + normalized(message) + ' ')


def best_matches(items, message, whole=False):
    text = normalized(message)
    words = text.split()
    ranked = []
    for item in items:
        best = (0, 0)
        for name in aliases(item):
            if name == text or (not whole and phrase_in(name, text)):
                score = (1, len(name))
            else:
                windows = [text] if whole else [' '.join(words[i:i+len(name.split())]) for i in range(len(words))]
                ratio = max((SequenceMatcher(None, name, window).ratio() for window in windows), default=0)
                score = (ratio if ratio >= .80 else 0, len(name))
            best = max(best, score)
        if best[0]:
            ranked.append((best, item))
    return [item for _, item in sorted(ranked, key=lambda pair: pair[0], reverse=True)]


def find_category(kb, state):
    return next((c for c in kb['categories'] if c['id'] == state.selected_category), None)


def find_topic(kb, state):
    category = find_category(kb, state)
    return next((t for t in category['topics'] if t['id'] == state.selected_topic), None) if category else None


def push(state):
    state.trail.append({key: getattr(state, key) for key in ['current_step', 'selected_category', 'selected_topic', 'selected_detail', 'last_answer', 'last_sources', 'last_answer_topic_id', 'last_related_topics']})
    state.trail[:] = state.trail[-16:]


def category_menu(kb, state, greeting=False, initial=False):
    lines = [kb['greeting'] if initial else localized(kb['greetings'], state.language)] if greeting else []
    lines += [f"{i}. {localized(c['name'], state.language)} ({localized(c['example'], state.language)})" for i,c in enumerate(kb['categories'], 1)]
    lines.append(localized(kb['closing'], state.language))
    return '\n\n'.join([lines[0], '\n'.join(lines[1:-1]), lines[-1]]) if greeting else '\n'.join(lines[:-1]) + '\n\n' + lines[-1]


def topic_menu(kb, state, vague=False):
    category = find_category(kb, state)
    topics = category['topics']
    if vague:
        topics = topics[:4]
    title = localized(category['name'], state.language)
    choices = '\n'.join(f"{i}. {localized(t['name'], state.language)}" for i,t in enumerate(topics, 1))
    question = localized(kb['choose_topic'], state.language) if vague else localized(kb['category_question'], state.language).format(category=title)
    options = ' · '.join(localized(d['name'], state.language) for d in kb['details'])
    return title + '\n\n' + choices + '\n\n' + question + '\n' + localized(kb['quick_options'], state.language) + ': ' + options


def detail_menu(kb, state):
    topic = find_topic(kb, state)
    title = localized(topic['name'], state.language) if topic else ''
    choices = '\n'.join(f"{i}. {localized(d['name'], state.language)}" for i,d in enumerate(kb['details'], 1))
    return title + '\n\n' + choices + '\n\n' + localized(kb['category_question'], state.language).format(category=title)


def current_menu(kb, state):
    if state.current_step == 'topics' and find_category(kb, state):
        return topic_menu(kb, state)
    if state.current_step == 'detail' and find_topic(kb, state):
        return detail_menu(kb, state)
    if state.current_step == 'answer' and state.last_answer:
        return state.last_answer
    return category_menu(kb, state)


def opening(state, kb=None):
    kb = kb or load_kb()
    state.opened = True
    return category_menu(kb, state, greeting=True, initial=True)


def update_language(message, state, kb):
    text = normalized(message)
    if text in {'mga paksa', 'balik', 'bumalik', 'kategorya'}:
        state.language = 'tagalog'
        return
    if text.isdigit() or text in {normalized(x) for x in kb['commands']['back'] + kb['commands']['menu'] + kb['commands'].get('continue', [])}:
        return
    words = set(text.split())
    items = [*kb['categories'], *kb['details'], *(t for c in kb['categories'] for t in c['topics'])]
    tl_words = {word for item in items for word in normalized(item['name']['tagalog']).split()}
    en_words = {word for item in items for word in normalized(item['name']['english']).split()}
    localized_tl = words & (tl_words - en_words)
    if localized_tl or words & {'magandang', 'araw', 'ano', 'anong', 'paano', 'magkano', 'saan', 'kailan', 'sino', 'gaano', 'mga', 'paksa', 'po', 'gusto', 'kailangan', 'balik', 'kumusta', 'kamusta', 'sertipiko'}:
        state.language = 'taglish' if words & {'hello', 'please', 'requirements', 'fee', 'processing', 'steps', 'explain', 'office'} else 'tagalog'
    elif any(text == normalized(c['name']['tagalog']) for c in kb['categories']):
        state.language = 'tagalog'
    elif words & {'what', 'how', 'where', 'when', 'who', 'why', 'does', 'can'}:
        state.language = 'english'
    elif any(text in aliases(item) for item in kb['details']) and len(words) <= 2:
        return
    elif any(text in aliases(item) and item['name']['english'] == item['name']['tagalog'] for item in items):
        return
    elif re.search(r'[a-z]', text):
        state.language = 'english'


def answer_decision(message, state, kb, topic=None, detail=None, direct=False, category=None, intent=None):
    push(state)
    if category:
        state.selected_category = category['id']
    if direct:
        state.selected_detail = None
    if topic:
        if topic['id'] != state.selected_topic:
            state.selected_detail = None
        state.selected_topic = topic['id']
    if detail:
        state.selected_detail = detail['id']
    state.current_step = 'detail' if detail else 'answer'
    if direct:
        query = message
        if state.selected_topic and not best_matches([find_topic(kb, state)], message):
            query += '\nCurrent topic: ' + localized(find_topic(kb, state)['name'], state.language)
        chosen_detail = next((item for item in kb['details'] if item['id'] == state.selected_detail), None)
        if chosen_detail and is_context_followup(message):
            query += '\nCurrent detail: ' + localized(chosen_detail['name'], state.language)
    else:
        name = localized(find_topic(kb, state)['name'], state.language)
        chosen = detail or next((d for d in kb['details'] if d['id'] == state.selected_detail), None)
        query = localized(kb['detail_query'], state.language).format(topic=name, detail=localized(chosen['name'], state.language)) if chosen else localized(kb['overview_query'], state.language).format(topic=name)
    mode = 'guide' if (detail and detail['mode'] == 'guide') or any(phrase_in(x, message) for x in kb['step_triggers']) else 'concise'
    return MenuDecision('answer', query=query, language=state.language, mode=mode, intent=intent or ('follow_up' if is_context_followup(message) else 'in_scope_question'))


def classify_intent(message, state, kb=None):
    """Fast local intent check; never calls an LLM or a service."""
    kb = kb or load_kb()
    text = normalized(message)
    social = {normalized(x) for key in ('greeting', 'thanks', 'goodbye') for x in kb['commands'].get(key, [])}
    social.update({'who are you', 'what are you', 'sino ka', 'ano ka', 'how are you', 'kumusta ka'})
    if text in social:
        return 'chitchat'
    if is_context_followup(message) or (state.current_step == 'topics' and re.search(r'\b(?:second|2nd|pangalawa|yung pangalawa)\b', text)):
        return 'follow_up'
    categories = [*kb['categories']]
    topics = [topic for category in categories for topic in category['topics']]
    details = kb['details']
    if best_matches(categories, message) or best_matches(topics, message) or best_matches(details, message):
        return 'in_scope_question' if ('?' in message or len(text.split()) > 1) else 'ambiguous'
    if any(phrase_in(term, message) for term in kb.get('scope_terms', [])):
        return 'in_scope_question'
    # Obvious out-of-domain requests get a short scope response. Unfamiliar
    # questions with barangay context are still sent to retrieval, not rejected.
    if re.search(r'\b(?:write|generate|make me|debug|code|programming|poem|song lyrics|movie review|homework|trivia|recipe|weather forecast)\b', text):
        return 'out_of_scope'
    if re.search(r'\b(?:barangay|barangay hall|tanod|lupon|clearance|permit|reklamo|sumbong|ingay|maingay|hayop|aso|health center|tulong|opisyal|hotline|emergency|purok|community)\b', text):
        return 'in_scope_question'
    return 'ambiguous' if len(text.split()) <= 2 or not re.search(r'\b(?:what|how|where|when|who|why|can|does|is|ano|anong|paano|saan|kailan|sino|magkano|may)\b', text) else 'out_of_scope'


def is_context_followup(message):
    text = normalized(message)
    # Conversational references only, never file-specific facts or answers.
    if re.fullmatch(r'(?:(?:can you|could you|please|paki) )?(?:explain|elaborate|clarify|explain more|tell me more|more details|what next|whats next|ano pa|why|bakit|bakit naman|bakit ganon|bakit ganoon|paliwanag|paliwanag pa|pakilinaw|linawin|dagdag detalye)(?: (?:please|po|naman|pa|about that|on that))?', text):
        return True
    references = r'\b(?:that|those|this|it|them|ito|iyan|yan|iyon|yun|niyan|nito|noon|ganyan|ganon|ganoon|doon|dun|nabanggit|sinabi)\b'
    followup = r'\b(?:why|how|what if|what about|what happens|what next|and then|next|explain|clarify|elaborate|mean|means|bakit|paano|ano naman|sunod|ibig sabihin|paliwanag|linawin|kung|pwede|puwede)\b'
    return bool(re.search(references, text) and re.search(followup, text))


def handle_message(message, state, kb=None):
    kb = kb or load_kb()
    if not isinstance(message, str) or not message.strip() or len(message) > 4000:
        raise ValueError('Enter a message between 1 and 4000 characters.')
    text = normalized(message)
    first = not state.opened
    state.opened = True
    update_language(message, state, kb)
    intent = classify_intent(message, state, kb)
    greeting_words = {normalized(x) for x in kb['commands']['greeting']}
    casual_greeting = text in greeting_words or bool(re.fullmatch(r'(?:hi|hello|hey|kumusta|kamusta|uy|bossing|bro|boss|good morning|good afternoon|good evening)(?:[!. ,]+(?:bossing|bro|boss|po|lods|mam|sir))*[!. ]*', text))
    greeting_prefix = r'^(?:hi|hello|hey|kumusta|kamusta|uy|bossing|bro|boss|good morning|good afternoon|good evening)(?:[!., ]+(?:bossing|bro|boss|po|lods|mam|sir))*[!., ]*'
    greeting_match = re.match(greeting_prefix, text)
    if greeting_match and len(text[greeting_match.end():].strip()) >= 4:
        remainder = message[greeting_match.end():].strip(' ,.!')
        # Keep the question intact; greeting words never make it an out-of-scope request.
        message = remainder
        text = normalized(message)
        update_language(message, state, kb)
    if casual_greeting and text not in greeting_words:
        state.current_step = state.current_step or 'categories'
        prompt = {'english': 'Hi! What barangay service or concern can I help you with?', 'tagalog': 'Kumusta po! Anong serbisyo o concern sa barangay ang maitutulong ko?', 'taglish': 'Hello bossing! Anong barangay service o concern ang gusto mong itanong?'}[state.language]
        return MenuDecision('menu', prompt + '\n\n' + localized(kb['closing'], state.language), language=state.language)
    if text in {'who are you', 'what are you', 'sino ka', 'ano ka'}:
        answers = {'english': "I'm Barangay-Bot. I can look up information in the available barangay documents. What would you like to know?", 'tagalog': 'Ako ang Barangay-Bot. Makakatulong akong maghanap ng impormasyon sa mga dokumento ng barangay. Ano po ang gusto ninyong malaman?', 'taglish': 'Ako ang Barangay-Bot. Puwede akong maghanap sa available barangay documents. Ano ang gusto mong malaman?'}
        return MenuDecision('chitchat', answers[state.language], language=state.language, intent='chitchat')
    for social in ['thanks', 'goodbye']:
        if text in {normalized(x) for x in kb['commands'][social]}:
            return MenuDecision('menu', localized(kb['social'][social], state.language) + '\n\n' + localized(kb['back_option'], state.language), language=state.language)
    if text in {normalized(x) for x in kb['commands']['back']}:
        if state.trail:
            snapshot = state.trail.pop()
            for key, value in snapshot.items():
                setattr(state, key, value)
            if state.current_step == 'answer' and 'last_answer' not in snapshot:
                topic = find_topic(kb, state)
                state.last_answer = localized(kb['memory_resume'], state.language).format(topic=localized(topic['name'],state.language) if topic else '')
                state.last_sources = ()
        return MenuDecision('menu', current_menu(kb, state), language=state.language, sources=state.last_sources if state.current_step == 'answer' else ())
    if text in {normalized(x) for x in kb['commands']['menu']}:
        push(state)
        state.current_step, state.selected_category, state.selected_topic, state.selected_detail = 'categories', None, None, None
        state.last_related_topics = []
        return MenuDecision('menu', category_menu(kb, state, greeting=first, initial=first), language=state.language)
    if text in {normalized(x) for x in kb['commands']['greeting']} and not first:
        if find_topic(kb, state):
            push(state); state.current_step = 'detail'
            return MenuDecision('menu', detail_menu(kb, state), language=state.language)
        if find_category(kb, state):
            return MenuDecision('menu', topic_menu(kb, state), language=state.language)
        return MenuDecision('menu', localized(kb['resume_prompt'], state.language), language=state.language)
    if text in {normalized(x) for x in kb['commands']['greeting']}:
        push(state)
        state.current_step, state.selected_category, state.selected_topic, state.selected_detail = 'categories', None, None, None
        return MenuDecision('menu', category_menu(kb, state, greeting=True, initial=first), language=state.language)

    category = find_category(kb, state)
    topic = find_topic(kb, state)
    ordinal = re.search(r'\b(?:second|2nd|pangalawa|yung pangalawa|first|1st|una|yung una)\b', text)
    if state.current_step == 'answer' and state.last_related_topics and ordinal:
        index = 1 if ordinal.group(0) in {'second','2nd','pangalawa','yung pangalawa'} else 0
        if index < len(state.last_related_topics):
            standalone = state.last_related_topics[index]
            push(state)
            state.selected_category = state.selected_topic = state.selected_detail = None
            return answer_decision(standalone, state, kb, direct=True, intent='follow_up')
    if state.current_step == 'topics' and category:
        ordinal = re.search(r'\b(?:second|2nd|pangalawa|yung pangalawa)\b', text)
        if ordinal and len(category['topics']) >= 2:
            return answer_decision(message, state, kb, category['topics'][1])
    if text in {normalized(x) for x in kb['commands'].get('continue', [])}:
        if topic:
            detail = next((d for d in kb['details'] if d['id'] == state.selected_detail), None)
            return answer_decision(message, state, kb, topic, detail)
        if category:
            return MenuDecision('menu', topic_menu(kb, state), language=state.language)
        return MenuDecision('menu', localized(kb['resume_prompt'], state.language), language=state.language)
    number = int(text) if text.isdigit() else None
    if number is not None:
        if state.current_step == 'categories' and 1 <= number <= len(kb['categories']):
            push(state); category = kb['categories'][number-1]
            state.current_step, state.selected_category, state.selected_topic, state.selected_detail = 'topics', category['id'], None, None
            return MenuDecision('menu', topic_menu(kb, state), language=state.language)
        if state.current_step == 'topics' and category and 1 <= number <= len(category['topics']):
            return answer_decision(message, state, kb, category['topics'][number-1], next((d for d in kb['details'] if d['id'] == state.selected_detail), None))
        if state.current_step == 'detail' and topic and 1 <= number <= len(kb['details']):
            return answer_decision(message, state, kb, topic, kb['details'][number-1])

    explicit_topics = [(c,t) for c in kb['categories'] for t in c['topics'] if text in aliases(t)]
    if explicit_topics:
        new_category, new_topic = explicit_topics[0]
        if (topic and new_topic['id'] != topic['id']) or (len(text.split()) >= 2 and text not in {alias for c in kb['categories'] for alias in aliases(c)}):
            matched_details = best_matches(kb['details'], message)
            return answer_decision(message, state, kb, new_topic, detail=matched_details[0] if matched_details else None, direct=True, category=new_category)
    details = best_matches(kb['details'], message, whole=True)
    if details and topic:
        return answer_decision(message, state, kb, topic, details[0])
    if text in {normalized(x) for x in kb['commands']['details']} and topic:
        push(state); state.current_step = 'detail'
        return MenuDecision('menu', detail_menu(kb, state), language=state.language)

    if category and not topic and is_context_followup(message):
        return MenuDecision('menu', topic_menu(kb, state), language=state.language)
    if topic and is_context_followup(message):
        selected_detail = next((item for item in kb['details'] if item['id'] == state.selected_detail), None)
        return answer_decision(message, state, kb, topic, detail=selected_detail, direct=True)

    all_topics = [(c, t) for c in kb['categories'] for t in c['topics']]
    topic_matches = best_matches([t for _,t in all_topics], message)
    whole_categories = best_matches(kb['categories'], message, whole=True)
    category_mentions = best_matches(kb['categories'], message)
    explicit_question = '?' in message or any(phrase_in(term, message) for term in kb['question_terms'])
    detail_in_question = best_matches(kb['details'], message)
    specific = explicit_question or (detail_in_question and len(text.split()) > 1)
    if whole_categories and text in aliases(whole_categories[0]):
        specific = False
    # Flexible chat: a real question or sentence that would only reach a topic menu
    # goes to retrieval and the model instead. Menu commands, numbers, exact topic and
    # detail picks, follow-ups and out-of-scope requests keep their existing paths.
    # Set BB_FREE_CHAT=0 to restore the menu-first behaviour.
    free_ask = (os.getenv('BB_FREE_CHAT', '1').strip() != '0' and intent in {'in_scope_question', 'ambiguous'}
                and ('?' in message or len(text.split()) >= 1)
                and not (len(text.split()) == 1 and whole_categories))  # any topic words search first; only a bare category name (like "certificates") opens its menu
    if specific and not topic_matches and category_mentions and not free_ask:
        push(state)
        category = category_mentions[0]
        state.current_step, state.selected_category, state.selected_topic = 'topics', category['id'], None
        state.selected_detail = detail_in_question[0]['id'] if detail_in_question else None
        return MenuDecision('menu', topic_menu(kb, state, vague=True), language=state.language)
    if specific and (topic_matches or whole_categories or (topic and detail_in_question) or any(phrase_in(term, message) for term in kb['scope_terms'])):
        chosen_topic = topic_matches[0] if topic_matches else topic
        chosen_category = next((c for c,t in all_topics if chosen_topic and t['id'] == chosen_topic['id']), None)
        return answer_decision(message, state, kb, chosen_topic, detail=detail_in_question[0] if detail_in_question else None, direct=True, category=chosen_category)

    if free_ask:
        # Search answers it. A recognised topic is only remembered so follow-ups ("how much?") know what it is about.
        chosen_topic = topic or (topic_matches[0] if topic_matches else None)
        chosen_category = category or next((c for c, t in all_topics if chosen_topic and t['id'] == chosen_topic['id']), None)
        return answer_decision(message, state, kb, topic=chosen_topic, direct=True, category=chosen_category, intent='in_scope_question')

    if whole_categories:
        push(state); category = whole_categories[0]
        state.current_step, state.selected_category, state.selected_topic, state.selected_detail = 'topics', category['id'], None, None
        return MenuDecision('menu', topic_menu(kb, state), language=state.language)
    if topic_matches:
        chosen = topic_matches[0]
        if category and state.current_step == 'topics' and any(t['id'] == chosen['id'] for t in category['topics']):
            return answer_decision(message, state, kb, chosen)
        push(state)
        category = next(c for c,t in all_topics if t['id'] == chosen['id'])
        state.current_step, state.selected_category, state.selected_topic, state.selected_detail = 'topics', category['id'], None, None
        return MenuDecision('menu', topic_menu(kb, state, vague=True), language=state.language)
    if details and category:
        push(state); state.current_step, state.selected_detail = 'topics', details[0]['id']
        return MenuDecision('menu', topic_menu(kb, state, vague=True), language=state.language)

    if details:
        # A detail such as 'requirements' needs a service/topic before lookup.
        # Ask one focused question and expose common services as quick picks.
        choices = tuple(t['name']['english'] for c in kb['categories'] for t in c['topics'] if t['id'] in {'clearance','residency','business_permit','noise'})[:4]
        prompt = {'english':'For which service do you need the requirements?', 'tagalog':'Para sa aling serbisyo po ang kailangan ninyo ng mga requirement?', 'taglish':'Para sa aling service mo kailangan ang requirements?'}[state.language]
        return MenuDecision('clarify', prompt, language=state.language, suggestions=choices, intent='ambiguous')

    if intent == 'in_scope_question':
        return answer_decision(message, state, kb, topic=topic, direct=True, category=category)
    if intent == 'ambiguous':
        details = best_matches(kb['details'], message, whole=True)
        if details and not topic:
            examples = tuple(localized(t['name'], state.language) for c in kb['categories'] for t in c['topics'] if t['id'] in {'clearance','residency','business_permit','noise'})[:4]
            question = {'english': 'Which service do you mean—for example, barangay clearance, residency, or a business permit?', 'tagalog': 'Aling serbisyo po ang tinutukoy ninyo—halimbawa, barangay clearance, sertipiko ng paninirahan, o business permit?', 'taglish': 'Aling service ang tinutukoy mo—barangay clearance, residency certificate, o business permit?'}[state.language]
            return MenuDecision('clarify', question, language=state.language, suggestions=tuple(examples), intent='ambiguous')
        question = {'english': 'Which barangay service or concern do you mean?', 'tagalog': 'Aling serbisyo o concern po sa barangay ang tinutukoy ninyo?', 'taglish': 'Aling barangay service o concern ang tinutukoy mo?'}[state.language]
        return MenuDecision('clarify', question, language=state.language, suggestions=tuple(localized(c['name'], state.language) for c in kb['categories'][:4]), intent='ambiguous')
    short = {'english': 'I can help with barangay services and concerns. What would you like to ask?', 'tagalog': 'Makakatulong ako sa mga serbisyo at concern sa barangay. Ano po ang gusto ninyong itanong?', 'taglish': 'Puwede akong tumulong sa barangay services at concerns. Ano ang gusto mong itanong?'}[state.language]
    push(state)
    state.current_step, state.selected_category, state.selected_topic, state.selected_detail = 'categories', None, None, None
    state.last_related_topics = []
    return MenuDecision('menu', short, language=state.language, suggestions=tuple(localized(c['name'], state.language) for c in kb['categories'][:4]), intent='out_of_scope')


def remember_answer(state, text, sources=()):
    state.current_step, state.last_answer, state.last_sources = 'answer', text, tuple(sources)
    state.last_answer_topic_id = state.selected_topic
