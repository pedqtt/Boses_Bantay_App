"""Sends mobile questions to the Barangay Bot service (bot-v2) on this computer.

The Chatbot API checks the resident's sign-in and owns the chat session. Recent questions stay in memory only
(30 minutes) and are never saved.
"""
from collections import OrderedDict
import json
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = 'http://127.0.0.1:8765'
TIMEOUT = 150  # the app itself gives up after 180 seconds
KEEP_SECONDS, KEEP_CHATS, KEEP_MESSAGES = 1800, 128, 20  # 20 = the last 10 questions and their answers


class BotUnavailable(Exception):
    """The bot is turned off or failed."""


def redact_personal_text(text):
    """Remove explicit personal fields from a question before it is passed on."""
    text = re.sub(r'(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b', '[private]', text)
    text = re.sub(r'(?i)\b(?:my name is|name\s*:|pangalan ko(?: ay)?|ako si)\s+.*?(?=\s+(?:and|at|please|paki)\b|[.!?\n]|$)', '[private]', text)
    text = re.sub(r'(?i)\b(?:my address(?: is)?|address\s*:|tirahan ko(?: ay)?|nakatira (?:ako|kami) sa)\s*[^\n]*', '[private]', text)
    text = re.sub(r'(?i)\b(?:id(?: number)?|id no\.?|numero ng id)\s*[:#-]?\s*(?=[a-z0-9-]*\d)[a-z0-9-]{4,}', '[private]', text)
    return re.sub(r'(?<!\w)\+?\d(?:[\s()-]*\d){6,}(?!\w)', '[private]', text)


class BotClient:
    def __init__(self, url=URL, opener=urlopen, clock=time.monotonic):
        self.url, self.opener, self.clock = url, opener, clock
        self.chats, self.lock = OrderedDict(), threading.Lock()

    def _post(self, path, payload, timeout, token=''):
        # The sign-in goes along so that the bot reads the documents as this resident.
        headers = {'Content-Type': 'application/json', **({'Authorization': 'Bearer ' + token} if token else {})}
        request = Request(self.url + path, data=json.dumps(payload).encode('utf-8'), headers=headers)
        try:
            with self.opener(request, timeout=timeout) as response:
                return json.loads(response.read(1024 * 1024))
        except HTTPError as error:
            raise BotUnavailable(f'HTTP {error.code}') from None
        except TimeoutError:
            raise  # it was reached but is too slow
        except (URLError, OSError, ValueError) as error:
            if isinstance(getattr(error, 'reason', None), TimeoutError):
                raise TimeoutError from None
            raise BotUnavailable(type(error).__name__) from None

    def _staff(self, path, payload, token, timeout):
        """A staff test: the staff member's own sign-in goes along, so the bot treats it as a staff test (logged as "admin", not as a resident)."""
        request = Request(self.url + path, data=json.dumps(payload).encode('utf-8'), headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token})
        try:
            with self.opener(request, timeout=timeout) as response:
                return response.read(1024 * 1024).decode('utf-8', 'replace')
        except HTTPError as error:
            raise BotUnavailable(f'HTTP {error.code}') from None
        except TimeoutError:
            raise
        except (URLError, OSError, ValueError) as error:
            if isinstance(getattr(error, 'reason', None), TimeoutError):
                raise TimeoutError from None
            raise BotUnavailable(type(error).__name__) from None

    def staff_ask(self, question, token, timeout=90):
        """One staff question through the same bot as residents use. Returns (answer, the document line). Not kept in any chat."""
        text = self._staff('/api/chat', {'question': question, 'history': []}, token, timeout).replace('**', '').strip()
        if not text:
            raise BotUnavailable('empty answer')
        lines = text.split('\n')
        source = ''
        while lines and not lines[-1].strip():
            lines.pop()
        if lines and lines[-1].startswith('Source:'):
            source = lines.pop()[len('Source:'):].strip()
        return '\n'.join(lines).strip(), source

    def staff_examples(self, token, timeout=30):
        """Example questions the bot can answer from the approved documents (the same ones "Test the bot" offers)."""
        body = json.loads(self._staff('/api/starters', {'asked': []}, token, timeout) or '{}')
        found = body.get('questions') if isinstance(body, dict) else None
        return [q for q in (found or []) if isinstance(q, str) and 5 <= len(q) <= 300][:4]

    def history(self, key):
        with self.lock:
            now = self.clock()
            for old in [k for k, (at, _) in self.chats.items() if now - at > KEEP_SECONDS]:
                del self.chats[old]
            return list(self.chats.get(key, (now, []))[1])

    def remember(self, key, question, answer):
        turns = (self.history(key) + [{'role': 'user', 'content': question}, {'role': 'assistant', 'content': answer}])[-KEEP_MESSAGES:]
        with self.lock:
            self.chats[key] = (self.clock(), turns)
            self.chats.move_to_end(key)
            while len(self.chats) > KEEP_CHATS:
                self.chats.popitem(last=False)

    def ask(self, key, question, token=''):
        """The reply in the shape the mobile app reads."""
        body = self._post('/api/resident/chat', {'question': question, 'history': self.history(key)}, TIMEOUT, token)
        text = body.get('text') if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise BotUnavailable('empty answer')
        text = re.sub(r'\n+Source: [^\n]*\s*$', '', text).replace('**', '').strip()  # the app shows plain text and its own source cards
        self.remember(key, question, text)
        tagalog = body.get('language') == 'tl'
        about = body.get('about') if isinstance(body.get('about'), dict) else None
        rate = body.get('id') if isinstance(body.get('id'), str) else ''
        return {**({'about': about} if about else {}), **({'rate_id': rate} if rate else {}), 'answer': text, 'status': 'answer', 'retryable': False, 'language': 'tagalog' if tagalog else 'english',
                'current_step': 'answer', 'suggestions': [s for s in body.get('suggestions') or [] if isinstance(s, str)][:3],
                'sources': [{'id': number, 'documentTitle': str(s.get('document', '')), 'section': ('pahina ' if tagalog else 'page ') + str(s.get('page', '')),
                             'excerpt': re.sub(r'^\[[^\]\n]*\]\s*', '', str(s.get('excerpt', '')))} for number, s in enumerate(body.get('sources') or [], 1)]}

    def corrections(self, answers):
        """Which earlier answers did staff correct since? They are passed on without the resident's sign-in, and nothing is saved."""
        answers = [{**item, 'question': redact_personal_text(item['question'])} for item in answers]
        found = self._post('/api/resident/corrections', {'answers': answers}, 15)
        return found if isinstance(found, list) else []

    def rate(self, row_id, not_helpful, helpful=False, reason=None):
        """A resident's Like or Dislike, passed on without their sign-in."""
        self._post('/api/resident/rate', {'id': row_id, 'not_helpful': not_helpful, 'helpful': helpful, 'reason': reason}, 20)

    def ready(self, key, question, token=''):
        """Can the bot answer this without the line? True for a call for help and for an answer it already has. An older bot does not know this."""
        try:
            return self._post('/api/resident/ready', {'question': question, 'history': self.history(key)}, 30, token).get('ready') is True
        except Exception:
            return False

    def starters(self, token=''):
        """Example questions for the empty chat screen. Any problem simply means none are shown."""
        try:
            found = self._post('/api/resident/starters', {}, 3, token)
            return [q for q in found if isinstance(q, str)][:4] if isinstance(found, list) else []
        except Exception:
            return []

    def cards(self, token=''):
        """Document cards for the empty chat screen. An older bot has none."""
        try:
            found = self._post('/api/resident/cards', {}, 3, token)
            return [c for c in found if isinstance(c, dict)][:3] if isinstance(found, list) else []
        except Exception:
            return []

    def opened(self, key, card, token=''):
        """The resident opened a document card in the app, so the next short question is about it. A problem just means no context."""
        try:
            turns = self._post('/api/resident/card', {'id': card}, 5, token)
            if isinstance(turns, list) and len(turns) == 2 and self.history(key)[-2:] != turns:
                self.remember(key, str(turns[0]['content']), str(turns[1]['content']))
        except Exception:
            pass

    def warm(self, tries=30, wait=3):
        """Load the models before the first question. The bot may still be starting, so try for a while."""
        for _ in range(tries):
            try:
                self._post('/api/resident/warm', {}, TIMEOUT)
                return True
            except Exception:
                time.sleep(wait)
        return False
