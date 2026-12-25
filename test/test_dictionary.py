import json
import tempfile
import unittest
from pathlib import Path

from dictionary import DictionaryStore, clean_selected_term, normalize_term


class TestDictionaryStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.store = DictionaryStore(self.tmp / "dictionary.db")

    def tearDown(self):
        self._tmp.cleanup()

    def test_clean_and_normalize_term(self):
        self.assertEqual(clean_selected_term("«in-\nflación»,"), "inflación")
        self.assertEqual(normalize_term("  “Ecuación”!! "), "ecuacion")
        self.assertEqual(normalize_term("Árbol."), "arbol")
        self.assertEqual(normalize_term(""), "")

    def test_import_json_list_and_map(self):
        j1 = self.tmp / "es_glosario.json"
        j1.write_text(
            json.dumps(
                [
                    {
                        "term": "Ecuación",
                        "definition": "Igualdad matemática con una o más incógnitas.",
                        "pos": "s. f.",
                        "examples": ["Resuelve la ecuación cuadrática."],
                    },
                    {
                        "term": "Luz",
                        "definition": "Radiación electromagnética visible.",
                        "pos": "s. f.",
                    },
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        info1 = self.store.import_file(j1, name="Glosario ES", lang="es")
        self.assertEqual(info1.entries_count, 2)

        j2 = self.tmp / "en_map.json"
        j2.write_text(
            json.dumps({"entropy": "Measure of disorder in a system.", "run": "Move quickly on foot."}),
            encoding="utf-8",
        )
        info2 = self.store.import_file(j2, name="Mini EN", lang="en")
        self.assertEqual(info2.entries_count, 2)
        self.assertEqual(self.store.total_entries(), 4)

        hits = self.store.lookup("«ecuacion».", lang="es")
        self.assertTrue(hits)
        self.assertEqual(hits[0].term, "Ecuación")
        self.assertEqual(hits[0].match_type, "exact")
        self.assertIn("cuadrática", hits[0].examples)

        hits_pl = self.store.lookup("luces", lang="es")
        self.assertTrue(hits_pl)
        self.assertEqual(hits_pl[0].term, "Luz")
        self.assertEqual(hits_pl[0].match_type, "lemma")

        hits_eq = self.store.lookup("ecuaciones", lang="es")
        self.assertTrue(hits_eq)
        self.assertEqual(hits_eq[0].term, "Ecuación")
        self.assertEqual(hits_eq[0].match_type, "lemma")

        hits_en = self.store.lookup("running", lang="en")
        self.assertTrue(hits_en)
        self.assertEqual(hits_en[0].term, "run")
        self.assertEqual(hits_en[0].match_type, "lemma")

    def test_import_csv_and_tsv_without_header(self):
        csv_path = self.tmp / "glosario.csv"
        csv_path.write_text(
            "palabra,definicion,categoria,idioma\n"
            "Entalpía,Función de estado termodinámica.,s. f.,es\n"
            "Algoritmo,Conjunto finito de pasos.,s. m.,es\n",
            encoding="utf-8",
        )
        info_csv = self.store.import_file(csv_path, name="Ciencia CSV")
        self.assertEqual(info_csv.entries_count, 2)

        tsv_path = self.tmp / "stardict_simple.tsv"
        tsv_path.write_text("hermenéutica\tArte de interpretar textos.\n", encoding="utf-8")
        info_tsv = self.store.import_file(tsv_path, name="Filosofía TSV", lang="es")
        self.assertEqual(info_tsv.entries_count, 1)

        self.assertEqual(self.store.lookup("entalpia")[0].term, "Entalpía")
        self.assertEqual(self.store.lookup("hermeneutica")[0].term, "hermenéutica")

        pref = self.store.lookup("algo")
        self.assertEqual(pref[0].term, "Algoritmo")
        self.assertEqual(pref[0].match_type, "prefix")

        fts_hits = self.store.lookup("termodinámica")
        self.assertTrue(any(e.term == "Entalpía" for e in fts_hits))

    def test_history_saved_and_delete_cascade(self):
        tsv_path = self.tmp / "mini.tsv"
        tsv_path.write_text("axiom\tA self-evident truth.\n", encoding="utf-8")
        info = self.store.import_file(tsv_path, name="Mini", lang="en")

        self.store.lookup("axiom", lang="en", record_history=True, book_path="euclid.pdf")
        self.store.lookup("Axiom!", lang="en", record_history=True, book_path="euclid.pdf")
        hist = self.store.list_history()
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0].count, 2)
        self.assertFalse(hist[0].saved)

        self.store.set_saved("axiom", True, lang="en", book_path="euclid.pdf")
        saved = self.store.list_history(saved_only=True)
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0].saved)

        self.assertTrue(self.store.delete_dictionary(info.id))
        self.assertEqual(self.store.total_entries(), 0)
        self.assertEqual(self.store.lookup("axiom"), [])

    def test_invalid_file_raises(self):
        bad = self.tmp / "empty.json"
        bad.write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.import_file(bad)
        xml = self.tmp / "dict.xml"
        xml.write_text("<x/>", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.store.import_file(xml)


if __name__ == "__main__":
    unittest.main()
