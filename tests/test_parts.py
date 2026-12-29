"""`pcbkit parts` and the catalog it reads, library/PARTS.md.

  python3 tests/test_parts.py     # plain Python: nothing here needs KiCad or the parts cache

The last class checks the real catalog, because the daily stock watch takes its list from it: a cell typed wrong there
would drop a part from the watch without a word.
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbkit import parts  # noqa: E402

PAGE = """# Parts

Text with a | in it.

## Built and working

### Logic

| Part | LCSC | Package | Alert below | Use |
| --- | --- | --- | --- | --- |
| LVC1 | C100 | SOT-23 | – | level shifter |
| AHCT1 | C200 | SC-70 | 1000 / 20 | buffer |

## Designed in, not built yet

| Part | LCSC | Package | Alert below | Use | Proven by |
| --- | --- | --- | --- | --- | --- |
| TWO | C300, C301 | QFN | 100/10 | matrix driver | board x |
"""


class Catalog(unittest.TestCase):
    def read(self, text=PAGE):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "PARTS.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            return parts.catalog(path)

    def test_a_row_has_its_section_and_the_heading_above_its_table(self):
        self.assertEqual([(r["part"], r["section"], r["group"]) for r in self.read()], [
            ("LVC1", "Built and working", "Logic"), ("AHCT1", "Built and working", "Logic"),
            ("TWO", "Designed in, not built yet", "Designed in, not built yet")])

    def test_levels_are_numbers_and_a_dash_is_not_watched(self):
        self.assertEqual([(r["low"], r["out"]) for r in self.read()], [(None, None), (1000, 20), (100, 10)])

    def test_a_cell_with_two_numbers_names_both_listings(self):
        two = self.read()[2]
        self.assertEqual((two["lcsc"], two["codes"]), ("C300", ["C300", "C301"]))

    def test_a_level_it_cannot_read_stops_and_names_the_part(self):
        for cell in ("408k", "1000", "20 / 1000", "1000 / 1000"):
            with self.subTest(cell), self.assertRaisesRegex(ValueError, "AHCT1.*%s" % re.escape(cell)):
                self.read(PAGE.replace("1000 / 20", cell))

    def test_the_watch_list_holds_the_watched_parts_and_who_uses_them(self):
        self.assertEqual(parts.watched(self.read()), [
            dict(id="C200", name="AHCT1", codes=["C200"], group="Logic", use="buffer", out=20, low=1000),
            dict(id="C300", name="TWO", codes=["C300", "C301"], group="Designed in, not built yet",
                 use="matrix driver; board x", out=10, low=100)])


class Command(unittest.TestCase):
    def run_it(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            parts.main(list(argv))
        return out.getvalue()

    def test_watch_prints_json_and_needs_no_parts_cache(self):
        with mock.patch("pcbkit.jlc.DB", "/nowhere/jlcpcb.db"):
            printed = json.loads(self.run_it("--watch"))
        self.assertEqual(printed, parts.watched(parts.catalog()))

    def test_without_a_parts_cache_the_catalog_still_prints(self):
        with mock.patch("pcbkit.jlc.DB", "/nowhere/jlcpcb.db"):
            self.assertIn("TPS55288RPMR", self.run_it("TPS55288"))


class TheRealCatalog(unittest.TestCase):
    def setUp(self):
        with open(parts.CATALOG, encoding="utf-8") as fh:
            self.lines = fh.read().splitlines()
        self.rows = parts.catalog()

    def test_every_table_row_is_read(self):
        table = [n for n in self.lines if n.startswith("|") and not re.match(r"\| (Part \||---)", n)]
        self.assertEqual([r["part"] for r in self.rows], [n.split("|")[1].strip() for n in table])

    def test_no_part_is_listed_twice(self):
        codes = [c for r in self.rows for c in r["codes"]]
        self.assertEqual(sorted(codes), sorted(set(codes)))


if __name__ == "__main__":
    unittest.main()
