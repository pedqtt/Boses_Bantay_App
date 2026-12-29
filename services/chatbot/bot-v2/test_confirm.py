import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("BOSES_BANTAY_ENV_FILE", os.environ.get("BOSES_BANTAY_ENV_FILE", ""))
import app, answer, messages

TL, EN = app.REMINDER["tl"], app.REMINDER["en"]


class ConfirmLine(unittest.TestCase):
    def test_fee_answer_gets_the_line_once_in_its_language(self):
        t = "Para sa court, ₱300.00 kada oras.\n\nSource: Charter p.5"
        out = app.remind(t, "tl")
        self.assertEqual(out.count(TL), 1); self.assertTrue(out.endswith("Source: Charter p.5"))
        self.assertEqual(app.remind(out, "tl"), out)  # twice is still once
        self.assertEqual(app.remind("The lights are ₱50.00.", "en").count(EN), 1)

    def test_old_lines_are_replaced(self):
        for old in (*messages.OLD_CHECK_LINES[1::2], answer.CONFIRM["tl"]):
            out = app.remind(f"Bayad ₱50.00.\n\n{old}\n\nSource: x", "tl")
            self.assertNotIn(old, out); self.assertEqual(out.count(TL), 1)
        out = app.remind("Fee ₱50.00.\n\n" + answer.CONFIRM["en"], "en")
        self.assertNotIn(answer.CONFIRM["en"], out); self.assertEqual(out.count(EN), 1)

    def test_requirements_steps_and_schedule_get_it(self):
        for t in ("Requirements:\n- Valid ID", "Mga hakbang:\n1. Magbayad", "Gaano katagal:\n- 3 araw", "The office is open from 8 to 5."):
            self.assertIn("Barangay Hall", app.remind(t, "en"), t)

    def test_no_fixed_line_gets_a_second_one(self):
        for lines in (messages.NOT_IN_DOCUMENTS, messages.FALLBACK, messages.HELD, messages.NOT_DECIDED):
            for lang, line in lines.items():
                t = f"{line}\n\nFee ₱50.00." if lines is messages.NOT_DECIDED else line
                self.assertEqual(app.remind(t, lang), t, t)
        for line in messages.NOT_IN_DOCUMENTS.values(): self.assertTrue(answer._DECLINE.search(line), line)

    def test_left_alone(self):
        for t in ("Hello! How can I help?", answer.NOT_STATED["en"], answer.NOT_STATED["tl"], answer.FALLBACK["en"], app.NOT_FOUND["tl"],
                  "Ang bayad ay ₱50. Magtanong po sa Barangay Hall.", "Wala pong nakasaad sa mga dokumento tungkol sa ₱50."):
            self.assertEqual(app.remind(t, "en"), t, t)
        self.assertEqual(app.remind("Fee ₱50.00", "en", small=True), "Fee ₱50.00")

    def test_a_short_answer_that_is_not_about_money_or_process_is_left_alone(self):
        self.assertEqual(app.remind("Si Alejandro H. Cuizon ang Punong Barangay.", "tl"), "Si Alejandro H. Cuizon ang Punong Barangay.")


if __name__ == "__main__": unittest.main()
