"""The state kept for each chat session, and the category names the mobile app shows (menu_kb.json)."""
from dataclasses import dataclass, field
import json
from pathlib import Path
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


def localized(value, language):
    return value.get(language, value['english'])
