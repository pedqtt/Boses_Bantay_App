"""Tests for similar.py and /api/similar that need no model: the search model is replaced by a tiny stand-in."""
import unittest
import similar


class Stand:
    """Gives questions made of the same words the same direction; different words, other directions."""
    def embed_documents(self, texts):
        words = sorted({w for t in texts for w in t.split()} | {"a", "b", "c", "d"})
        return [[1.0 if w in t.split() else 0.0 for w in words] for t in texts]


class SimilarTests(unittest.TestCase):
    def setUp(self):
        similar._vectors.clear(); similar._model = Stand()

    def test_same_words_ignoring_capitals_and_marks(self):
        self.assertEqual(similar.same_meaning("Magkano ang ilaw?", ["MAGKANO ANG ILAW", "ibang tanong"]), ["MAGKANO ANG ILAW"])

    def test_order_and_limits(self):
        others = [f"tanong {n}" for n in range(300)] + ["magkano ang ilaw"]
        self.assertEqual(similar.same_meaning("magkano ang ilaw", others), [])  # only the first 200 are looked at
        self.assertEqual(similar.same_meaning("x", ["x", "x ", "y"]), ["x", "x "])

    def test_bad_input_is_harmless(self):
        self.assertEqual(similar.same_meaning("", ["a"]), [])
        self.assertEqual(similar.same_meaning("a", []), [])
        self.assertEqual(similar.same_meaning("a", [None, 3, "a"]), ["a"])

    def test_model_failure_falls_back_to_same_words(self):
        class Broken:
            def embed_documents(self, texts): raise RuntimeError("busy")
        similar._model = Broken(); similar._vectors.clear()
        self.assertEqual(similar.same_meaning("Hello there", ["hello  there!", "other"]), ["hello  there!"])

    def test_long_text_is_trimmed(self):
        long = "word " * 500
        self.assertEqual(similar.same_meaning(long, [long]), [long])


if __name__ == "__main__":
    unittest.main()
