"""A staff test must stay out of what residents ask. The gateway's staff test reaches the bot by /api/chat, which logs the question as
"admin"; the counts (groups.current) use only residents' questions as soon as there are any."""
import pathlib, re, unittest
import groups, supa

SOURCE = (pathlib.Path(__file__).parent / "app.py").read_text(encoding="utf-8")


def row(question, source, n):
    return {"question": question, "outcome": "answered", "asked_at": f"2027-01-02T10:0{n}:00Z", "feedback": None, "checked_at": None, "source": source, "answer": "x"}


class StaffMarking(unittest.TestCase):
    def setUp(self):
        self.built = []
        self._topic_rows, self._build, self.rows = supa.topic_rows, groups.build, []
        supa.topic_rows = lambda: (self.rows, [])
        groups.build = lambda used, parts: self.built.append(list(used)) or []
        groups._last.clear()

    def tearDown(self):
        supa.topic_rows, groups.build = self._topic_rows, self._build
        groups._last.clear()

    def test_the_staff_route_of_the_bot_logs_as_admin_and_the_resident_route_as_resident(self):
        self.assertRegex(SOURCE, r'(?s)def ask\(.*?logged\(q, "admin"')
        self.assertRegex(SOURCE, r'(?s)def resident_chat\(.*?logged\(q, "resident"')

    def test_staff_questions_are_not_counted_once_residents_have_asked(self):
        self.rows = [row("Magkano ang cedula?", "admin", 3), row("Paano kumuha ng clearance?", "resident", 2), row("Magkano ang cedula?", "resident", 1)]
        found = groups.current()
        self.assertEqual({r["source"] for r in self.built[-1]}, {"resident"})
        self.assertFalse(found["tests"])

    def test_with_only_staff_questions_the_page_can_say_so(self):
        self.rows = [row("Magkano ang cedula?", "admin", 1)]
        self.assertTrue(groups.current()["tests"])  # "only staff have asked so far"

    def test_staff_can_choose_to_include_their_tests(self):
        self.rows = [row("Magkano ang cedula?", "admin", 2), row("Paano kumuha ng clearance?", "resident", 1)]
        groups.current(tests=True)
        self.assertEqual({r["source"] for r in self.built[-1]}, {"admin", "resident"})


if __name__ == "__main__":
    unittest.main()
