"""Synthetic tests for lexical retrieval and fusion."""

import unittest

from retrieval.lexical import LexicalIndex, rrf, tokenize


class LexicalTests(unittest.TestCase):
    def test_multilingual_strengths_and_stopwords(self):
        tokens = tokenize("What is 0.5 mg తెలుగు మందు D-cold 500mg?")
        self.assertIn("0.5mg", tokens)
        self.assertIn("తెలుగు", tokens)
        self.assertIn("మందు", tokens)
        self.assertIn("d-cold", tokens)
        self.assertIn("cold", tokens)
        self.assertIn("500mg", tokens)
        self.assertNotIn("what", tokens)
        self.assertIn("not", tokenize("not available"))

    def test_rank_filter_and_ties(self):
        index = LexicalIndex({
            "b": "syrup 0.5 mg",
            "a": "syrup 0.5 mg",
            "c": "tablet",
            "d": "ointment",
            "e": "capsule",
            "f": "drops",
        })
        self.assertEqual(index.rank("syrup", {"a", "b", "c"}), ["a", "b"])
        self.assertEqual(index.rank("0.5mg", {"b", "c"}), ["b"])
        self.assertEqual(index.rank("unknown", {"a"}), [])
        self.assertEqual(index.rank("what is the", {"a"}), [])
        self.assertEqual(index.rank("syrup", set()), [])

    def test_empty_corpus(self):
        self.assertEqual(LexicalIndex({}).rank("syrup", {"a"}), [])
        self.assertEqual(LexicalIndex({"a": "the"}).rank("syrup", {"a"}), [])

    def test_joined_and_spaced_strengths(self):
        index = LexicalIndex({
            "a": "sample 650mg", "b": "sample 0.5 mg", "c": "sample 5ml",
            "d": "tablet", "e": "ointment", "f": "capsule", "g": "drops",
        })
        self.assertIn("a", index.rank("650 mg", {"a"}))
        self.assertIn("b", index.rank("0.5mg", {"b"}))
        self.assertIn("c", index.rank("5 ml", {"c"}))

    def test_rrf(self):
        self.assertEqual(rrf(["a", "b"], ["b", "a"]), ["a", "b"])
        self.assertEqual(rrf(["a", "a", "b"], ["b", "c", "c"]), ["b", "a", "c"])
        self.assertEqual(rrf([], ["x", "y"]), ["x", "y"])
        self.assertEqual(rrf([], []), [])
        with self.assertRaises(ValueError):
            rrf([], [], -1)


if __name__ == "__main__":
    unittest.main()
