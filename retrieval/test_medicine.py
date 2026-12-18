"""Synthetic tests for deterministic medicine resolution."""

import unittest

from retrieval.medicine import MedicineResolver


class MedicineTests(unittest.TestCase):
    def setUp(self):
        self.r = MedicineResolver([
            ("d650t", "Dolo 650 Tablet", "Dolo 650 TAB 15's"),
            ("d650s", "Dolo 650 Syrup", "Dolo 650 syrup 100 ml"),
            ("d500", "Dolo 500 Tablet", "Dolo 500 TAB"),
            ("e", "Ecosprin 75 Tablet", "Ecosprin 75"),
            ("ea", "Ecosprin AV 75 Capsule", "Ecosprin AV 75"),
            ("t20", "Telma 20 Tablet", "Telma 20"),
            ("t40", "Telma 40 Tablet", "Telma 40"),
            ("combo", "Samplemix 500/125 mg Tablet", "Samplemix 500 mg + 125 mg"),
            ("b12", "B12 Injection", "B12"),
            ("bad", "X", "Y"),
        ], ["Dolo 650 tab", "Telma 40 mg", "Unlisted syrup", "Ecosprin AV 75"])

    def codes(self, query):
        return self.r.resolve(query)["codes"]

    def test_misspellings_keep_strength_variant_and_form(self):
        self.assertEqual(self.codes("Show Dollo 650 tablets"), {"d650t"})
        self.assertEqual(self.codes("Temla 40"), {"t40"})
        self.assertEqual(self.codes("Ecosprinn AV 75"), {"ea"})
        self.assertFalse(self.codes("Dollo 750"))
        self.assertFalse(self.codes("Tellma 4"))
        self.assertEqual(self.r.resolve("Unlistd syrup")["raw_names"], {"Unlisted syrup"})

    def test_spelling_on_stored_side_and_code_lookup(self):
        resolver = MedicineResolver([("A", "Dolo 650 tab", "Dolo 650 tab")],
                                    ["Dollo 650", "Dollo 500", "Dollo 650 syrup"])
        self.assertEqual(resolver.raw_for_code("A"), {"Dollo 650"})
        self.assertEqual(resolver.raw_for_code("B"), set())
        self.assertEqual(resolver.resolve("Dolo 650")["raw_names"], {"Dollo 650", "Dollo 650 syrup"})
        self.assertTrue(resolver.conflicts("Dolo 650", "Dollo 500"))

    def test_ambiguous_spellings_and_real_brands(self):
        resolver = MedicineResolver([("X", "Dolo 650", ""), ("Y", "Dola 650", "")], [])
        self.assertEqual(resolver.resolve("Dolo 650")["codes"], {"X"})
        self.assertFalse(resolver.resolve("Doli 650")["codes"])

    def test_strength_resolves_tie_and_keeps_exact_raw_match(self):
        resolver = MedicineResolver([("X", "Dolo 650", ""), ("Y", "Dolly 20", "")],
                                    ["Dollo 650", "Dollo 500"])
        match = resolver.resolve("Show Dollo 650")
        self.assertEqual(match["codes"], {"X"})
        self.assertEqual(match["raw_names"], {"Dollo 650"})

    def test_strength_form_and_attached(self):
        self.assertEqual(self.codes("Do you have Dolo650?"), {"d650t", "d650s"})
        self.assertEqual(self.codes("Dolo 650 TAB"), {"d650t"})
        self.assertEqual(self.codes("Dolo650mg tablet"), {"d650t"})
        self.assertEqual(self.codes("Dolo 500 tablet"), {"d500"})
        self.assertEqual(self.codes("Dolo 750 tablet"), set())
        self.assertEqual(self.codes("B12 injection"), {"b12"})

    def test_variants_and_boundaries(self):
        self.assertEqual(self.codes("Ecosprin"), {"e", "ea"})
        self.assertEqual(self.codes("Ecosprin 75"), {"e"})
        self.assertEqual(self.codes("Ecosprin AV 75"), {"ea"})
        self.assertEqual(self.codes("Ecosprin XYZ 75"), set())
        self.assertEqual(self.codes("Telma 20 and Telma 40"), {"t20", "t40"})
        self.assertFalse(self.r.resolve("x y")["recognized"])
        self.assertFalse(self.r.resolve("notdolomol")["recognized"])

    def test_units_multi_strength_and_packs(self):
        self.assertEqual(self.codes("Samplemix 0.5 g / 125 mg"), {"combo"})
        self.assertEqual(self.codes("Samplemix 500/100 mg"), set())
        self.assertEqual(self.codes("Dolo 650 15'S"), {"d650t", "d650s"})
        self.assertEqual(self.codes("Telma 2 strips"), {"t20", "t40"})
        self.assertEqual(self.codes("Telma 40 mg 2 strips"), {"t40"})

    def test_raw_and_conflicts(self):
        self.assertEqual(self.r.resolve("Unlisted syrup")["raw_names"], {"Unlisted syrup"})
        self.assertTrue(self.r.conflicts("Telma 40", "Telma 20 mg"))
        self.assertFalse(self.r.conflicts("Telma 40", "Telma 40 mg"))
        self.assertTrue(self.r.conflicts("Ecosprin 75", "Ecosprin AV 75"))
        self.assertFalse(self.r.conflicts("Telma 40", "Telma"))
        self.assertTrue(self.r.conflicts("Dolo 650 tablet", "Dolo 650 syrup"))

    def test_query_words_and_exact_raw(self):
        self.assertEqual(self.codes("Dolo gurinchi messages chupinchandi"), {"d650t", "d650s", "d500"})
        self.assertEqual(self.codes("Does Telma come in strips?"), {"t20", "t40"})
        self.assertEqual(self.codes("Dolo 650mg availability"), {"d650t", "d650s"})
        resolver = MedicineResolver([], ["X", "Unlisted  15's", "A"])
        self.assertEqual(resolver.resolve(" unlisted 15'S ")["raw_names"], {"Unlisted  15's"})
        self.assertEqual(resolver.resolve("x")["raw_names"], {"X"})
        self.assertTrue(resolver.resolve("a")["recognized"])

    def test_normalized_self_match_never_conflicts(self):
        phrase = "Ecosprin AV 75 / Telma 40"
        resolver = MedicineResolver([], [phrase])
        query = "  ECOSPRIN   av 75 / telma 40  "
        self.assertIn(phrase, resolver.resolve(query)["raw_names"])
        self.assertFalse(resolver.conflicts(query, phrase))


if __name__ == "__main__":
    unittest.main()
