from datetime import date, datetime
import unittest
import urllib.error

import lumen_core as core


class TestLumenCore(unittest.TestCase):
    def test_identifiers_and_html_trimming(self):
        self.assertEqual(core.find_identifier_in_text("ISBN 978-0-306-40615-7"), "9780306406157")
        self.assertEqual(core.find_identifier_in_text("ISBN-10: 0-596-52068-9"), "0596520689")
        self.assertEqual(core.find_identifier_in_text("bad 978-0-306-40615-8"), "")
        self.assertEqual(core.find_identifier_in_text("(doi:10.1007/s11192-017-2258-z)"), "10.1007/s11192-017-2258-z")
        self.assertEqual(core.find_identifier_in_text("<p>10.1000/xyz</p>"), "10.1000/xyz")
        self.assertEqual(core.find_identifier_in_text("{10.1000/xyz}"), "10.1000/xyz")
        self.assertEqual(core.find_identifier_in_text("10.1000/ y luego 10.1038/s41586-020-2649-2"), "10.1038/s41586-020-2649-2")
        sici = "10.1002/(SICI)1097-0266(199708)18:7<509::AID-SMJ882>3.0.CO;2-Z"
        self.assertEqual(core.find_identifier_in_text(f"Ref ({sici})."), sici)
        self.assertEqual(core.normalize_doi("https://dx.doi.org/10.1038/s41586-020-2649-2"), "10.1038/s41586-020-2649-2")

    def test_authors_bibkey_and_escape(self):
        self.assertEqual(core.first_author_surname(", foo"), "foo")
        self.assertEqual(core.first_author_surname("   ,  "), "")
        self.assertEqual(core.first_author_surname("García Márquez, Gabriel"), "Márquez")
        self.assertEqual(core.make_bibkey("Doe", "2024", "..."), "doe2024doc")
        self.assertEqual(core.make_bibkey("García", "2024", "€€€"), "garcia2024doc")
        self.assertEqual(core.make_bibkey("López", "2024", "El análisis"), "lopez2024analisis")
        self.assertEqual(core.bibtex_escape("}{"), "")
        self.assertEqual(core.bibtex_escape("}a{"), "a")
        self.assertEqual(core.bibtex_escape("{a} {b}"), "{a} {b}")
        self.assertEqual(core.bibtex_escape(r"\&"), r"\&")
        self.assertEqual(core.bibtex_escape(r"\\&"), r"\\\&")
        self.assertEqual(core.bibtex_escape("100% of A & B #1"), r"100\% of A \& B \#1")

    def test_format_bibtex_entry_types(self):
        self.assertTrue(
            core.format_bibtex("T", "Paul Krugman, Maurice Obstfeld", "2022", "9780306406157", venue="Pearson").startswith("@book{")
        )
        self.assertTrue(
            core.format_bibtex("T", "A. Author", "2022", "10.1000/xyz", venue="Nature").startswith("@article{")
        )
        self.assertTrue(
            core.format_bibtex("T", "A. Author", "2022", "10.1000/xyz").startswith("@misc{")
        )

    def test_fetch_metadata_http_error_and_isbn_fallback(self):
        def fake_429(url):
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)

        for query in ("10.1000/xyz", "quantum mechanics"):
            with self.assertRaisesRegex(ValueError, "429"):
                core.fetch_metadata_online(query, get_json=fake_429)

        calls = []

        def fake_gb_500_ol_ok(url):
            calls.append(url)
            if "googleapis" in url:
                raise urllib.error.HTTPError(url, 500, "Server Error", None, None)
            return {
                "ISBN:9780306406157": {
                    "title": "Fallback Book",
                    "authors": [{"name": "Ada Lovelace"}],
                    "publish_date": "1999",
                    "publishers": [{"name": "Press"}],
                    "cover": {"medium": "https://example.com/c.jpg"},
                }
            }

        meta = core.fetch_metadata_online("978-0-306-40615-7", get_json=fake_gb_500_ol_ok)
        self.assertEqual(meta["title"], "Fallback Book")
        self.assertEqual(meta["author"], "Ada Lovelace")
        self.assertEqual(len(calls), 2)

        def fake_gb_500_ol_empty(url):
            if "googleapis" in url:
                raise urllib.error.HTTPError(url, 500, "Server Error", None, None)
            return {}

        with self.assertRaisesRegex(ValueError, "500"):
            core.fetch_metadata_online("978-0-306-40615-7", get_json=fake_gb_500_ol_empty)

        def fake_gb_empty_ol_429(url):
            if "googleapis" in url:
                return {"items": []}
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)

        with self.assertRaisesRegex(ValueError, "429"):
            core.fetch_metadata_online("978-0-306-40615-7", get_json=fake_gb_empty_ol_429)

        def fake_doi_404(url):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

        with self.assertRaisesRegex(ValueError, "no conoce ese DOI"):
            core.fetch_metadata_online("10.1000/missing", get_json=fake_doi_404)

    def test_split_math_and_overdue(self):
        self.assertEqual(core.split_math("cuesta $5 y el otro $10"), [("text", "cuesta $5 y el otro $10")])
        self.assertEqual(core.split_math(r"\$$x=1\$$"), [("text", r"\$$x=1\$$")])
        self.assertEqual(core.split_math(r"\\$$x=1$$"), [("text", r"\\"), ("block", "x=1")])
        self.assertEqual(
            core.split_math(r"$$x=1$$ y $y=2$."),
            [("block", "x=1"), ("text", " y "), ("inline", "y=2"), ("text", ".")],
        )
        self.assertEqual(core.split_math("$$$$"), [("text", "$$$$")])
        self.assertEqual(core.split_math(r"$$a$$$$b$$"), [("block", "a"), ("block", "b")])

        today = date(2026, 12, 19)
        self.assertIs(core.is_overdue(0, today), False)
        self.assertIs(core.is_overdue(datetime(2026, 12, 19, 0, 0).timestamp(), today), False)
        self.assertIs(core.is_overdue(datetime(2026, 12, 18, 23, 59).timestamp(), today), True)
        self.assertEqual(core.days_until(datetime(2026, 12, 20, 12, 0).timestamp(), today), 1)


if __name__ == "__main__":
    unittest.main()
