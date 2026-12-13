import unittest
from unittest.mock import patch
import chat
from chat_search import contextual_query, focused_excerpt, features


def passage(text, section, document_id=2, score=0.68):
    return {"text": text, "section": section, "documentTitle": f"Document {document_id}", "documentId": document_id, "similarity": score}


PET_REG = passage("1. Ang alagang aso at pusa ay dapat magparehistro tuwing Enero hanggang Marso.\n\n2. Ang pagpaparehistro ay may bayad na ₱50.00 bawat alaga para sa processing fee.\n\n3. Ang anti-rabies vaccination ay LIBRE (₱0.00) tuwing unang Sabado mula 8:00 AM hanggang 3:00 PM.", "Pagpaparehistro at Libreng Bakuna")
LEAGUE_REG = passage("Kailangang magsumite ng Barangay ID at Parental Consent Waiver. Ang registration fee sa paliga ay ₱0.00.", "Mga Requisitos sa Registration", 1, 0.80)
LEAGUE_TIME = passage("Gaganapin ang laro sa paliga tuwing Sabado at Linggo sa Covered Court.", "Iskedyul at Lokasyon ng Laro", 1, 0.72)
PENALTIES = passage("Mga parusa para sa alagang aso:\n\n- Unang Paglabag: Pormal na babala.\n\n- Ikalawang Paglabag (Second Offense): Multa na ₱500.00 o walong (8) oras na community service.\n\n- Ikatlong Paglabag: Multa na ₱1,500.00.", "Mga Multa at Parusa", 2, 0.65)
LEASH = passage("1. Bawal ang pagpapagala ng aso nang walang tali.\n\n2. Ang tali ng aso ay hindi lalampas sa 1.5 metro at dapat may dalang plastic bag.", "Pagpapagala ng Hayop", 2, 0.69)


class ChatTests(unittest.TestCase):
    def setUp(self):
        config = patch.multiple(chat, SUPABASE_URL="https://example.test", SUPABASE_KEY="test")
        config.start()
        self.addCleanup(config.stop)

    def answer(self, query, sources, history=None):
        with patch.object(chat, "_embed", return_value=[1]), patch.object(chat, "_retrieve", return_value=sources):
            return chat.answer_query(query, history)

    def test_hybrid_ranking_avoids_wrong_registration_fee(self):
        result = self.answer("How much is the dog registration fee?", [LEAGUE_REG, PET_REG])
        self.assertIn("₱50.00", result["answer"])
        self.assertNotIn("₱0.00", result["answer"])
        self.assertEqual(result["citations"][0]["documentTitle"], "Document 2")

    def test_short_taglish_and_typo_are_supported(self):
        result = self.answer("Magkano pa rehistrro ng asoo?", [LEAGUE_REG, PET_REG])
        self.assertIn("₱50.00", result["answer"])

    def test_specific_offense_preserves_exact_penalty(self):
        result = self.answer("Magkano ang second offense pag pinabayaan aso?", [PET_REG, PENALTIES])
        self.assertIn("₱500.00 o walong (8) oras na community service", result["answer"])
        self.assertNotIn("Pormal na babala", result["answer"])
        self.assertNotIn("₱1,500.00", result["answer"])

    def test_complete_negative_and_condition_are_preserved(self):
        result = self.answer("Gaano kahaba ang leash?", [LEASH])
        self.assertIn("hindi lalampas sa 1.5 metro", result["answer"])
        self.assertIn("dapat may dalang plastic bag", result["answer"])
        self.assertNotIn("Bawal ang pagpapagala", result["answer"])

    def test_multi_section_question_has_two_citations(self):
        result = self.answer("Ano requirements at schedule ng paliga?", [LEAGUE_REG, LEAGUE_TIME])
        self.assertIn("Parental Consent", result["answer"])
        self.assertIn("Sabado at Linggo", result["answer"])
        self.assertEqual(len(result["citations"]), 2)

    def test_short_followup_uses_previous_topic(self):
        result = self.answer("Magkano naman?", [LEAGUE_REG, PET_REG], [{"role": "user", "content": "Ano requirements ng registration ng aso?"}])
        self.assertIn("₱50.00", result["answer"])

    def test_new_topic_does_not_inherit_old_topic(self):
        result = self.answer("Magkano barangay clearance?", [LEAGUE_REG, PET_REG], [{"role": "user", "content": "Paano magparehistro ng aso?"}])
        self.assertEqual(result["citations"], [])

    def test_stale_topic_is_not_resurrected(self):
        history = [{"role": "user", "content": "Paano registration ng aso?"}, {"role": "user", "content": "How do I cook pasta?"}]
        self.assertEqual(contextual_query("Magkano?", history), "Magkano?")

    def test_ambiguous_price_question_requests_context_without_search(self):
        with patch.object(chat, "_embed") as embed:
            result = chat.answer_query("Magkano?")
        embed.assert_not_called()
        self.assertIn("Anong paksa", result["answer"])
        self.assertEqual(result["citations"], [])

    def test_unrelated_high_similarity_still_has_no_answer(self):
        high = {**PET_REG, "similarity": 0.99}
        result = self.answer("Magkano clearance processing fee?", [high])
        self.assertEqual(result["citations"], [])

    def test_no_documents_falls_back(self):
        self.assertEqual(self.answer("Gaano kahaba ang leash?", [])["citations"], [])

    def test_answer_does_not_cache_withdrawn_documents(self):
        with patch.object(chat, "_embed", return_value=[1]), patch.object(chat, "_retrieve", side_effect=[[PET_REG], []]) as retrieve:
            self.assertTrue(chat.answer_query("Magkano rehistro ng aso?")["citations"])
            self.assertFalse(chat.answer_query("Magkano rehistro ng aso?")["citations"])
        self.assertEqual(retrieve.call_count, 2)

    def test_focused_answer_is_contained_in_source(self):
        excerpt = focused_excerpt("Magkano second offense?", PENALTIES)
        self.assertIn(excerpt, PENALTIES["text"])

    def test_greeting_does_not_need_search(self):
        with patch.object(chat, "_embed") as embed:
            result = chat.answer_query("Hello")
        embed.assert_not_called()
        self.assertEqual(result["citations"], [])

    def test_missing_config_is_reported(self):
        with patch.object(chat, "SUPABASE_URL", ""):
            with self.assertRaises(chat.ChatUnavailable):
                chat.answer_query("Gaano kahaba ang leash?")


if __name__ == "__main__":
    unittest.main()
