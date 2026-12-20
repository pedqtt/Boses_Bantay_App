import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import config
from ingestion import publish

SAMPLE = (b'Section 1. Title\nThis is the Sample Fee Ordinance of the barangay for testing the new reader.\n'
          b'Section 2. Hall Fee\nThe hall deposit is PHP 200 and must be paid at the barangay office before the event.\n')


class FakeTable:
    def __init__(self, db, name):
        self.db, self.name, self.op, self.rows = db, name, None, None

    def select(self, *a): self.op = 'select'; return self
    def insert(self, rows): self.op = 'insert'; self.rows = rows if isinstance(rows, list) else [rows]; return self
    def update(self, row): self.op = 'update'; self.rows = [row]; return self
    def eq(self, *a): return self
    def order(self, *a, **k): return self
    def limit(self, *a): return self

    def execute(self):
        if self.op == 'insert':
            self.db.inserted.setdefault(self.name, []).extend(self.rows)
        if self.op == 'update':
            self.db.updated.append((self.name, self.rows[0]))
        return SimpleNamespace(data=[])


class FakeDb:
    def __init__(self):
        self.inserted, self.updated, self.uploaded, self.rpcs = {}, [], [], []
        self.storage = SimpleNamespace(from_=lambda bucket: SimpleNamespace(upload=lambda path, data, opts: self.uploaded.append((bucket, path))))

    def table(self, name): return FakeTable(self, name)
    def rpc(self, name, args):
        self.rpcs.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=None))


def fake_models():
    m = MagicMock()
    m.embed.side_effect = lambda **kw: SimpleNamespace(embeddings=[[0.1] * 768 for _ in kw['input']])
    m.chat.return_value = SimpleNamespace(message=SimpleNamespace(content='{"summary":"Hall fee","questions":[{"language":"english","text":"How much is the hall deposit?"}],"card":{"service_name":"Hall reservation","fee":"PHP 200"}}'))
    return m


class PublishTests(unittest.TestCase):
    def test_upload_becomes_a_draft_version_with_checked_cards(self):
        db = FakeDb()
        summary = publish.index_document(db, fake_models(), 'Sample_Fee.txt', SAMPLE, title='Sample Fee Ordinance')
        self.assertEqual(summary['version_no'], 1)
        self.assertEqual(summary['sections'], 2)
        self.assertEqual(db.inserted['kb_documents'][0]['status'], 'draft')
        self.assertTrue(all(u['is_live'] is False for u in db.inserted['kb_search_units']))
        self.assertTrue(all(len(u['embedding']) == 768 for u in db.inserted['kb_search_units']))
        self.assertEqual(db.inserted['kb_cards'][0]['status'], 'draft')  # staff must approve
        self.assertEqual(db.inserted['kb_cards'][0]['fee_amount'], 200.0)
        self.assertEqual(db.updated[-1][1]['status'], 'ready')
        self.assertTrue(db.uploaded and db.uploaded[0][0] == 'kb-originals')

    def test_unreadable_file_is_rejected_before_anything_is_saved(self):
        db = FakeDb()
        with self.assertRaises(ValueError):
            publish.index_document(db, fake_models(), 'empty.txt', b'   ', title='Empty')
        self.assertEqual(db.inserted, {})

    def test_publish_and_rollback_call_the_database_functions(self):
        db = FakeDb()
        publish.publish(db, 'v1'); publish.rollback(db, 'd1')
        self.assertEqual([n for n, _ in db.rpcs], ['kb_publish_version', 'kb_rollback'])


if __name__ == '__main__':
    unittest.main()
