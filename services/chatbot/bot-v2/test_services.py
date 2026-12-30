import unittest
from types import SimpleNamespace
import services


def doc(heading, text, source="Charter.pdf"):
    return SimpleNamespace(page_content=f"[Charter > {heading}]\n{text}", metadata={"source": source, "heading": heading})


ID = doc("Article I. Identification card", """Article I. Identification card
Also referred to as: barangay ID.
Section 1. Documentary requirements.
• Application Form
• Photo
Section 2. Procedure.
1. Fill out the form.
2. Pay at the window.
Section 3. Duration of steps. 5 minutes.
Section 4. Fee. ₱40.00.""")
SPORTS = doc("Article II. Rental of sports equipment", """Section 1. Coverage.
• Volleyball net
• Scoreboard
Section 2. Documentary requirements.
• Valid ID
Section 3. Procedure.
1. Sign the logbook.
Section 4. Rates. ₱100.00 per day.""")


class Services(unittest.TestCase):
    def setUp(self): self.found = services.read([SPORTS, ID])

    def test_facts_are_the_documents_words(self):
        card = next(s for s in self.found if s["title"] == "Identification card")
        self.assertEqual(card["facts"]["fee"], "₱40.00.")
        self.assertEqual(card["also"], ["barangay ID"])
        self.assertNotIn("who", card["facts"])

    def test_no_button_for_what_is_told_or_not_stated(self):
        buttons = services.after(self.found, "how much is the barangay ID?", "The fee is ₱40.00.\n\nSource: Charter.pdf", False)
        self.assertEqual(buttons, ["What are the requirements for a barangay ID?", "What are the steps for a barangay ID?", "How long is the process for a barangay ID?"])

    def test_asked_before_in_the_chat_is_not_offered_again(self):
        history = [{"role": "user", "content": "requirements for barangay ID"}, {"role": "assistant", "content": "A photo.\n\nSource: Charter.pdf"}]
        buttons = services.after(self.found, "how much is the barangay ID?", "The fee is ₱40.00.\n\nSource: Charter.pdf", False, history)
        self.assertEqual(buttons, ["What are the steps for a barangay ID?", "How long is the process for a barangay ID?"])

    def test_language_and_the_thing_asked_about(self):
        buttons = services.after(self.found, "magkano upa ng scoreboard", "₱100.00 kada araw.\n\nSource: Charter.pdf", True)
        self.assertEqual(buttons[0], "Ano ang requirements sa scoreboard rental?")

    def test_no_buttons_without_a_document_or_a_clear_service(self):
        self.assertEqual(services.after(self.found, "barangay ID", "This isn't in our documents.", False), [])
        self.assertEqual(services.after(self.found, "who is the captain", "Juan.\n\nSource: Charter.pdf", False), [])

    def test_a_resolution_has_buttons_about_what_was_decided(self):
        paper = doc("A resolution", "RESOLUTION NO. 12, SERIES OF 2030\nIntroduced by: Kgd. A\nWHEREAS, the street is dark;\nBE IT RESOLVED to add lights;\nApproved this 1st day of May.", "Res12.pdf")
        found = services.decisions([paper, ID])
        self.assertEqual([x["name"] for x in found], ["Resolution 12"])
        buttons = services.after(self.found, "why was the street light resolution passed?", "Because it is dark.\n\nSource: Res12.pdf p.1", False, decided=found)
        self.assertEqual(buttons, ["What did Resolution 12 decide?", "When was Resolution 12 approved?", "Who introduced Resolution 12?"])
        self.assertIn("Ano ang layunin ng Resolution 12?", services.starters(self.found, "tl", decided=found))

    def test_a_thing_no_document_mentions_is_said_so(self):
        judge = lambda asked, options, passages, topics: ("tennis court", False, [])
        found = services.unlisted("can I reserve a tennis court?", self.found, [SPORTS, ID], judge, lambda q: [SPORTS])
        text = services.unlisted_answer(found, "en")
        self.assertIn("don't mention tennis court", text)
        self.assertIn("- **Volleyball net**", text)
        self.assertEqual(services.unlisted_buttons(self.found, text, False)[0], "How much is the fee for a volleyball net rental?")

    def test_what_is_in_a_document_is_never_refused(self):
        def judge(asked, options, passages, topics): raise AssertionError("not asked about known words")
        self.assertIsNone(services.unlisted("can I rent the scoreboard?", self.found, [SPORTS, ID], judge, lambda q: [SPORTS]))
        self.assertIsNone(services.unlisted("can I rent a scoreboard on saturday?", self.found, [SPORTS, ID], lambda a, o, p, t: ("scoreboard", True, []), lambda q: [SPORTS]))


if __name__ == "__main__": unittest.main()
