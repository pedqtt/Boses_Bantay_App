"""Unit tests (no model, no database) for the wrong resident / non-resident split and the 'not stated' label. Invented document."""
import unittest
import answer
from answer import Answer, false_split, declines, render

TABLE = ["Section 6. Rates.\nFacility Rate\nGym, residents ₱80.00 per hour\nGym, non-residents ₱120.00 per hour\nGym lights Additional ₱20.00\nHall ₱900.00 for the first 2 hours"]


def ans(text, **kw): return Answer(answer=text, **kw)


class FalseSplit(unittest.TestCase):
    def test_split_of_a_line_that_names_no_case(self):
        line = false_split(ans("Oo, may dagdag para sa ilaw. Para sa residente, ito ay dagdag na ₱20.00, at para sa non-resident, hindi nakasaad."), "may ilaw ba sa gym", TABLE)
        self.assertIn("lights", line)
        self.assertTrue(false_split(ans("Yes. Residents pay ₱20.00 and non-residents pay ₱20.00 for the lights."), "are there lights?", TABLE))

    def test_real_case_lines_are_not_touched(self):
        self.assertEqual("", false_split(ans("Residents pay ₱80.00 per hour and non-residents pay ₱120.00 per hour."), "how much is the gym?", TABLE))
        self.assertEqual("", false_split(ans("Residents ₱80.00 and non-residents ₱120.00 per hour, plus ₱20.00 for the lights."), "gym fee?", TABLE))

    def test_question_naming_a_case_is_left_alone(self):
        self.assertEqual("", false_split(ans("For residents the lights are ₱20.00."), "magkano ang ilaw para sa residente", TABLE))

    def test_no_case_or_no_amount(self):
        self.assertEqual("", false_split(ans("Yes, the gym has lights for an additional ₱20.00."), "may ilaw ba?", TABLE))
        self.assertEqual("", false_split(ans("Residents and non-residents may apply."), "who can rent?", TABLE))


class DeclineLabel(unittest.TestCase):
    def test_a_fact_with_an_amount_is_not_a_decline(self):
        a = ans("Oo, dagdag na ₱20.00 ang ilaw, at para sa non-resident, hindi nakasaad sa Charter.")
        self.assertFalse(declines(a))
        self.assertIn("Source:", render(a, "tl", {"1": ("Charter.pdf p.5", TABLE[0])}))

    def test_a_real_decline_still_declines(self):
        self.assertTrue(declines(ans("Hindi nakasaad sa mga dokumento ang bayad para dito.")))
        self.assertTrue(declines(ans("The documents do not say.", confirm=True)))
        self.assertTrue(declines(ans("Can only help with barangay services.")))


if __name__ == "__main__":
    unittest.main()
