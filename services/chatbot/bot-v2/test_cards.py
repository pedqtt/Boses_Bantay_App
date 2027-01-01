import unittest
from types import SimpleNamespace
from unittest.mock import patch
import answer, cards


def doc(source, text="Section 1. Something. Words.", page=0):
    return SimpleNamespace(page_content=text, metadata={"source": source, "page": page, "heading": "A"})


class Cards(unittest.TestCase):
    def setUp(self):
        self.documents = {n: [doc(n)] for n in ("c.pdf", "a.pdf", "b.pdf", "d.pdf")}

    def test_ranked_first_else_the_first_approved(self):
        with patch.object(cards, "ranked", return_value=["d.pdf", "gone.pdf", "a.pdf"]):
            self.assertEqual(cards._chosen(self.documents), ["d.pdf", "a.pdf"])
        with patch.object(cards, "ranked", return_value=[]):
            self.assertEqual(cards._chosen(self.documents), ["a.pdf", "b.pdf", "c.pdf"])

    def test_a_tap_lists_the_topics_and_other_questions_are_left_alone(self):
        card = {"title": "Pet Registration", "summary": "Tungkol sa alagang hayop.", "ask": "Tungkol saan ang Pet Registration?", "topics": [{"label": "Fee", "ask": "Magkano ang bayad sa pet registration?"}]}
        with patch.object(cards, "_ready", return_value=[(card, "Pets.pdf", [doc("Pets.pdf")])]):
            said = cards.opened("tungkol saan ang  Pet Registration?")
            self.assertIn("- Magkano ang bayad sa pet registration?", said["text"])
            self.assertTrue(said["text"].endswith("Source: Pets.pdf p.1"))
            self.assertIsNone(cards.opened("Tungkol saan ang ibang bagay?"))
            self.assertIsNone(cards.opened("Magkano ang cedula?"))

    def test_an_overview_says_what_was_decided_then_why_and_the_date(self):
        parts = [doc("Resolution No. 9.pdf", "[r > x]\nRESOLUTION NO. 9\nWHEREAS, the council deems it necessary to SUSPEND certificates for ONE(1) YEAR.\nNOW THEREFORE, BE IT RESOLVED to encourage attendance.\nAdopted and Approved this 15th day of AUGUST , 2025.")]
        said = cards.Overview(what="Tungkol ito sa pagdalo sa mga hearing.", why="Ginawa ito dahil puwedeng suspindihin ang mga certificate sa loob ng isang taon kapag hindi dumalo.")
        with patch.object(cards.suggest, "_patient", return_value=said):
            text = cards._overview("Resolution No. 9.pdf", parts, "Pagdalo.")
        self.assertTrue(text.startswith("Resolution 9: Tungkol ito sa pagdalo"))
        self.assertIn("Sa mga dahilan nito, puwedeng suspindihin", text)
        self.assertIn(cards.messages.NOT_DECIDED["tl"], text)
        self.assertIn("August 15, 2025", text)

    def test_a_reason_is_never_taken_for_a_rule(self):
        resolution = ["[r > x]\nWHEREAS, both parties are obligated to appear.\nNOW THEREFORE, BE IT RESOLVED to encourage attendance."]
        self.assertIn("encourage", answer.reason_only("Oo, obligadong dumalo.", resolution))
        self.assertFalse(answer.reason_only("Hinihikayat ang pagdalo.", resolution))
        ordinance = ["[o > x]\nWHEREAS, dogs roam.\nBE IT ORDAINED that a penalty of 500 is imposed."]
        self.assertFalse(answer.reason_only("May penalty na 500.", ordinance))
        self.assertFalse(answer.reason_only("Kailangan dumalo.", ["[c > x]\nSection 1. Requirements. Valid ID."]))


if __name__ == "__main__": unittest.main()
