"""Tests that need no model: which messages answer the bot's own offer, and which are questions of their own."""
import unittest
import answer, chat, followup, messages

ANSWER = {"tl": "Ang bayad ay ₱1,000.00.\n\nGusto n'yo rin po ba ng requirements, steps at processing time?\n\nPara sigurado, paki-confirm po ang bayad at proseso sa Barangay Hall.\n\nSource: x.pdf p.1",
          "en": "The fee is ₱80.00.\n\nWould you like who can apply, the requirements and the steps too?\n\nSource: x.pdf p.1"}
PICK = f"{messages.KINDS['en']}\n\n- **Business clearances and permits**\n- **Other clearances and permits**: demolition, film shooting, worker’s permit\n\n{messages.WHICH['en']} {messages.NOT_LISTED['en']}\n\nSource: x.pdf p.1"


def chat_of(*turns):
    return [{"role": "assistant" if i % 2 else "user", "content": t} for i, t in enumerate(turns)]


class FollowupTests(unittest.TestCase):
    def test_every_offer_can_be_read_back(self):
        import itertools
        for lang in ("en", "tl"):
            for n in (1, 2, 3):
                for kinds in itertools.combinations(followup._ORDER, n):
                    line = messages.OFFER_LINE[lang].format(answer.joined(kinds, lang))
                    self.assertEqual(followup.offered("x\n\n" + line + "\n\nSource: y"), (list(kinds), lang))

    def test_yes(self):
        for lang, want in (("tl", ["requirements", "steps", "time"]), ("en", ["who", "requirements", "steps"])):
            for text in ("yes please", "Yes", "yes po", "sure", "sige", "sige po", "opo", "oo po", "OO", "go", "ok", "okay po", "yes, all of them", "lahat po", "sge", "yup", "please", "of course", "sige go", "opo salamat", "Yes, thank you!", "gusto ko po"):
                got = followup.read(text, chat_of("q", ANSWER[lang]))
                self.assertTrue(got and got["do"] == "give" and got["want"] == want, (text, got))

    def test_part(self):
        for text, want in (("steps lang", ["steps"]), ("yung requirements", ["requirements"]), ("just the requirements please", ["requirements"]), ("requirements po", ["requirements"]), ("yes, the steps", ["steps"]),
                           ("requirements at steps", ["requirements", "steps"]), ("processing time lang po", ["time"]), ("gaano katagal?", ["time"]), ("requirements lang, hindi steps", ["requirements"]), ("not the steps", ["requirements", "time"])):
            got = followup.read(text, chat_of("q", ANSWER["tl"]))
            self.assertTrue(got and got["do"] == "give" and got["want"] == want, (text, got))
        self.assertEqual(followup.read("steps lang", chat_of("q", ANSWER["tl"]))["rest"], ["requirements", "time"])

    def test_no(self):
        for text in ("no", "No thanks", "hindi na", "hindi na po", "hindi na po, salamat", "ok na po", "okay na", "huwag na", "wag na po", "ayoko", "never mind", "saka na", "I'm good", "nope", "not now"):
            got = followup.read(text, chat_of("q", ANSWER["tl"]))
            self.assertTrue(got and got["do"] == "no", (text, got))

    def test_a_question_of_its_own_stays_a_question(self):
        for text in ("magkano ang cedula?", "requirements for a business permit", "saan ang barangay hall", "yes or no lang, may bayad ba ang cedula?", "how do i report noise", "sino ang kapitan", "para sa senior?", "oo may valid id ako", "where?", "bakit hindi libre?", "steps for renting the court", "salamat po", "hello"):
            got = followup.read(text, chat_of("q", ANSWER["tl"]))
            self.assertTrue(got is None or got["do"] == "ask", (text, got))
        self.assertEqual(followup.read("no, how much is a cedula?", chat_of("q", ANSWER["en"])), {"do": "ask", "text": "how much is a cedula?"})
        self.assertEqual(followup.read("Hindi na po. Magkano ang cedula?", chat_of("q", ANSWER["tl"]))["text"], "Magkano ang cedula?")

    def test_without_an_offer(self):
        plain = chat_of("paano kumuha ng cedula", "Pumunta sa hall.\n\nSource: x.pdf p.1")
        self.assertEqual(followup.read("yes please", plain)["do"], "what")
        self.assertEqual(followup.read("yes", [])["do"], "what")
        self.assertIsNone(followup.read("ok salamat", plain)); self.assertIsNone(followup.read("sige", plain)); self.assertIsNone(followup.read("magkano?", plain))
        self.assertEqual(followup.read("steps lang", plain)["want"], ["steps"])

    def test_yes_after_a_no_takes_the_same_offer(self):
        h = chat_of("magkano ang cedula", ANSWER["tl"], "hindi na", messages.DECLINED["tl"])
        got = followup.read("sige pala, yes", h)
        self.assertTrue(got is None or got["do"] in ("give", "ask"))
        self.assertEqual((followup.read("yes please", h)["do"], followup.read("yes please", h)["turn"]), ("give", 0))

    def test_pick(self):
        h = chat_of("how do i get a barangay clearance", PICK)
        for text, title in (("business", "Business clearances and permits"), ("the first one", "Business clearances and permits"), ("2", "Other clearances and permits"), ("film shooting", "film shooting"), ("demolition po", "demolition")):
            self.assertEqual(followup.read(text, h).get("choice"), title, text)
        self.assertEqual(followup.read("yes", h)["do"], "again"); self.assertIsNone(followup.read("magkano ang cedula", h))

    def test_context(self):
        chat._resolved.clear(); chat.asking_for = lambda s, w, l: f"{'+'.join(w)}|{s}"
        h = chat_of("Magkano ang upa sa basketball court ng residente?", ANSWER["tl"])
        got = chat.in_context("yes please", h)
        self.assertEqual((got["question"], got["tagalog"], got["want"]), ("requirements+steps+time|Magkano ang upa sa basketball court ng residente?", True, ["requirements", "steps", "time"]))
        self.assertEqual(chat.in_context("hindi na po", h)["say"], messages.DECLINED["tl"])
        self.assertNotIn("want", chat.in_context("Paano po magreklamo laban sa maingay na videoke?", h))
        self.assertEqual(chat.earlier_questions("magkano?", h + chat_of("hindi na po", messages.DECLINED["tl"])), ["Magkano ang upa sa basketball court ng residente?"])


class KindTests(unittest.TestCase):
    def docs(self):
        from langchain_core.documents import Document
        make = lambda source, heading, text: Document(page_content=text, metadata={"source": source, "heading": heading, "page": 0})
        return [make("c.pdf", "Article II. Business clearances and permits", "Article II. Business clearances and permits (Barangay Milagrosa)\nSection 1. Eligible applicants. Owners."),
                make("c.pdf", "Article III. Other clearances and permits", "Article III\nSection 1. Coverage. Demolition, film shooting,\nworker’s permit.\nSection 2. Eligible applicants. All."),
                make("c.pdf", "Article IV. Community Tax Certificate", "Section 1. Coverage. Individuals."), make("c.pdf", "Article V. Barangay certifications", "Section 1. Coverage.\n• Residency: jobs\n• Indigency: help\nSection 2. x"),
                make("r.pdf", "BARANGAY RESOLUTION TO ENCOURAGE THE PARTICIPATION OF COMPLAINANTS AND", "WHEREAS, clearances are suspended")]

    def test_one_word_for_several_services(self):
        kinds = lambda q: [t for t, _, _ in chat.service_kinds(q, self.docs())]
        both = ["Business clearances and permits", "Other clearances and permits"]
        for q in ("how do i get a barangay clearance", "how to get barangay clearance?", "ano mga type na barangay clearance?", "Paano kumuha ng barangay clearance sa Milagrosa?", "what permits are available?", "requirements for a permit"): self.assertEqual(kinds(q), both, q)
        for q in ("how do i get a business clearance", "paano kumuha ng cedula", "how do i get a clearance for a film shooting", "magkano ang barangay clearance ng negosyo", "how do i file a complaint", "what services are available?", "hello"): self.assertEqual(kinds(q), [], q)
        self.assertIn("residency, indigency", [c for _, c, _ in chat.service_kinds("what kinds of certifications are there", self.docs())])

    def test_a_resolution_is_not_a_service(self):
        titles = [d.page_content for d in chat.catalog(self.docs())]
        self.assertEqual(len(titles), 4); self.assertFalse(any("RESOLUTION" in t for t in titles))
        self.assertEqual(len(chat.catalog(self.docs()[-1:])), 1)  # when nothing else is there, it is named


class ShapeOfAcceptedOffer(unittest.TestCase):
    def test_only_what_was_offered(self):
        a = answer.Answer(answer="Para sa business permit.", requirements=["Form"], steps=["Punan"], fee=["₱5.00"], who=["Lahat"], sources=["1"])
        text = answer.render(a, "tl", {"1": ("x.pdf p.1", "[x] text")}, "q", ["requirements", "steps", "time"], [])
        self.assertIn("Mga kailangan", text); self.assertIn("Mga hakbang", text); self.assertNotIn("Bayad", text); self.assertNotIn("Sino ang", text); self.assertNotIn("Gusto n'yo", text)
        self.assertIn("Walang nakasaad sa documents tungkol sa processing time.", text)


if __name__ == "__main__": unittest.main()
