"""Tests for updates.py and /api/updates that need no model and no database: both are replaced by stand-ins."""
import copy, unittest
from unittest import mock
import langchain_ollama
import updates, supa

LINE, NEW = "Basketball Court lights Additional \u20b150.00", "Basketball Court lights Additional \u20b150.00 per hour"
CAPTAIN, SECRETARY = ("c", "Captain"), ("s", "Secretary")


class Stand:
    def __init__(self, **_): pass
    def embed_documents(self, texts): return [[float(len(t)), 1.0] for t in texts]


class Store:
    """The two tables, in memory."""
    def __init__(self):
        row = lambda content, page: {"barangay": "x", "source": "a.pdf", "page": page, "heading": None, "content": content, "embedding": "[1,0]", "is_sample": False, "version": 1}
        self.versions, self.used, self.log = {1: [row("Rates\n" + LINE, 5), row("overlap " + LINE, 5), row("Other", 6)]}, 1, []
    def in_use(self, name): return copy.deepcopy(self.versions[self.used])
    def versions_(self, name): return [r for v in sorted(self.versions, reverse=True) for r in self.versions[v]]
    def add_version(self, name, rows):
        version = max(self.versions) + 1
        self.versions[version] = [dict(r, version=version) for r in rows]; return version
    def use(self, name, version, by=None): self.used = version; return 3
    def events(self): return self.log
    def add_event(self, update_id, action, by, data): self.log.append({"update_id": update_id, "action": action, "at": len(self.log), "by_name": by[1], "data": data})


class Updates(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        patches = [mock.patch.object(supa, name, getattr(self.store, name + "_" if name == "versions" else name)) for name in ("in_use", "add_version", "use", "events", "add_event", "versions")]
        for p in [*patches, mock.patch.object(langchain_ollama, "OllamaEmbeddings", Stand)]: p.start()
        self.addCleanup(mock.patch.stopall)
    def send(self, by=SECRETARY): return updates.send(by, "a.pdf", LINE, NEW, "magkano ilaw sa court", "per hour", [])

    def test_nothing_changes_until_approved(self):
        self.send()
        self.assertEqual((self.store.used, len(self.store.versions)), (1, 1))

    def test_approval_replaces_the_line_everywhere_and_keeps_the_old_version(self):
        first = copy.deepcopy(self.store.versions[1])
        updates.approve(CAPTAIN, self.send())
        text = "\n".join(r["content"] for r in self.store.versions[self.store.used])
        self.assertEqual((self.store.used, text.count(NEW), text.count(LINE) - text.count(NEW)), (2, 2, 0))
        self.assertEqual(self.store.versions[1], first)
        item = updates.listed(self.store.log)[0]
        self.assertEqual((item["state"], item["data"]["self"], item["data"]["version_from"]), ("approved", False, 1))

    def test_own_approval_is_marked(self):
        updates.approve(CAPTAIN, self.send(CAPTAIN))
        self.assertTrue(updates.listed(self.store.log)[0]["data"]["self"])

    def test_returned_cannot_be_approved(self):
        update = self.send(); updates.send_back(CAPTAIN, update, "not yet")
        self.assertRaises(updates.Stale, updates.approve, CAPTAIN, update)

    def test_restore_is_refused_after_a_later_change(self):
        update = self.send(); updates.approve(CAPTAIN, update)
        self.store.versions[3] = [dict(r, version=3) for r in self.store.versions[2]]; self.store.used = 3
        self.assertRaises(updates.Stale, updates.restore, CAPTAIN, update)
        self.store.used = 2; updates.restore(CAPTAIN, update)
        self.assertEqual((self.store.used, updates.listed(self.store.log)[0]["state"]), (1, "restored"))

    def test_a_line_that_is_gone_is_refused(self):
        update = self.send()
        for row in self.store.versions[1]: row["content"] = "new file"
        self.assertRaises(updates.Stale, updates.approve, CAPTAIN, update)
        self.assertEqual(len(self.store.versions), 1)

    def test_a_new_amount_changes_only_the_amount_and_keeps_the_format(self):
        self.assertEqual(updates.by_numbers(LINE, "50 pesos per hour"), NEW)
        self.assertEqual(updates.by_numbers(LINE, "50 per hour ang pailaw sa court"), NEW)
        self.assertEqual(updates.by_numbers(LINE, "60 na ang ilaw"), LINE.replace("50.00", "60.00"))
        self.assertEqual(updates.by_numbers(LINE, "hindi 50, 60 kada oras"), NEW.replace("50.00", "60.00"))
        for more in ("libre na", "50 per 2 hours", "50 for residents, 70 for others"):
            self.assertIsNone(updates.by_numbers(LINE, more), more)
        self.assertEqual(updates.keep_format(LINE, "Lights \u20b150 per hour"), "Lights \u20b150.00 per hour")

    def test_wrong_answers_are_named(self):
        self.assertEqual(updates.judge("\u20b150.00 kada oras.", "\u20b150.00", LINE, NEW), [])
        self.assertIn("everyone", updates.judge("\u20b150 per hour applies to everyone.", "\u20b150.00", LINE, NEW)[0])
        self.assertEqual(len(updates.judge("\u20b150.00.", "\u20b150.00", LINE, NEW)), 1)

    def test_facts_ignore_wording(self):
        self.assertEqual(updates.facts("The fee is \u20b150.00 per hour."), updates.facts("\u20b150.00 kada oras po."))
        self.assertNotEqual(updates.facts("\u20b150.00"), updates.facts("\u20b150.00 per hour"))


class Repeated(Updates):
    """The same step sent again, after a lost reply or a second press."""
    def test_sending_twice_makes_one_update(self):
        self.assertEqual(self.send(), self.send()); self.assertEqual(len(self.store.log), 1)

    def test_approving_and_closing_twice_changes_nothing_more(self):
        update = self.send()
        for _ in range(2): updates.approve(CAPTAIN, update)
        for _ in range(2): updates.close(CAPTAIN, update)
        updates.approve(CAPTAIN, update)
        self.assertEqual(([e["action"] for e in self.store.log], len(self.store.versions)), (["sent", "approved", "closed"], 2))

    def test_an_approval_cut_off_before_its_history_is_finished_later(self):
        update = self.send(); write = self.store.add_event
        with mock.patch.object(supa, "add_event", side_effect=OSError): self.assertRaises(OSError, updates.approve, CAPTAIN, update)
        self.assertEqual(self.store.used, 2)
        updates.approve(CAPTAIN, update)
        item = updates.listed(self.store.log)[0]
        self.assertEqual((item["state"], item["data"]["version_from"], item["data"]["version_to"], len(self.store.versions)), ("approved", 1, 2, 2))

    def test_the_model_is_not_needed_again_after_the_test(self):
        rows = self.store.in_use("a.pdf"); updates.changed_rows(rows, LINE, NEW)
        with mock.patch.object(langchain_ollama, "OllamaEmbeddings", side_effect=AssertionError): updates.approve(CAPTAIN, self.send())
        self.assertEqual(self.store.used, 2)


class StillUsed(unittest.TestCase):
    """An answer is checked again only when a changed line may matter to it."""
    def marked(self, question, answer, approved_day=3, change=None, versions=None):
        day = lambda n: f"2026-12-{n:02d}T00:00:00+00:00"
        fix = {"id": "f", "question": question, "answer": answer, "approved": True, "history": [], "checked_at": day(2), "changed_at": day(2), "faq_doc": "a.pdf", "bad_answer": None}
        data = {"name": "a.pdf", "old": LINE, "new": NEW, "question": "magkano ilaw sa court", "version_from": 1, "version_to": 2, **(change or {})}
        events = [{"update_id": "u", "action": a, "at": day(approved_day), "by_name": "x", "data": data} for a in ("sent", "approved")]
        rows = versions or [{"version": 2, "approval": "approved", "content": "", "approved_at": day(approved_day)}, {"version": 1, "approval": "old", "content": "", "approved_at": day(1)}]
        updates.fixes._versions.clear()
        with mock.patch.multiple(supa, create=True, events=lambda: events, versions=lambda _: rows): return updates.fixes.marked([fix], {"a.pdf": day(approved_day)})[0]

    def test_an_answer_about_something_else_is_still_used(self):
        got = self.marked("How do I get a certificate of indigency?", "Bring a valid ID to the office.")
        self.assertEqual((got["stale"], got["kept"]), (False, True))

    def test_an_answer_about_the_line_is_checked_again(self):
        for question, answer in (("How much are the court lights?", "Please ask."), ("Bayad sa gabi?", "Dagdag na \u20b150.00."), ("Magkano ilaw sa court?", "x")):
            self.assertTrue(self.marked(question, answer)["stale"], question)

    def test_a_new_file_always_counts(self):
        rows = [{"version": 3, "approval": "approved", "content": "", "approved_at": "2026-12-05T00:00:00+00:00"}, {"version": 1, "approval": "old", "content": "", "approved_at": "2026-12-01T00:00:00+00:00"}]
        self.assertTrue(self.marked("How do I get a certificate of indigency?", "Bring a valid ID to the office.", 5, versions=rows)["stale"])

    def test_nothing_is_guessed_when_the_history_cannot_be_read(self):
        with mock.patch.object(updates, "listed", side_effect=OSError): self.assertTrue(self.marked("How do I get a certificate of indigency?", "Bring a valid ID.")["stale"])


class Polish(unittest.TestCase):
    def reply(self, text):
        model = mock.MagicMock()
        model.with_structured_output.return_value.invoke.return_value = mock.Mock(text=text)
        with mock.patch.object(updates.chat, "_llm", return_value=model): return updates.polish("the fee are 50 per hour")

    def test_grammar_is_taken(self):
        self.assertEqual(self.reply("The fee is 50 per hour."), "The fee is 50 per hour.")

    def test_a_changed_number_is_refused(self):
        self.assertEqual(self.reply("The fee is 60 per hour."), "the fee are 50 per hour")


class Wording(unittest.TestCase):
    OLD, NEW = "• Filled-up Application Form\n• Valid ID", "• Filled-up Application Form\n• Valid ID and a proof of residency"

    def test_an_answer_with_the_old_wording_is_flagged(self):
        flagged = updates.judge("You need the Basketball form of residency.", "", "Go to the Treasurer window", "Go to the Secretary window")
        self.assertEqual(flagged, ["It does not say the new words."])
        self.assertTrue(updates.judge("Please go to the Treasurer window.", "", "Go to the Treasurer window", "Go to the Secretary window")[0].startswith("It still says"))

    def test_the_new_wording_passes(self):
        self.assertEqual(updates.judge("Bring the form, a valid ID and proof of residency.", "", self.OLD, self.NEW), [])

    def test_a_number_in_a_passage_is_not_taken_as_the_fee(self):
        self.assertFalse(updates._one_fee_line("Clearance fee ₱50.00\nBring 1 photo"))


class Questions(unittest.TestCase):
    """The test asks natural questions, and none twice, whatever the document."""
    def test_lines_are_named_as_people_say_them(self):
        for line, name in [("3rd Floor Multipurpose Hall \u20b13,000.00 for the first 3 hours", "3rd Floor Multipurpose Hall"), ("Basketball Court, non-residents \u20b1350.00 per hour", "Basketball Court for non-residents"),
                           ("Basketball Court lights Additional \u20b150.00 per hour", "Basketball Court lights"), ("WHEREAS, the barangay clearance fee is 80.00 for residents;", "barangay clearance"),
                           ("Section 4. Tricycle permit fee: PHP 300.00 per year", "Tricycle permit"), ("a. Certificate of residency - \u20b150.00", "Certificate of residency"), ("2nd copy of ID \u20b120.00", "2nd copy of ID")]:
            self.assertEqual(updates.label(line), name)

    def ask(self, question, old, english, taglish):
        class Model:
            def with_structured_output(self, _): return self
            def invoke(self, _): return updates._Asks(english=english, taglish=taglish)
        with mock.patch.object(updates.chat, "_llm", lambda *_: Model()): return updates.questions_for(question, old)

    def test_three_ways_to_ask(self):
        asked = self.ask("how much are the lights", LINE, "What is the fee for the court lights?", "Magkano po yung lights sa court?")
        self.assertEqual(asked, [("Original", "how much are the lights"), ("English", "What is the fee for the court lights?"), ("Taglish", "Magkano po yung lights sa court?")])

    def test_always_three_and_none_twice(self):
        for question, old, english, taglish in [("What is the fee for the Basketball Court lights?", LINE, "WHAT IS THE FEE FOR THE BASKETBALL COURT LIGHTS", ""), ("Magkano po yung Basketball Court lights?", LINE, "", "magkano po yung basketball court lights"),
                                                ("ano dadalhin", "Bring one valid ID", "", "Ano dadalhin?")]:
            asked = self.ask(question, old, english, taglish)
            self.assertEqual([kind for kind, _ in asked], ["Original", "English", "Taglish"])
            self.assertEqual(len({q.lower().strip("?") for _, q in asked}), 3)

    def test_each_question_is_answered_once(self):
        rows = [{"source": "Fees.pdf", "page": 1, "content": f"Rates\n{LINE}", "embedding": [1.0]}]
        asked = []
        class Bot:
            def invoke(self, sent): asked.append(sent["question"]); return {"text": "The lights cost an additional \u20b150.00 per hour." if len(asked) < 3 else "The lights cost \u20b150.00."}
        with mock.patch.multiple(updates.supa, in_use=lambda _: rows, approved_pool=lambda: rows), \
             mock.patch.multiple(updates, changed_rows=lambda r, old, new: [dict(x, content=x["content"].replace(old, new)) for x in r], _memory=lambda r: r, may_still_say=lambda *_: [],
                                 questions_for=lambda *_: [("Original", "a?"), ("English", "b?"), ("Taglish", "c?")]), \
             mock.patch.object(updates.chat, "build", lambda **_: Bot()):
            result = updates.test("Fees.pdf", LINE, NEW, "a?")
        self.assertEqual(asked, ["a?", "b?", "c?"])
        self.assertEqual([bool(item["wrong"]) for item in result["changed"]], [False, False, True])
        self.assertNotIn("before", result["changed"][0])

if __name__ == "__main__":
    unittest.main()
