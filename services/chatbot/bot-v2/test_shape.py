"""Tests that need no model: what a reply holds for the kind of question, the language of a question, typo repair and the chat window."""
import unittest
import answer, chat

PASSAGES = {"1": ("Charter.pdf p.5", "[Charter of Barangay Milagrosa > Rental]\nSection 6. Rates.")}


def reply(**kw):
    a = answer.Answer(answer=kw.pop("say", "Ang bayad ay ₱300.00 kada oras."))
    for k, v in kw.items(): setattr(a, k, v)
    return a


class ShapeTests(unittest.TestCase):
    def test_kinds_of_question(self):
        self.assertEqual(answer.aspects("magkano reserve sa court"), ["fee"])
        self.assertEqual(answer.aspects("What do I need to bring?"), ["requirements"])
        self.assertEqual(answer.aspects("paano mag-apply ng cedula"), ["steps"])
        self.assertEqual(answer.aspects("ilaw sa court"), [])
        self.assertEqual(answer.narrow("paano magreklamo"), [])  # how-to asks for the whole thing
        self.assertEqual(answer.narrow("magkano ang cedula?"), ["fee"])

    def test_fee_question_gets_the_fee_and_an_offer(self):
        a = reply(requirements=["Valid ID"], steps=["Punan ang form"], time=["5 and 3 minutes"], where=["Barangay Milagrosa"])
        text = answer.render(a, "tl", PASSAGES, "magkano reserve sa court")
        self.assertIn("₱300.00", text)
        for gone in ("Mga hakbang", "Mga kailangan", "Saan", "Gaano katagal"): self.assertNotIn(gone, text)
        self.assertIn("Gusto n'yo rin po ba ng requirements, steps at processing time?", text)

    def test_english_offer(self):
        text = answer.render(reply(say="The fee is ₱300.00.", requirements=["Valid ID"]), "en", PASSAGES, "how much is it")
        self.assertIn("Would you like the requirements too?", text)
        self.assertNotIn("Requirements:", text)

    def test_requirements_question_keeps_requirements_only(self):
        a = reply(say="Kailangan ng Valid ID.", requirements=["Valid ID"], fee=["₱50.00"], steps=["x"])
        text = answer.render(a, "tl", PASSAGES, "ano ang kailangan ko")
        self.assertIn("Mga kailangan", text); self.assertNotIn("Bayad:", text); self.assertIn("at bayad?", text)

    def test_how_to_keeps_everything_but_the_barangays_own_name(self):
        a = reply(say="Ganito.", requirements=["Valid ID"], steps=["Punan ang form"], where=["Barangay Milagrosa", "Barangay Treasurer"])
        text = answer.render(a, "tl", PASSAGES, "paano mag-reserve")
        self.assertIn("Mga hakbang", text); self.assertIn("Barangay Treasurer", text); self.assertNotIn("- Barangay Milagrosa", text)

    def test_fee_line_that_repeats_the_answer_is_dropped(self):
        a = reply(say="Ang ilaw ay dagdag na ₱50.00.", fee=["Basketball Court lights Additional ₱50.00"])
        self.assertNotIn("Bayad:", answer.render(a, "tl", PASSAGES, "magkano ilaw"))
        a = reply(say="₱100.00 para sa Worker’s Permit.", fee=["₱100.00 for a Worker’s Permit; ₱1,000.00 otherwise"])
        self.assertIn("Bayad:", answer.render(a, "tl", PASSAGES, "magkano"))  # it adds an amount

    def test_bare_duration_is_labelled_and_tagalog_steps_are_not_mangled(self):
        text = answer.render(reply(say="Ganito.", time=["5 and 3 minutes"], steps=["Payment shall be made and an Official Receipt issued."]), "tl", PASSAGES, "paano")
        self.assertIn("Tagal ng mga hakbang: 5 at 3 minuto", text)
        self.assertIn("made and an Official Receipt", text)


class LanguageTests(unittest.TestCase):
    def test_typos_and_short_questions(self):
        self.assertTrue(chat.is_tagalog("magkkano ilaw"))
        self.assertFalse(chat.is_tagalog("how mcuh is the hall"))
        self.assertTrue(chat.is_tagalog("MAGKANO PA ILAW SA COURT?"))
        self.assertFalse(chat.is_tagalog("ilaw"))
        self.assertTrue(chat.is_tagalog("ilaw", [{"role": "user", "content": "magkano ang cedula"}]))
        self.assertFalse(chat.is_tagalog("ilaw", [{"role": "user", "content": "how much is the hall"}]))

    def test_the_current_question_wins_over_the_chat(self):
        history = [{"role": "user", "content": "magkano ang cedula"}]
        self.assertFalse(chat.is_tagalog("what do I need to bring?", history))

    def test_reply_in_the_other_language(self):
        self.assertTrue(chat.off_language("The passages do not state the cost of a light.", True))
        self.assertFalse(chat.off_language("Ang ilaw ay dagdag na ₱50.00 para sa Basketball Court.", True))
        self.assertTrue(chat.off_language("Ang bayad ay hindi nakasaad sa mga dokumento.", False))
        self.assertFalse(chat.off_language("Valid ID and Official Receipt", True))


class SearchTextTests(unittest.TestCase):
    def test_capitals_and_typos(self):
        self.assertEqual(chat.calm("MAGKANO PA ILAW SA COURT?"), "magkano pa ilaw sa court?")
        self.assertEqual(chat.calm("Magkano ang Cedula?"), "Magkano ang Cedula?")
        known = {"magkano", "court", "lights", "ilaw"}
        self.assertEqual(chat.repair("magkkano ilaw", known), "magkkano ilaw magkano")
        self.assertEqual(chat.repair("magkano ilaw sa court", known), "magkano ilaw sa court")
        self.assertEqual(chat.repair("x12345 qz", known), "x12345 qz")


class PeopleAndTextingTests(unittest.TestCase):
    def test_who_holds_a_role_questions(self):
        for q in ("who is the treasurer?", "sino ang kagawad?", "Who are the kagawads", "sino ang punong barangay"):
            self.assertTrue(chat.lookup_person(q), q)
        for q in ("who can apply?", "sino ang pipirma sa barangay clearance?", "who signs the clearance", "what is the fee?"):
            self.assertFalse(chat.lookup_person(q), q)

    def test_a_name_must_stand_next_to_the_role(self):
        from langchain_core.documents import Document
        pool = [Document(page_content="Section 3. Officials. The Punong Barangay is Alejandro H. Cuizon. The Barangay Secretary\nis Raul H. Silvestre.\nSigned by the Barangay Treasurer and the Punong Barangay."),
                Document(page_content="Barangay Admin Staff and Barangay Treasurer."), Document(page_content="Barangay Admin Staff."), Document(page_content="Admin Staff pays at the hall."), Document(page_content="Barangay Admin Staff signs."), Document(page_content="the barangay, the secretary, the punong barangay and the staff")]
        self.assertTrue(chat.grounded_person("The Barangay Secretary is Raul H. Silvestre.", "who is the barangay secretary?", pool))
        self.assertFalse(chat.grounded_person("The Barangay Secretary is Raul H. Silvestre.", "who is the treasurer?", pool))
        self.assertFalse(chat.grounded_person("The Barangay Admin Staff and Barangay Treasurer.", "who is the treasurer?", pool))

    def test_texting_and_typos_of_everyday_words(self):
        self.assertEqual(chat.tidy("mgkn ang sedula"), "magkano ang sedula")
        self.assertEqual(chat.tidy("magkkano ilaw"), "magkano ilaw")
        self.assertEqual(chat.tidy("Magkano ang cedula?"), "Magkano ang cedula?")
        known = {"magkano", "multipurpose", "hall"} | chat._TL | chat._EN
        self.assertIn("multipurpose hall", chat.repair("mltprps hll", known))
        self.assertTrue(chat.is_tagalog("mgkn ilw sa court"))


class WindowTests(unittest.TestCase):
    def test_follow_up_sees_completed_earlier_questions_and_no_answers(self):
        h = [{"role": "user", "content": "magkano ang cedula?"}, {"role": "assistant", "content": "₱50 ni Alejandro"}]
        self.assertEqual(chat.earlier_questions("magkano?", h), ["magkano ang cedula?"])
        chat._resolved[chat._chat_key(["magkano ang cedula?"], "ano ang dadalhin?")] = "Ano ang dadalhin para sa cedula?"
        h += [{"role": "user", "content": "ano ang dadalhin?"}, {"role": "assistant", "content": "ID"}]
        self.assertEqual(chat.earlier_questions("magkano?", h)[-1], "Ano ang dadalhin para sa cedula?")
        other = [{"role": "user", "content": "ano ang dadalhin?"}]  # the same words in another chat never find it
        self.assertEqual(chat.earlier_questions("magkano?", other), ["ano ang dadalhin?"])

    def test_only_ten_questions_are_looked_at(self):
        h = []
        for n in range(15): h += [{"role": "user", "content": f"tanong blg {n}"}, {"role": "assistant", "content": "x"}]
        got = chat.earlier_questions("magkano?", h)
        self.assertLessEqual(len(got), 5); self.assertEqual(got[-1], "tanong blg 14")


if __name__ == "__main__":
    unittest.main()
