"""pcbkit release on a fixture project: which part of the version a change bumps, the KiCad copy in each release, the
version and date as text variables, and the changelog drafted from the boards.

  python3 tests/test_release.py     # re-runs itself under KiCad's Python when pcbnew is not importable

The fixture is one board drawn in pcbnew (two resistors and a capacitor, a track, a 3-D model and a library table
that reach ../../lib/), a root schematic with a sheet in a subfolder, and a pcbkit.toml that releases it without
ERC or DRC (the fixture tests the versions, not the design) and without previews or production. It is released once
as v1.0, dated 2026-11-01 as its title block is; each case changes a copy of that project and runs pcbkit release on
it.
"""
import ast
import contextlib
import datetime
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbkit import kicad, sexp, tomlw  # noqa: E402
from pcbkit.release import freeze  # noqa: E402
from pcbkit.release import versions as V  # noqa: E402

if __name__ == "__main__" and not kicad.have_pcbnew() and not os.environ.get("PCBKIT_REEXEC"):
    env = dict(os.environ, PCBKIT_REEXEC="1")
    env["PYTHONPATH"] = ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    os.execve(kicad.KICAD_PYTHON, [kicad.KICAD_PYTHON, os.path.abspath(__file__), *sys.argv[1:]], env)


def read(*path):
    with open(os.path.join(*path), encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def part(ref, value="10k", fp="R_0603", lcsc="C1", mpn="", flags=()):
    return [ref, fp, value, lcsc, mpn, list(flags)]


class CircuitChanges(unittest.TestCase):
    """What circuit_changes() says, and what the circuit fingerprint counts, on circuits written out by hand."""
    def setUp(self):
        self.old = dict(parts=[part("R1"), part("R3"), part("U2", "LDO", "SOT-23-5", "C5")],
                        nets={"VIN": [["R1", "1"], ["U2", "1"]], "X": [["R3", "1"], ["U2", "4"]],
                              "GND": [["R1", "2"], ["U2", "2"]]})

    def changed(self, parts=None, nets=None):
        return dict(parts=parts or self.old["parts"], nets=dict(self.old["nets"], **(nets or {})))

    def test_value_change(self):
        new = self.changed(parts=[part("R1"), part("R3", "4.7k"), part("U2", "LDO", "SOT-23-5", "C5")])
        self.assertEqual(V.circuit_changes(self.old, new), ["R3 value 10k -> 4.7k"])
        self.assertNotEqual(V.circuit_fingerprint(self.old), V.circuit_fingerprint(new))

    def test_fields_and_flags(self):
        new = self.changed(parts=[part("R1", lcsc="C2"), part("R3", flags=["dnp"]),
                                  part("U2", "LDO", "SOT-23-5", "C5", mpn="AP2112K")])
        self.assertEqual(V.circuit_changes(self.old, new),
                         ["R1 LCSC C1 -> C2", "R3 DNP", "U2 MPN (none) -> AP2112K"])

    def test_pin_moves_to_a_net(self):
        new = self.changed(nets={"X": [["R3", "1"], ["U2", "4"], ["U2", "5"]]})
        self.assertEqual(V.circuit_changes(self.old, new), ["net X gains U2.5"])
        new = self.changed(nets={"X": [["R3", "1"], ["U2", "5"]]})
        self.assertEqual(V.circuit_changes(self.old, new), ["net X gains U2.5 and loses U2.4"])

    def test_a_net_with_every_pin_replaced_is_said_once(self):
        new = self.changed(nets={"VIN": [["R3", "2"], ["U2", "3"]]})
        self.assertEqual(V.circuit_changes(self.old, new), ["net VIN gains R3.2, U2.3 and loses R1.1, U2.1"])

    def test_a_net_down_to_one_pin(self):
        new = self.changed(nets={"VIN": [["R1", "1"], ["U2", "1"], ["R3", "1"]], "X": [["U2", "4"]]})
        self.assertEqual(V.circuit_changes(self.old, new), ["net VIN gains R3.1", "net X loses R3.1"])
        self.assertEqual(V.circuit_changes(new, self.old), ["net VIN loses R3.1", "net X gains R3.1"])

    def test_parts_added_and_removed(self):
        new = dict(parts=self.old["parts"][1:] + [part("C9", "100n", "C_0603", "C14663")],
                   nets={"VIN": [["C9", "1"], ["U2", "1"]], "X": [["R3", "1"], ["U2", "4"]],
                         "GND": [["C9", "2"], ["U2", "2"]]})
        self.assertEqual(V.circuit_changes(self.old, new),
                         ["adds C9 (100n, C_0603, C14663)", "removes R1", "net VIN gains C9.1 and loses R1.1",
                          "net GND gains C9.2 and loses R1.2"])

    def test_a_renamed_net_is_the_same_circuit(self):
        nets = dict(self.old["nets"])
        nets["Y"] = nets.pop("X")
        new = dict(parts=self.old["parts"], nets=nets)
        self.assertEqual(V.circuit_fingerprint(self.old), V.circuit_fingerprint(new))
        self.assertEqual(V.circuit_changes(self.old, new), [])

    def test_a_net_of_one_pin_connects_nothing(self):
        new = self.changed(nets={"TP": [["U2", "5"]]})
        self.assertEqual(V.circuit_fingerprint(self.old), V.circuit_fingerprint(new))


KICAD7_PCB = """(kicad_pcb (version 20221018) (generator pcbnew)
  (net 0 "")
  (net 1 "VIN")
  (net 2 "GND")
  (footprint "demo:R_0603" (layer "F.Cu")
    (property "LCSC" "C25804")
    (attr smd)
    (fp_text reference "R1" (at 0 -1.5) (layer "F.SilkS"))
    (fp_text value "10k" (at 0 1.5) (layer "F.Fab"))
    (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu") (net 1 "VIN"))
    (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net 2 "GND"))
  )
  (footprint "demo:C_0603" locked (layer "F.Cu")
    (attr smd exclude_from_bom)
    (fp_text reference "C1" (at 0 -1.5) (layer "F.SilkS"))
    (fp_text value "100n" (at 0 1.5) (layer "F.Fab"))
    (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu") (net 1 "VIN"))
    (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu") (net 0 ""))
    (pad "" np_thru_hole circle (at 0 0) (size 1 1) (drill 1) (layers "*.Cu"))
  )
  (footprint "demo:Logo" (layer "F.Cu")
    (attr board_only)
    (fp_text reference "G1" (at 0 0) (layer "F.SilkS"))
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 2 "GND"))
  )
)
"""


class BoardFile(unittest.TestCase):
    """circuit() reads the board's S-expressions, not KiCad 10's tab-indented lines."""
    def test_a_kicad_7_board_indented_with_spaces(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "old.kicad_pcb")
            write(path, KICAD7_PCB)
            c = V.circuit(path)
        self.assertEqual(c["parts"], [part("C1", "100n", "C_0603", "", flags=["exclude_from_bom"]),
                                      part("R1", lcsc="C25804")])
        self.assertEqual(c["nets"], {"GND": [["R1", "2"]], "VIN": [["C1", "1"], ["R1", "1"]]})

    def test_the_order_of_the_footprints_in_the_file_doesnt_count(self):
        """R1 and R01 sort alike by their numbers; the circuit is the same whichever comes first in the file."""
        def board(refs):
            fps = "".join(f'  (footprint "demo:R_0603" (layer "F.Cu")\n    (property "Reference" "{r}")\n'
                          f'    (property "Value" "{v}")\n    (pad "1" smd rect (net 1 "VIN"))\n  )\n'
                          for r, v in refs)
            return '(kicad_pcb (version 20221018)\n  (net 1 "VIN")\n' + fps + ")\n"
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.kicad_pcb"), os.path.join(d, "b.kicad_pcb")
            write(a, board([("R1", "10k"), ("R01", "4.7k")]))
            write(b, board([("R01", "4.7k"), ("R1", "10k")]))
            self.assertEqual(V.circuit(a), V.circuit(b))
            self.assertEqual(V.circuit_fingerprint(V.circuit(a)), V.circuit_fingerprint(V.circuit(b)))


LABELS = """(kicad_pcb (version 20250114) (generator "pcbnew")
	(paper "A4")
	(title_block (title "demo") (rev "v1.0"))
	(gr_text "${REVISION} ${ISSUE_DATE}" (at 1 1) (layer "F.SilkS"))
	(gr_text "v${REVISION}" (at 1 2) (layer "B.SilkS"))
	(gr_text "${CURRENT_DATE}" (at 1 3) (layer "F.SilkS"))
	(gr_text "drawn ${CURRENT_DATE}" (at 1 4) (layer "Cmts.User"))
	(gr_text "DEMO v1.0 2026-10-01" (at 1 5) (layer "F.SilkS"))
	(footprint "demo:Logo" (layer "F.Cu") (at 0 0)
		(property "Reference" "G1" (at 0 0) (layer "F.SilkS") (hide yes))
		(property "Rev" "V${REVISION}" (at 0 0) (layer "F.SilkS") (hide yes))
		(fp_text user "${CURRENT_DATE}" (at 0 0) (layer "B.Cu")))
)
"""


class Labels(unittest.TestCase):
    """The version and date on the board as KiCad's text variables, ${REVISION} and ${ISSUE_DATE}: what release
    refuses, what it masks and stamps, and the date format."""
    def test_what_would_print_wrong(self):
        errors, typed = V.label_problems(LABELS, "v1.0")
        self.assertEqual(len(errors), 3, errors)
        self.assertIn("B.SilkS text 'v${REVISION}' would print vv", errors[0])
        self.assertIn("F.SilkS text '${CURRENT_DATE}' prints the day the Gerbers are made", errors[1])
        self.assertIn("B.Cu text '${CURRENT_DATE}'", errors[2])            # a footprint's text on copper too
        self.assertEqual(typed, ["'DEMO v1.0 2026-10-01'"])                # Cmts.User and hidden fields don't plot
        # a rev without a minor ("v3") is still the version typed in, as a word
        self.assertEqual(V.label_problems('(kicad_pcb (gr_text "MODULE v3  2026-09" (layer "F.SilkS")))', "v3"),
                         ([], ["'MODULE v3  2026-09'"]))

    def test_variables_are_neither_masked_nor_rewritten(self):
        board = LABELS.replace('(rev "v1.0")', '(date "2026-10-01") (rev "v1.0")')
        masked = V.mask(board)
        self.assertIn('(gr_text "${REVISION} ${ISSUE_DATE}"', masked)
        self.assertIn('(title_block (title "demo"))', masked)
        self.assertIn('(gr_text "DEMO v# #"', masked)
        n = V.neutral(board)
        self.assertIn('(title_block (title "demo") (date "2000-01-01") (rev "v0.0"))', n)
        self.assertIn('(gr_text "${REVISION} ${ISSUE_DATE}"', n)
        # a block without a date gets one, as stamping gives it, so ${ISSUE_DATE} plots the same before and after
        self.assertIn('(title_block (title "demo") (date "2000-01-01") (rev "v0.0"))', V.neutral(LABELS))
        self.assertEqual(V.mask(V.neutral(LABELS)), V.mask(LABELS))
        # as a release stamped it: the title block's date as written, ISO in a text with the label typed in
        n = V.neutral(board, "v1.1", "11.2026", "2026-11-15")
        self.assertIn('(date "11.2026") (rev "v1.1")', n)
        self.assertIn('"DEMO v1.1 2026-11-15"', n)

    def test_date_format(self):
        self.assertEqual(V.date_text(datetime.date(2026, 11, 5), "%m.%Y"), "11.2026")
        self.assertEqual(V.date_text("2026-11-05"), "2026-11-05")
        self.assertEqual(V.check_date_format("%m.%Y"), "%m.%Y")
        for bad in ("%m", '"%Y"', "%Y\\%m"):
            with self.assertRaises(SystemExit):
                V.check_date_format(bad)

    def test_drc_errors_name_their_parts(self):
        from pcbkit.release import release as R
        hole = {"severity": "error", "type": "hole_clearance",
                "items": [{"description": "PTH pad B1 [GND] of USBC1"}, {"description": "NPTH pad of USBC1"}]}
        self.assertEqual(R.drc_errors([hole, dict(hole), {"severity": "warning", "type": "silk_overlap", "items": []},
                                       {"severity": "error", "type": "clearance", "items": []}]),
                         ["1 clearance", "2 hole_clearance (USBC1)"])

    def test_pcbkit_new_gives_the_board_the_schematics_title_block(self):
        """The scaffold's board and schematic read the same title block, so its first release is v0.1, the draft's,
        and ${TITLE} on the board prints the project's title."""
        from pcbkit import new_project
        with tempfile.TemporaryDirectory() as d:
            new_project.new(os.path.join(d, "demo"), "main", title='Demo "LED"', company="ACME", git=False, bomi=False)
            board, sch = (read(d, "demo", "boards", "main", "main." + e) for e in ("kicad_pcb", "kicad_sch"))
        today = datetime.date.today().isoformat()
        self.assertEqual([V.title_field(board, k) for k in ("title", "date", "rev", "company")],
                         ['Demo "LED"', today, "0.1-draft", "ACME"])
        self.assertEqual((V.title_rev(sch), V.title_field(sch, "date")), ("0.1-draft", today))
        self.assertEqual(V.adopt(V.title_rev(board)), "0.1.0")

    def test_pcbkit_new_points_the_fallback_import_at_this_kit(self):
        """builder.py's import for an interpreter pcbkit is not linked into names the kit that wrote it, under ~ when
        that is in the home folder, and nothing else of the template is left unfilled."""
        from pcbkit import new_project
        with tempfile.TemporaryDirectory() as d:
            new_project.new(os.path.join(d, "demo"), "main", git=False, bomi=False)
            text = read(d, "demo", "scripts", "builder.py")
        compile(text, "builder.py", "exec")
        self.assertNotIn("<pcbkit-root>", text)
        self.assertNotIn("<b>", text)
        where = ast.literal_eval(re.search(r'environ\.get\("PCBKIT_ROOT", (".*")\)', text).group(1))
        self.assertEqual(os.path.realpath(os.path.expanduser(where)), str(new_project.KIT))
        home = str(Path.home().resolve())
        self.assertEqual(where.startswith("~/"), str(new_project.KIT).startswith(home + os.sep))

    def test_a_first_release_adopts_only_a_draft(self):
        self.assertTrue(all(V.names_version(r) for r in ("v1.4", "1.3.1", "2.0", "v3")))
        self.assertFalse(any(V.names_version(r) for r in ("0.1-draft", "3.0-draft", "", "rev A")))


# bomi init as far as files go, as bomi 1.1.0 does it: its datasheet rule into the .gitignore of the first git
# repository above (none when the datasheet folder is outside that tree), then .bomi/project.yaml; exits $FAKE_BOMI_EXIT
FAKE_BOMI = r'''import os, sys
from pathlib import Path
here = Path.cwd().resolve()
root = next((p for p in [here, *here.parents] if (p / ".git").exists()), here)
try:
    rel = (here / sys.argv[sys.argv.index("--datasheet-dir") + 1]).resolve().relative_to(root).as_posix()
except ValueError:
    rel = None
if rel:
    ignore = root / ".gitignore"
    if not (ignore.exists() and rel + "/*.pdf" in ignore.read_text().splitlines()):
        with open(ignore, "a") as fh:
            fh.write(rel + "/*.pdf\n" + rel + "/*.PDF\n")
(here / ".bomi").mkdir()
(here / ".bomi" / "project.yaml").write_text("name: x\n")
if os.environ.get("FAKE_BOMI_ALSO"):        # another program's edit to that file while bomi init runs
    with open(os.environ["FAKE_BOMI_ALSO"], "a") as fh:
        fh.write("dist/\n")
sys.exit(int(os.environ.get("FAKE_BOMI_EXIT", "0")))
'''


class PcbkitNewBomi(unittest.TestCase):
    """pcbkit new made inside another repository runs bomi init without touching that repository's .gitignore, and
    with --no-git leaves no repository of its own behind, whether bomi init works, fails or can't be run."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        bin_ = os.path.join(root, "bin")
        os.mkdir(bin_)
        write(os.path.join(bin_, "fake_bomi.py"), FAKE_BOMI)
        write(os.path.join(bin_, "bomi"), f'#!/bin/sh\nexec "{sys.executable}" "{bin_}/fake_bomi.py" "$@"\n')
        os.chmod(os.path.join(bin_, "bomi"), 0o755)
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER")
               for k, v in (("NAME", "test"), ("EMAIL", "test@example.invalid"))}
        env = mock.patch.dict(os.environ, dict(who, PATH=bin_ + os.pathsep + os.environ.get("PATH", "")))
        env.start()
        self.addCleanup(env.stop)
        self.outer = os.path.join(root, "outer")
        os.mkdir(self.outer)
        git(self.outer, "init", "-q")
        write(os.path.join(self.outer, ".gitignore"), "build/\n")
        self.project = os.path.join(self.outer, "demo")

    def new(self, **kw):
        from pcbkit import new_project
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            new_project.new(self.project, "main", **kw)
        return err.getvalue()

    def assert_outer_untouched(self):
        self.assertEqual(read(self.outer, ".gitignore"), "build/\n")

    def test_with_git(self):
        self.new()
        self.assert_outer_untouched()
        self.assertEqual(git(self.project, "status", "--porcelain"), "")
        self.assertEqual(read(self.project, ".gitignore").splitlines().count("docs/datasheets/*.pdf"), 1)
        self.assertIn("boards/main/.bomi/project.yaml", git(self.project, "ls-files").splitlines())

    def test_no_git_whether_bomi_init_works_or_fails(self):
        for code in ("0", "1"):
            with self.subTest(bomi_exit=code), mock.patch.dict(os.environ, {"FAKE_BOMI_EXIT": code}):
                shutil.rmtree(self.project, ignore_errors=True)
                err = self.new(git=False)
                self.assert_outer_untouched()
                self.assertFalse(os.path.exists(os.path.join(self.project, ".git")))
                self.assertEqual("bomi init failed" in err, code == "1")

    def test_no_git_when_bomi_cannot_be_run(self):
        real = subprocess.run

        def run(cmd, *a, **kw):
            if cmd[0] == "bomi":
                raise OSError("bomi could not be run")
            return real(cmd, *a, **kw)
        with mock.patch("subprocess.run", side_effect=run), self.assertRaises(OSError):
            self.new(git=False)
        self.assert_outer_untouched()
        self.assertFalse(os.path.exists(os.path.join(self.project, ".git")))

    def test_no_git_keeps_another_programs_edit_to_that_gitignore(self):
        with mock.patch.dict(os.environ, {"FAKE_BOMI_ALSO": os.path.join(self.outer, ".gitignore")}):
            self.new(git=False)
        self.assertEqual(read(self.outer, ".gitignore"), "build/\ndist/\n")

    def test_no_git_in_a_repository_without_a_gitignore(self):
        os.remove(os.path.join(self.outer, ".gitignore"))
        self.new(git=False)
        self.assertFalse(os.path.exists(os.path.join(self.outer, ".gitignore")))
        self.assertTrue(os.path.exists(os.path.join(self.project, "boards", "main", ".bomi", "project.yaml")))


class Stamp(unittest.TestCase):
    """stamp() on a board and its sheets: the title blocks, the sheets that have one of their own, nothing else."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.join(tmp.name, "boards", "demo")
        os.makedirs(self.dir)
        os.makedirs(os.path.join(tmp.name, "boards", "shared"))
        self.pcb = os.path.join(self.dir, "demo.kicad_pcb")
        write(self.pcb, LABELS.replace('(title "demo")', '(title "Demo \\"board\\"") (company "ACME")')
              .replace('(gr_text "v${REVISION}" (at 1 2) (layer "B.SilkS"))\n', ""))
        block = '\t(title_block\n\t\t(title "Power")\n\t\t(date "2026-10-01")\n\t\t(rev "v1.0")\n\t)\n'
        write(os.path.join(self.dir, "demo.kicad_sch"), schematic(uid(1), [(uid(11), "power.kicad_sch", "2"),
                                                                         (uid(12), "io.kicad_sch", "3"),
                                                                         (uid(13), "../shared/x.kicad_sch", "4")]))
        write(os.path.join(self.dir, "power.kicad_sch"),
              schematic(uid(2), at=f"/{uid(1)}/{uid(11)}").replace('\t(paper "A4")\n', '\t(paper "A4")\n' + block))
        write(os.path.join(self.dir, "io.kicad_sch"), schematic(uid(3), at=f"/{uid(1)}/{uid(12)}"))
        self.shared = os.path.join(tmp.name, "boards", "shared", "x.kicad_sch")
        write(self.shared, schematic(uid(4), at=f"/{uid(1)}/{uid(13)}").replace('\t(paper "A4")\n',
                                                                                '\t(paper "A4")\n' + block))

    def test_the_title_blocks_and_nothing_else(self):
        before = {f: read(self.dir, f) for f in os.listdir(self.dir)}
        shared = read(self.shared)
        self.assertEqual(sorted(os.path.basename(f) for f in V.stamp(self.pcb, "v1.0", "v1.1", "11.2026",
                                                                     "2026-11-15", dry=True)),
                         ["demo.kicad_pcb", "demo.kicad_sch", "power.kicad_sch"])
        self.assertEqual({f: read(self.dir, f) for f in os.listdir(self.dir)}, before)      # dry: nothing written
        V.stamp(self.pcb, "v1.0", "v1.1", "11.2026", "2026-11-15")
        pcb = read(self.pcb)
        self.assertIn('(title_block (title "Demo \\"board\\"") (date "11.2026") (company "ACME") (rev "v1.1"))', pcb)
        self.assertIn('(gr_text "${REVISION} ${ISSUE_DATE}"', pcb)          # KiCad fills it when it plots
        self.assertIn('(gr_text "DEMO v1.1 2026-11-15"', pcb)               # typed in: label and ISO date
        # the root schematic had no title block: it gets the board's title and company with the version
        root = read(self.dir, "demo.kicad_sch")
        self.assertIn('(title_block\n\t\t(title "Demo \\"board\\"")\n\t\t(date "11.2026")\n\t\t(rev "v1.1")\n'
                      '\t\t(company "ACME")\n\t)', root)
        self.assertEqual(V.title_field(root, "title"), 'Demo "board"')
        # a sheet with a title block of its own keeps its title and gets the version; one without stays without;
        # a shared sheet from outside the folder is left alone
        power = read(self.dir, "power.kicad_sch")
        self.assertIn('(title "Power")\n\t\t(date "11.2026")\n\t\t(rev "v1.1")', power)
        self.assertEqual(read(self.dir, "io.kicad_sch"), before["io.kicad_sch"])
        self.assertEqual(read(self.shared), shared)
        self.assertEqual(V.mask(power), V.mask(before["power.kicad_sch"]))
        # stamped again with the same version and date, nothing changes
        self.assertEqual(V.stamp(self.pcb, "v1.1", "v1.1", "11.2026", "2026-11-15"), [])

    def test_previews_are_of_every_sheet_shown(self):
        """The previews' source lists the sheets beside the board as before, then the other sheets under the root
        (a shared one here), so a stamp or edit there makes the previews stale."""
        src = V.preview_source(self.pcb)
        names = [line.split("  ", 1)[1] for line in src.splitlines()]
        self.assertEqual(names, ["demo.kicad_pcb", "demo.kicad_sch", "io.kicad_sch", "power.kicad_sch",
                                 os.path.join("..", "shared", "x.kicad_sch")])
        write(self.shared, read(self.shared).replace('(rev "v1.0")', '(rev "v1.1")'))
        self.assertNotEqual(V.preview_source(self.pcb), src)

    def test_a_sheet_linked_from_outside_is_not_stamped(self):
        """A sheet in the board's folder that is a link to a shared one is the shared one: left alone."""
        os.symlink(self.shared, os.path.join(self.dir, "link.kicad_sch"))
        root = os.path.join(self.dir, "demo.kicad_sch")
        write(root, schematic(uid(1), [(uid(11), "power.kicad_sch", "2"), (uid(14), "link.kicad_sch", "3")]))
        shared = read(self.shared)
        self.assertEqual([os.path.basename(f) for f in V.sheets_to_stamp(self.pcb)], ["power.kicad_sch"])
        V.stamp(self.pcb, "v1.0", "v1.1", "2026-11-15")
        self.assertEqual(read(self.shared), shared)

    def test_a_sheet_open_in_a_subfolder_is_a_lock(self):
        sub = os.path.join(self.dir, "sheets")
        os.makedirs(sub)
        write(os.path.join(sub, "~power.kicad_sch.lck"), "{}\n")
        self.assertEqual(V.locked(self.pcb), [])
        self.assertEqual([os.path.basename(f) for f in V.locked(self.pcb, [os.path.join(sub, "power.kicad_sch")])],
                         ["~power.kicad_sch.lck"])

    def test_a_board_already_released_takes_no_title(self):
        """Restamping a released board gives its files the release's stamps, not the other's title and company,
        which would change its source fingerprint."""
        V.stamp(self.pcb, "v1.0", "v1.0", "2026-10-01", fill=False)
        root = read(self.dir, "demo.kicad_sch")
        self.assertEqual([V.title_field(root, k) for k in ("title", "date", "rev", "company")],
                         ["", "2026-10-01", "v1.0", ""])


LAYOUT_A = """(kicad_pcb (version 20250114)
	(gr_rect (start 0 0) (end 30 20) (layer "Edge.Cuts") (uuid "a"))
	(gr_text "DEMO v1.0" (at 5 5) (layer "F.SilkS"))
	(footprint "demo:R_0603" (layer "F.Cu") (at 8 10) (property "Reference" "R1" (at 0 0) (layer "F.SilkS")))
	(footprint "demo:R_0603" (layer "F.Cu") (at 16 10 90) (property "Reference" "R2" (at 0 0 90) (layer "F.SilkS")))
	(footprint "demo:J" (layer "F.Cu") (at 24 10) (property "Reference" "J1" (at 0 0) (layer "F.SilkS")))
	(footprint "demo:Logo" (layer "F.Cu") (at 2 2) (attr board_only)
		(property "Reference" "G1" (at 0 0) (layer "F.SilkS")))
	(segment (start 8.8 10) (end 15.2 10) (width 0.25) (layer "F.Cu") (net "OUT") (uuid "s1"))
	(via (at 12 12) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND") (uuid "v1"))
	(zone (net "GND") (layers "F.Cu" "B.Cu") (uuid "z1"))
)
"""


class Layout(unittest.TestCase):
    """layout_changes() and the changelog's grouping, on boards written out by hand."""
    def test_what_moved(self):
        new = (LAYOUT_A.replace("(at 8 10)", "(at 9 10)").replace("(at 16 10 90)", "(at 16 10 180)")
               .replace('"R2" (at 0 0 90)', '"R2" (at 0 0 180)')                    # KiCad turns its texts too
               .replace('"demo:J" (layer "F.Cu")', '"demo:J" (layer "B.Cu")')
               .replace('(end 30 20)', '(end 32 20)').replace('"DEMO v1.0"', '"DEMO v1.1"')
               .replace("\t(zone", '\t(via (at 14 12) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))\n'
                                   '\t(zone (net "VIN") (layers "In1.Cu"))\n\t(zone'))
        logo = '\t(footprint "demo:Logo"'
        new = new.replace(logo, logo + ' (layer "F.Cu") (at 3 3) (attr board_only) (property "Reference" "G2" (at 0 0) '
                                       '(layer "F.SilkS")))\n' + logo)
        self.assertEqual(V.layout_changes(V.layout(None, LAYOUT_A), V.layout(None, new)),
                         ["moves 1 part: R1", "turns R2 90 -> 180", "puts J1 on the back", "adds the board-only G2",
                          "vias 1 -> 2", "adds a zone: VIN on In1.Cu", "the outline (Edge.Cuts) changed"])
        # a version typed into the silkscreen is no change; a track moved the same length is one
        moved = LAYOUT_A.replace("(start 8.8 10) (end 15.2 10)", "(start 8.8 10.1) (end 15.2 10.1)")
        self.assertEqual(V.layout_changes(V.layout(None, LAYOUT_A), V.layout(None, moved)),
                         ["tracks or vias moved or resized (as many, as long)"])
        self.assertEqual(V.layout_changes(V.layout(None, LAYOUT_A), V.layout(None, LAYOUT_A.replace("v1.0", "v2.3"))),
                         [])

    def test_zones_and_silkscreen_as_drawn(self):
        """A zone's outline or settings, and a text's place, side or font, are layout too; a second copy of a text
        is one more; a zone refilled (its fill flag, its filled polygons) is not a change."""
        zone = '(zone (net "GND") (layers "F.Cu" "B.Cu") (uuid "z1"))'
        a = LAYOUT_A.replace(zone, '(zone (net "GND") (layers "F.Cu" "B.Cu") (uuid "z1") (fill (thermal_gap 0.5))'
                                   ' (polygon (pts (xy 0 0) (xy 5 0) (xy 5 5))))')
        logos = '\t(gr_text "LOGO" (at 1 1) (layer "B.SilkS"))\n\t(gr_text "LOGO" (at 1 9) (layer "B.SilkS"))\n'
        changed = (a.replace("(xy 5 5)", "(xy 6 6)").replace('"DEMO v1.0" (at 5 5)', '"DEMO v1.0" (at 6 5)')
                   .replace("\t(segment", logos + "\t(segment"))
        self.assertEqual(V.layout_changes(V.layout(None, a), V.layout(None, changed)),
                         ["changes a zone: GND on F.Cu, B.Cu (its outline or settings)", "silkscreen adds 'LOGO' (x2)",
                          "silkscreen moves or restyles 'DEMO v#'"])
        refilled = a.replace("(fill (thermal_gap 0.5))", '(fill yes (thermal_gap 0.5)) (filled_polygon (layer "F.Cu")'
                                                         ' (pts (xy 0 0) (xy 4 0) (xy 4 4)))')
        self.assertEqual(V.layout_changes(V.layout(None, a), V.layout(None, refilled)), [])
        one = changed.replace('\t(gr_text "LOGO" (at 1 9) (layer "B.SilkS"))\n', "")
        self.assertEqual(V.layout_changes(V.layout(None, changed), V.layout(None, one)), ["silkscreen removes 'LOGO'"])

    def test_net_codes_renumbered_are_no_change(self):
        """KiCad 6 to 9 number nets anew when one is added: the tracks, vias and zones are compared by net name."""
        old = ('(kicad_pcb (version 20221018)\n  (net 0 "")\n  (net 1 "GND")\n  (net 2 "VIN")\n'
               '  (segment (start 0 0) (end 5 0) (width 0.25) (layer "F.Cu") (net 2) (tstamp "s1"))\n'
               '  (via (at 5 0) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1) (tstamp "v1"))\n'
               '  (zone (net 1) (net_name "GND") (layer "B.Cu") (tstamp "z1") (polygon (pts (xy 0 0) (xy 9 9))))\n)\n')
        new = (old.replace('(net 1 "GND")\n  (net 2 "VIN")', '(net 1 "VIN")\n  (net 2 "GND")\n  (net 3 "OUT")')
               .replace("(net 2) (tstamp", "(net @) (tstamp").replace("(net 1) (tstamp", "(net 2) (tstamp")
               .replace("(net @)", "(net 1)").replace('(net 1) (net_name "GND")', '(net 2) (net_name "GND")'))
        self.assertEqual(V.layout_changes(V.layout(None, old), V.layout(None, new)), [])
        moved = new.replace("(start 0 0) (end 5 0)", "(start 0 1) (end 5 1)")
        self.assertEqual(V.layout_changes(V.layout(None, old), V.layout(None, moved)),
                         ["tracks or vias moved or resized (as many, as long)"])
        # the same board as KiCad 10 writes it: no net table, (net "name"), uuids
        k10 = ('(kicad_pcb (version 20250114)\n'
               '  (segment (start 0 0) (end 5 0) (width 0.25) (layer "F.Cu") (net "VIN") (uuid "s1"))\n'
               '  (via (at 5 0) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND") (uuid "v1"))\n'
               '  (zone (net "GND") (layer "B.Cu") (uuid "z1") (polygon (pts (xy 0 0) (xy 9 9))))\n)\n')
        self.assertEqual(V.layout(None, old)["copper"], V.layout(None, k10)["copper"])
        self.assertEqual(V.layout_changes(V.layout(None, old), V.layout(None, k10)), [])

    def test_footprint_texts_and_the_title_printed(self):
        """A reference moved on its part, not with it, is silkscreen too (a hidden field isn't); a title block's
        title is layout only where a board text prints it."""
        a = LAYOUT_A.replace('(property "Reference" "R2" (at 0 0 90) (layer "F.SilkS"))',
                             '(property "Reference" "R2" (at 0 0 90) (layer "F.SilkS"))'
                             ' (property "Value" "10k" (at 0 1) (layer "F.Fab"))'
                             ' (property "LCSC" "C25804" (at 0 2) (layer "F.SilkS") (hide yes))')
        b = (a.replace('"Reference" "R1" (at 0 0)', '"Reference" "R1" (at 0 -1.2)')
             .replace('"Value" "10k" (at 0 1)', '"Value" "10k" (at 0 3)')
             .replace('"C25804" (at 0 2)', '"C25804" (at 0 5)'))
        self.assertEqual(V.layout_changes(V.layout(None, a), V.layout(None, b)),
                         ["moves or restyles the silkscreen texts of 1 part: R1"])
        titled = a.replace("(version 20250114)", '(version 20250114)\n\t(title_block (title "demo") (rev "v1.0"))')
        retitled = titled.replace('(title "demo")', '(title "Demo board")')
        self.assertEqual(V.layout_changes(V.layout(None, titled), V.layout(None, retitled)), [])
        printed = titled.replace('"DEMO v1.0"', '"${TITLE} v1.0"')
        self.assertEqual(V.layout_changes(V.layout(None, printed),
                                          V.layout(None, printed.replace('(title "demo")', '(title "Demo board")'))),
                         ["silkscreen prints another title (${TITLE}): 'demo' -> 'Demo board'"])

    def test_pads_holes_and_quoted_net_names(self):
        """A part's pads and holes as it has them, its nets aside, and turned with it; a zone's net quoted as a
        number is a name; a date in a text without a version is the text's own."""
        pads = ('(pad "1" smd rect (at -0.8 0 90) (size 0.8 0.9) (layers "F.Cu") (net "VIN"))'
                ' (pad "" np_thru_hole circle (at 0 0 90) (size 1 1) (drill 1) (layers "*.Cu"))')
        a = LAYOUT_A.replace('"R2" (at 0 0 90) (layer "F.SilkS"))', '"R2" (at 0 0 90) (layer "F.SilkS")) ' + pads)
        a = a.replace('(zone (net "GND")', '(zone (net "5")').replace('"DEMO v1.0"', '"CALIBRATED 2026-11-01"')
        b = (a.replace("(size 0.8 0.9)", "(size 0.9 0.9)").replace("(drill 1)", "(drill 1.1)")
             .replace('(net "VIN"))', '(net "OUT"))').replace('(zone (net "5")', '(zone (net "6")')
             .replace("2026-11-01", "2026-11-02"))
        self.assertEqual(V.layout_changes(V.layout(None, a), V.layout(None, b)),
                         ["removes a zone: 5 on F.Cu, B.Cu", "adds a zone: 6 on F.Cu, B.Cu",
                          "silkscreen adds 'CALIBRATED 2026-11-02'", "silkscreen removes 'CALIBRATED 2026-11-01'",
                          "changes the pads or holes of 1 part: R2"])
        turned = (a.replace("(at 16 10 90)", "(at 16 10 180)").replace("(at 0 0 90)", "(at 0 0 180)")
                  .replace("(at -0.8 0 90)", "(at -0.8 0 180)"))
        self.assertEqual(V.layout_changes(V.layout(None, a), V.layout(None, turned)), ["turns R2 90 -> 180"])

    def test_a_tracks_arc_has_its_length(self):
        arc = LAYOUT_A.replace("\t(via", '\t(arc (start 0 0) (mid 1 1) (end 2 0) (width 0.2) (layer "F.Cu"))\n\t(via')
        self.assertAlmostEqual(V.layout(None, arc)["length"], round(6.4 + math.pi, 1))

    def test_the_changelog_groups_parts_that_changed_alike(self):
        from pcbkit.release import changelog
        self.assertEqual(changelog.grouped(["R4 value 10 -> 20", "R4 LCSC C1 -> C2", "R5 value 10 -> 20",
                                            "R5 LCSC C1 -> C2", "R6 value 10 -> 20", "adds C6 (100n, C_0402, C1525)",
                                            "adds C7 (100n, C_0402, C1525)", "adds C8 (1u, C_0402, C52923)",
                                            "R7 DNP", "removes R10", "removes R9", "net 5V gains C6.1"]),
                         ["R4, R5 value 10 -> 20, LCSC C1 -> C2", "R6 value 10 -> 20",
                          "adds C6, C7 (100n, C_0402, C1525)", "adds C8 (1u, C_0402, C52923)", "R7 DNP",
                          "removes R9, R10", "net 5V gains C6.1"])


def region(*xy, d02=1):
    """A Gerber with one region (a zone fill) through these points, its first d02 of them moves (D02)."""
    pts = [f"X{x}Y{y}D0{2 if i < d02 else 1}*" for i, (x, y) in enumerate(xy)]
    return ["%FSLAX46Y46*%", "%MOMM*%", "G36*"] + pts + ["G37*", "M02*"]


class ZoneFills(unittest.TestCase):
    """gerber_gap: how far a refilled zone's outline lies from the release's, bounded over every point of it."""
    def test_a_dropped_vertex_on_a_straight_edge(self):
        a = region((0, 0), (10000, 1), (20000, 0), (20000, 20000), (0, 0))
        b = region((0, 0), (20000, 0), (20000, 20000), (0, 0))
        self.assertAlmostEqual(V.gerber_gap(a, b), 0.000001)

    def test_an_edge_moved_by_more_than_the_tolerance_between_sampled_points(self):
        """Every vertex and every point 5 um apart along both outlines is within 5 um of the other; the outlines
        themselves are 5.4 um apart in places, so this is a change."""
        a = region((0, 0), (16590, 1990), (16927, 2386), (17848, -1386), (20000, 0), (20000, 20000), (0, 0))
        b = region((0, 0), (17167, -4498), (20000, 0), (20000, 20000), (0, 0))
        self.assertIsNone(V.gerber_gap(a, b))
        self.assertIsNone(V.gerber_gap(b, a))

    def test_outlines_far_apart_are_rejected_at_their_first_point(self):
        """Two long outlines 1 mm apart: no distance matrix of one against the other is made first."""
        a = [(i * 1000, 0) for i in range(3000)]
        b = [(i * 1000, 1000000) for i in range(3000)]
        calls = [0]
        real = V._seg_distance

        def counted(*args):
            calls[0] += 1
            return real(*args)
        with mock.patch.object(V, "_seg_distance", counted):
            self.assertIsNone(V._polyline_gap(a, b, 5000))
        self.assertLessEqual(calls[0], len(b))

    def test_a_long_edge_just_inside_the_tolerance(self):
        a = region((0, 0), (1000000, 4900), (2000000, 0), (2000000, 20000), (0, 0))
        b = region((0, 0), (2000000, 0), (2000000, 20000), (0, 0))
        self.assertAlmostEqual(V.gerber_gap(a, b), 0.0049)


class Rewrite(unittest.TestCase):
    """Paths relative to the project, as the copy in releases/<board>/v<label>/kicad/ must write them."""
    def test_a_variable_in_the_middle_of_a_model_path(self):
        """unresolved() expands every variable, as KiCad does: an existing model isn't listed as missing."""
        with tempfile.TemporaryDirectory() as k:
            os.makedirs(os.path.join(k, "models"))
            write(os.path.join(k, "models", "r.step"), "")
            write(os.path.join(k, "demo.kicad_pcb"), '(kicad_pcb (footprint "x" (model "${KIPRJMOD}/models/'
                                                     '${PCBKIT_TEST_MODEL}.step")) (footprint "y" (model '
                                                     '"${KIPRJMOD}/${PCBKIT_TEST_UNSET}/c.step")))\n')
            with mock.patch.dict(os.environ, {"PCBKIT_TEST_MODEL": "r"}):
                os.environ.pop("PCBKIT_TEST_UNSET", None)
                for d in (k, os.path.relpath(k)):         # the copy's folder given as an absolute or relative path
                    self.assertEqual(freeze.unresolved(d), [("demo.kicad_pcb",
                                                             "${KIPRJMOD}/${PCBKIT_TEST_UNSET}/c.step",
                                                             "${PCBKIT_TEST_UNSET} is not set here")])

    def test_paths_reach_the_same_files(self):
        src, dst = "/p/boards/demo", "/p/releases/demo/v1.0/kicad"
        text = ('(uri "${KIPRJMOD}/../../lib/demo.pretty")\n(model "${KIPRJMOD}/../../lib/3d/r.step")\n'
                '(model "models/c.step")\n(model "${KICAD10_3DMODEL_DIR}/R.3dshapes/R.step")\n(model "/abs/x.step")')
        self.assertEqual(freeze._rewrite(text, src, dst, True),
                         '(uri "${KIPRJMOD}/../../../../lib/demo.pretty")\n'
                         '(model "${KIPRJMOD}/../../../../lib/3d/r.step")\n'
                         '(model "${KIPRJMOD}/../../../../boards/demo/models/c.step")\n'
                         '(model "${KICAD10_3DMODEL_DIR}/R.3dshapes/R.step")\n(model "/abs/x.step")')
        # a folder name with a quote in it is escaped, and an escaped one read as one string
        src_q = '/p/boards/de"mo'
        out = freeze._rewrite('(model "models/c.step")\n(model "${KIPRJMOD}/sub\\"dir/m.step")', src_q, dst, True)
        self.assertEqual(out, '(model "${KIPRJMOD}/../../../../boards/de\\"mo/models/c.step")\n'
                              '(model "${KIPRJMOD}/../../../../boards/de\\"mo/sub\\"dir/m.step")')
        self.assertEqual(sexp.parse("(x " + out + ")")[1][1], '${KIPRJMOD}/../../../../boards/de"mo/models/c.step')
        # only a board's 3-D models take a bare relative path as the project's
        self.assertIn('(model "models/c.step")', freeze._rewrite(text, src, dst, False))


def schematic(uuid, sheets=(), at=None):
    """A schematic with a sheet symbol per (sheet uuid, Sheetfile, page); at is its own sheet path (the sheet
    symbols' uuids from the root's down), None for the root."""
    out = (f'(kicad_sch (version 20250114) (generator "eeschema") (generator_version "10.0")\n\t(uuid "{uuid}")\n'
           '\t(paper "A4")\n\t(lib_symbols)\n')
    for i, (sid, name, page) in enumerate(sheets):
        out += (f'\t(sheet (at {20 + 50 * i} 50) (size 40 20) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)\n'
                f'\t\t(stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0)) (uuid "{sid}")\n'
                f'\t\t(property "Sheetname" "S{page}" (at 50 49 0) (effects (font (size 1.27 1.27)) (justify left bottom)))\n'
                f'\t\t(property "Sheetfile" "{name}" (at 50 71 0) (effects (font (size 1.27 1.27)) (justify left top)))\n'
                f'\t\t(instances (project "demo" (path "{at or "/" + uuid}" (page "{page}")))))\n')
    if at is None:
        out += '\t(sheet_instances (path "/" (page "1")))\n'
    return out + "\t(embedded_fonts no)\n)\n"


def uid(n):
    return f"5ee7c0de-0000-4000-8000-{n:012d}"


class Sheets(unittest.TestCase):
    """Every sheet the copy shows is in the copy, and its schematic reads nothing from the working project."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.board = os.path.join(self.tmp.name, "p", "boards", "demo")
        os.makedirs(os.path.join(self.board, "sheets"))
        os.makedirs(os.path.join(self.tmp.name, "p", "boards", "shared"))
        write(os.path.join(self.board, "demo.kicad_pro"), "{}\n")
        root = [(uid(11), "sheets/power.kicad_sch", "2"),                       # relative, in the folder
                (uid(12), os.path.join(self.board, "sheets", "abs.kicad_sch"), "3"),   # absolute, in the folder
                (uid(13), "../shared/io.kicad_sch", "4"),                        # outside it, with a sheet of its own
                (uid(15), "${KIPRJMOD}/sheets/kp.kicad_sch", "6")]               # through ${KIPRJMOD}
        write(os.path.join(self.board, "demo.kicad_sch"), schematic(uid(1), root))
        write(os.path.join(self.board, "sheets", "power.kicad_sch"), schematic(uid(2), at=f"/{uid(1)}/{uid(11)}"))
        write(os.path.join(self.board, "sheets", "abs.kicad_sch"), schematic(uid(3), at=f"/{uid(1)}/{uid(12)}"))
        write(os.path.join(self.board, "sheets", "kp.kicad_sch"), schematic(uid(7), at=f"/{uid(1)}/{uid(15)}"))
        write(os.path.join(self.tmp.name, "p", "boards", "shared", "io.kicad_sch"),
              schematic(uid(4), [(uid(14), "leaf.kicad_sch", "5")], at=f"/{uid(1)}/{uid(13)}"))
        write(os.path.join(self.tmp.name, "p", "boards", "shared", "leaf.kicad_sch"),
              schematic(uid(5), at=f"/{uid(1)}/{uid(13)}/{uid(14)}"))

    def test_the_copy_holds_every_sheet(self):
        k = os.path.join(self.tmp.name, "kicad")
        written, lost = freeze.freeze(os.path.join(self.board, "demo.kicad_pcb"), k)
        self.assertEqual(sorted(written), ["demo.kicad_pro", "demo.kicad_sch", "outside/io.kicad_sch",
                                           "outside/leaf.kicad_sch", "sheets/abs.kicad_sch", "sheets/kp.kicad_sch",
                                           "sheets/power.kicad_sch"])
        self.assertEqual(lost, [])
        root = read(k, "demo.kicad_sch")
        for name in ('"sheets/power.kicad_sch"', '"sheets/abs.kicad_sch"', '"outside/io.kicad_sch"',
                     '"sheets/kp.kicad_sch"'):
            self.assertIn(f'(property "Sheetfile" {name}', root)
        self.assertNotIn("KIPRJMOD", root)
        self.assertIn('(property "Sheetfile" "leaf.kicad_sch"', read(k, "outside", "io.kicad_sch"))
        # with the working project gone, kicad-cli still draws all six sheets from the copy
        os.rename(os.path.join(self.tmp.name, "p"), os.path.join(self.tmp.name, "gone"))
        pdf = os.path.join(self.tmp.name, "copy.pdf")
        r = subprocess.run([kicad.KICAD_CLI, "sch", "export", "pdf", "-o", pdf, os.path.join(k, "demo.kicad_sch")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(pdf, "rb") as fh:
            self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", fh.read())), 6)

    def test_outside_names_the_project_has_are_skipped(self):
        """The board folder's own outside/io*.kicad_sch, unreferenced, aren't overwritten in the copy's names."""
        os.makedirs(os.path.join(self.board, "outside"))
        for n in ("io", "io-1", "io-2", "io-3", "io-4"):
            write(os.path.join(self.board, "outside", n + ".kicad_sch"), schematic(uid(9), at="/"))
        k = os.path.join(self.tmp.name, "kicad")
        written, lost = freeze.freeze(os.path.join(self.board, "demo.kicad_pcb"), k)
        self.assertIn("outside/io-5.kicad_sch", written)
        self.assertIn('(property "Sheetfile" "outside/io-5.kicad_sch"', read(k, "demo.kicad_sch"))
        self.assertEqual(lost, [])

    def test_a_sheet_with_a_quote_in_its_name(self):
        shared = os.path.join(self.tmp.name, "p", "boards", "shared")
        write(os.path.join(shared, 'q"t.kicad_sch'), schematic(uid(8), at="/"))
        root = read(self.board, "demo.kicad_sch").replace('"../shared/io.kicad_sch"', '"../shared/q\\"t.kicad_sch"')
        write(os.path.join(self.board, "demo.kicad_sch"), root)
        k = os.path.join(self.tmp.name, "kicad")
        written, lost = freeze.freeze(os.path.join(self.board, "demo.kicad_pcb"), k)
        self.assertIn('outside/q"t.kicad_sch', written)
        self.assertIn('(property "Sheetfile" "outside/q\\"t.kicad_sch"', read(k, "demo.kicad_sch"))
        self.assertEqual(lost, [])
        pdf = os.path.join(self.tmp.name, "q.pdf")
        r = subprocess.run([kicad.KICAD_CLI, "sch", "export", "pdf", "-o", pdf, os.path.join(k, "demo.kicad_sch")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(pdf, "rb") as fh:
            self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", fh.read())), 5)    # q"t has no leaf sheet

    def test_a_variable_in_the_middle_of_a_sheet_path(self):
        """KiCad expands ${VAR} anywhere in a Sheetfile; the copy names the copied sheet and needs no variable."""
        root = read(self.board, "demo.kicad_sch").replace('"${KIPRJMOD}/sheets/kp.kicad_sch"',
                                                          '"${KIPRJMOD}/sheets/${PCBKIT_TEST_SHEET}.kicad_sch"')
        write(os.path.join(self.board, "demo.kicad_sch"), root)
        k = os.path.join(self.tmp.name, "kicad")
        with mock.patch.dict(os.environ, {"PCBKIT_TEST_SHEET": "kp"}):
            written, lost = freeze.freeze(os.path.join(self.board, "demo.kicad_pcb"), k)
        self.assertIn("sheets/kp.kicad_sch", written)
        self.assertEqual(lost, [])
        self.assertIn('(property "Sheetfile" "sheets/kp.kicad_sch"', read(k, "demo.kicad_sch"))
        self.assertNotIn("PCBKIT_TEST_SHEET", read(k, "demo.kicad_sch"))
        # without the variable, and with the working project gone, the copy still draws all six sheets
        os.rename(os.path.join(self.tmp.name, "p"), os.path.join(self.tmp.name, "gone"))
        pdf = os.path.join(self.tmp.name, "v.pdf")
        r = subprocess.run([kicad.KICAD_CLI, "sch", "export", "pdf", "-o", pdf, os.path.join(k, "demo.kicad_sch")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(pdf, "rb") as fh:
            self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", fh.read())), 6)

    def test_the_project_files_paths_are_json(self):
        """The .kicad_pro is JSON: a path written as caf\\u00e9 is café, and comes back out as a string JSON reads."""
        doc = 'docs/café "draft".pdf'
        write(os.path.join(self.board, "demo.kicad_pro"),
              json.dumps({"text_variables": {"DOC": "${KIPRJMOD}/" + doc}}, indent=2) + "\n")   # \\u00e9, \\"
        k = os.path.join(self.tmp.name, "kicad")
        freeze.freeze(os.path.join(self.board, "demo.kicad_pcb"), k)
        with open(os.path.join(k, "demo.kicad_pro"), encoding="utf-8") as fh:
            got = json.load(fh)["text_variables"]["DOC"]
        self.assertEqual(got, "${KIPRJMOD}/" + os.path.relpath(os.path.join(self.board, doc), k).replace(os.sep, "/"))

    def test_a_missing_sheet_is_reported(self):
        os.remove(os.path.join(self.board, "sheets", "power.kicad_sch"))
        written, lost = freeze.freeze(os.path.join(self.board, "demo.kicad_pcb"), os.path.join(self.tmp.name, "k"))
        self.assertNotIn("sheets/power.kicad_sch", written)
        self.assertEqual(lost, [("demo.kicad_sch", "sheets/power.kicad_sch", "sheet file not found")])

    def test_the_parent_sheets_folder_comes_first(self):
        """As in KiCad: a nested sheet's file is looked for beside the sheet that names it, then in the project's."""
        write(os.path.join(self.board, "leaf.kicad_sch"), schematic(uid(6), at="/"))    # the project folder's, unused
        _, names, _ = freeze.sheets(os.path.join(self.board, "demo.kicad_sch"))
        self.assertEqual(names[os.path.join("outside", "io.kicad_sch")],
                         {"leaf.kicad_sch": os.path.join("outside", "leaf.kicad_sch")})


SCH_ROOT = """(kicad_sch (version 20250114) (generator "eeschema") (generator_version "10.0")
\t(uuid "1d2b7c0e-0000-4000-8000-000000000001")
\t(paper "A4")
\t(title_block (title "demo") (date "2026-11-01") (rev "v1.0"))
\t(lib_symbols)
\t(text "the demo board" (exclude_from_sim no) (at 20 20 0) (effects (font (size 1.27 1.27)) (justify left))
\t\t(uuid "1d2b7c0e-0000-4000-8000-000000000002"))
\t(sheet (at 50 50) (size 40 20) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)
\t\t(stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0)) (uuid "1d2b7c0e-0000-4000-8000-000000000003")
\t\t(property "Sheetname" "Power" (at 50 49 0) (effects (font (size 1.27 1.27)) (justify left bottom)))
\t\t(property "Sheetfile" "sheets/power.kicad_sch" (at 50 71 0) (effects (font (size 1.27 1.27)) (justify left top)))
\t\t(instances (project "demo" (path "/1d2b7c0e-0000-4000-8000-000000000001" (page "2")))))
\t(sheet_instances (path "/" (page "1")))
\t(embedded_fonts no)
)
"""
SCH_POWER = """(kicad_sch (version 20250114) (generator "eeschema") (generator_version "10.0")
\t(uuid "1d2b7c0e-0000-4000-8000-000000000004")
\t(paper "A4")
\t(lib_symbols)
\t(text "the power sheet" (exclude_from_sim no) (at 20 20 0) (effects (font (size 1.27 1.27)) (justify left))
\t\t(uuid "1d2b7c0e-0000-4000-8000-000000000005"))
\t(embedded_fonts no)
)
"""
MODEL = "${KIPRJMOD}/../../lib/3dmodels/r0603.step"
MISSING = "${KIPRJMOD}/models/missing.step"


def draw_board(path):
    """Two resistors and a capacitor between VIN, OUT and GND, a track from R1 to R2, inside a 30 x 20 mm outline."""
    import pcbnew
    mm = pcbnew.FromMM
    b = pcbnew.BOARD()
    tb = b.GetTitleBlock()
    tb.SetTitle("demo")
    tb.SetRevision("v1.0")
    tb.SetDate("2026-11-01")
    b.SetTitleBlock(tb)
    nets = {}
    for n in ("VIN", "OUT", "GND"):
        nets[n] = pcbnew.NETINFO_ITEM(b, n)
        b.Add(nets[n])
    for x0, y0, x1, y1 in ((0, 0, 30, 0), (30, 0, 30, 20), (30, 20, 0, 20), (0, 20, 0, 0)):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pcbnew.VECTOR2I(mm(x0), mm(y0)))
        s.SetEnd(pcbnew.VECTOR2I(mm(x1), mm(y1)))
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetWidth(mm(0.1))
        b.Add(s)
    for ref, value, name, lcsc, x, pins, model in (("R1", "10k", "R_0603", "C25804", 8, ("VIN", "OUT"), MODEL),
                                                   ("R2", "10k", "R_0603", "C25804", 16, ("OUT", "GND"), MODEL),
                                                   ("C1", "100n", "C_0603", "C14663", 24, ("VIN", "GND"), MISSING)):
        fp = pcbnew.FOOTPRINT(b)
        fp.SetFPID(pcbnew.LIB_ID("demo", name))
        fp.SetReference(ref)
        fp.SetValue(value)
        fp.SetField("LCSC", lcsc)
        next(f for f in fp.GetFields() if f.GetName() == "LCSC").SetVisible(False)    # as a library part has it
        fp.SetAttributes(pcbnew.FP_SMD)
        fp.SetPosition(pcbnew.VECTOR2I(mm(x), mm(10)))
        for i, net in enumerate(pins):
            p = pcbnew.PAD(fp)
            p.SetNumber(str(i + 1))
            p.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            p.SetLayerSet(pcbnew.PAD.SMDMask())
            p.SetShape(pcbnew.PAD_SHAPE_RECT)
            p.SetSize(pcbnew.VECTOR2I(mm(0.8), mm(0.9)))
            fp.Add(p)
            p.SetFPRelativePosition(pcbnew.VECTOR2I(mm(-0.8 if i == 0 else 0.8), 0))
            p.SetNet(nets[net])
        m = pcbnew.FP_3DMODEL()
        m.m_Filename = model
        fp.Add3DModel(m)
        b.Add(fp)
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(pcbnew.VECTOR2I(mm(8.8), mm(10)))
    t.SetEnd(pcbnew.VECTOR2I(mm(15.2), mm(10)))
    t.SetWidth(mm(0.25))
    t.SetLayer(pcbnew.F_Cu)
    t.SetNet(nets["OUT"])
    b.Add(t)
    kicad.save_board(b, path)


def make_project(root):
    lib = os.path.join(root, "lib")
    os.makedirs(os.path.join(lib, "demo.pretty"))
    os.makedirs(os.path.join(lib, "3dmodels"))
    write(os.path.join(lib, "3dmodels", "r0603.step"), "ISO-10303-21;\nEND-ISO-10303-21;\n")
    write(os.path.join(lib, "demo.kicad_sym"), '(kicad_symbol_lib (version 20241209) (generator "test"))\n')
    with open(os.path.join(root, "pcbkit.toml"), "w") as fh:
        fh.write('[boards]\nfolders = ["boards/*"]\n\n[release]\nfab = ["jlcpcb"]\npreviews = false\n\n'
                 '[[release.profile]]\nmatch = "*"\nchecks = []\n\n[production]\nenabled = false\n')
    d = os.path.join(root, "boards", "demo")
    os.makedirs(os.path.join(d, "sheets"))
    draw_board(os.path.join(d, "demo.kicad_pcb"))
    write(os.path.join(d, "demo.kicad_pro"), json.dumps(
        {"meta": {"filename": "demo.kicad_pro", "version": 3},
         "net_settings": {"classes": [{"name": "Default", "track_width": 0.25, "clearance": 0.2}]}}))
    write(os.path.join(d, "demo.kicad_dru"), "(version 1)\n")
    write(os.path.join(d, "demo.kicad_sch"), SCH_ROOT)
    write(os.path.join(d, "sheets", "power.kicad_sch"), SCH_POWER)
    write(os.path.join(d, "fp-lib-table"), 
        '(fp_lib_table\n  (version 7)\n  (lib (name "demo")(type "KiCad")(uri "${KIPRJMOD}/../../lib/demo.pretty")'
        '(options "")(descr ""))\n)\n')
    write(os.path.join(d, "sym-lib-table"), 
        '(sym_lib_table\n  (version 7)\n  (lib (name "demo")(type "KiCad")(uri "${KIPRJMOD}/../../lib/demo.kicad_sym")'
        '(options "")(descr ""))\n)\n')
    # what the copy leaves out: window state, KiCad's lock files, its Local History and backups
    write(os.path.join(d, "demo.kicad_prl"), "{}\n")
    write(os.path.join(d, "~demo.kicad_sch.lck"), "{}\n")
    os.makedirs(os.path.join(d, ".history"))
    write(os.path.join(d, ".history", "demo.kicad_pcb"), "old\n")
    os.makedirs(os.path.join(d, "demo-backups"))
    return d


def release(root, *args):
    """Run pcbkit release in the project; its output."""
    from pcbkit.release import release as R
    cwd, out = os.getcwd(), io.StringIO()
    os.chdir(root)
    try:
        with contextlib.redirect_stdout(out):
            R.main(list(args))
    finally:
        os.chdir(cwd)
    return out.getvalue()


def changelog(root, *args):
    """Run pcbkit changelog in the project; its output."""
    from pcbkit.release import changelog as C
    cwd, out = os.getcwd(), io.StringIO()
    os.chdir(root)
    try:
        with contextlib.redirect_stdout(out):
            C.main(list(args))
    finally:
        os.chdir(cwd)
    return out.getvalue()


def git(root, *args):
    r = subprocess.run(["git", "-C", root, "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def silk_text(text, x=15, y=15, left=False, size=1.0):
    """A silkscreen text on the front."""
    def change(b, pcbnew):
        t = pcbnew.PCB_TEXT(b)
        t.SetText(text)
        t.SetLayer(pcbnew.F_SilkS)
        t.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(size), pcbnew.FromMM(size)))
        t.SetTextThickness(pcbnew.FromMM(size * 0.15))
        if left:
            t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
        t.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
        b.Add(t)
    return change


def silk_gerber(zip_path):
    return next(lines for n, lines in V._zip_files(zip_path) if "Silkscreen" in n and n.startswith("F"))


def edit(root, change):
    """Load the fixture board, change it in pcbnew, save it."""
    import pcbnew
    path = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
    b = pcbnew.LoadBoard(path)
    change(b, pcbnew)
    kicad.save_board(b, path)


def value(ref, v):
    return lambda b, pcbnew: b.FindFootprintByReference(ref).SetValue(v)


def mpn(ref, v):
    """A hidden MPN field, which JLC's files don't carry."""
    def change(b, pcbnew):
        fp = b.FindFootprintByReference(ref)
        fp.SetField("MPN", v)
        next(f for f in fp.GetFields() if f.GetName() == "MPN").SetVisible(False)
    return change


def states(root):
    """What pcbkit production makes of each board: {key: state}, and its problems."""
    from pcbkit import production
    from pcbkit.config import Project
    cwd, problems = os.getcwd(), []
    os.chdir(root)
    try:
        pcbs = production.survey(Project(), problems, [])
    finally:
        os.chdir(cwd)
    return {k: p["state"] for k, p in pcbs.items()}, problems


def move_track(b, pcbnew):
    for t in b.GetTracks():
        t.Move(pcbnew.VECTOR2I(0, pcbnew.FromMM(0.1)))


def comment(b, pcbnew):
    """A note on Cmts.User, which no fab file has."""
    t = pcbnew.PCB_TEXT(b)
    t.SetText("a note")
    t.SetLayer(pcbnew.Cmts_User)
    t.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(5), pcbnew.FromMM(5)))
    b.Add(t)


def entries(root):
    return V.releases(os.path.join(root, "releases", "demo"))


@unittest.skipUnless(kicad.have_pcbnew(), "needs KiCad's Python")
class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = os.path.join(cls.tmp.name, "base")
        make_project(cls.base)
        # released on its title block's date, so there is nothing to stamp while KiCad has the folder open
        with mock.patch.object(V, "today", return_value=datetime.date(2026, 11, 1)):
            cls.first = release(cls.base, "--version", "1.0.0")
        os.remove(os.path.join(cls.base, "boards", "demo", "~demo.kicad_sch.lck"))    # KiCad closed: stamping may go on

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def project(self, name):
        root = os.path.join(self.tmp.name, name)
        shutil.copytree(self.base, root, symlinks=True)
        return root

    def test_first_release_with_its_version_records_the_circuit(self):
        self.assertRegex(self.first, r"released v1\.0 \(1\.0\.0\): first release, --version 1\.0\.0 \(its title block "
                                     r"read v1\.0\)")
        (e,) = entries(self.base)
        c = V.circuit(os.path.join(self.base, "boards", "demo", "demo.kicad_pcb"))
        self.assertEqual(e["circuit"], V.circuit_fingerprint(c))
        self.assertEqual([r[:4] for r in c["parts"]], [["C1", "C_0603", "100n", "C14663"],
                                                        ["R1", "R_0603", "10k", "C25804"],
                                                        ["R2", "R_0603", "10k", "C25804"]])
        self.assertEqual(c["nets"]["OUT"], [["R1", "2"], ["R2", "1"]])

    def test_the_release_folder_holds_a_kicad_copy_that_opens(self):
        import pcbnew
        vdir = os.path.join(self.base, "releases", "demo", "v1.0")
        k = os.path.join(vdir, "kicad")
        found = sorted(os.path.relpath(os.path.join(d, f), k) for d, _, fs in os.walk(k) for f in fs)
        self.assertEqual(found, ["demo.kicad_dru", "demo.kicad_pcb", "demo.kicad_pro", "demo.kicad_sch",
                                 "fp-lib-table", os.path.join("sheets", "power.kicad_sch"), "sym-lib-table"])
        manifest = read(vdir, "MANIFEST.txt")
        self.assertIn("  kicad/sheets/power.kicad_sch\n", manifest)
        self.assertIn("netlist/BOM fingerprint: " + entries(self.base)[0]["circuit"], manifest)
        # the paths that reached ../../lib/ reach it from four levels down, and the one that never resolved is named
        pcb = read(k, "demo.kicad_pcb")
        self.assertIn('(model "${KIPRJMOD}/../../../../lib/3dmodels/r0603.step"', pcb)
        self.assertIn("${KIPRJMOD}/../../../../lib/demo.pretty", read(k, "fp-lib-table"))
        self.assertIn("${KIPRJMOD}/../../../../lib/demo.kicad_sym", read(k, "sym-lib-table"))
        missing = "${KIPRJMOD}/../../../../boards/demo/models/missing.step"
        self.assertEqual(freeze.unresolved(k), [("demo.kicad_pcb", missing, "not in the project either")])
        self.assertIn(f"demo.kicad_pcb: {missing} (not in the project either)", manifest)
        self.assertIn("kicad/ names 1 path it doesn't find (MANIFEST.txt)", self.first)
        # it opens in pcbnew as the board released, and kicad-cli draws its schematic, both sheets
        b = pcbnew.LoadBoard(os.path.join(k, "demo.kicad_pcb"))
        self.assertEqual(sorted(fp.GetReference() for fp in b.GetFootprints()), ["C1", "R1", "R2"])
        self.assertEqual(b.GetTitleBlock().GetRevision(), "v1.0")
        self.assertEqual(V.circuit(os.path.join(k, "demo.kicad_pcb")),
                         V.circuit(os.path.join(self.base, "boards", "demo", "demo.kicad_pcb")))
        pdf = os.path.join(self.tmp.name, "copy.pdf")
        r = subprocess.run([kicad.KICAD_CLI, "sch", "export", "pdf", "-o", pdf, os.path.join(k, "demo.kicad_sch")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(pdf, "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(len(re.findall(rb"/Type\s*/Page[^s]", data)), 2)

    def test_a_board_indented_with_spaces_is_the_same_circuit(self):
        board = os.path.join(self.base, "boards", "demo", "demo.kicad_pcb")
        spaced = os.path.join(self.tmp.name, "spaced.kicad_pcb")
        write(spaced, re.sub(r"(?m)^\t+", lambda m: "  " * len(m.group(0)), read(board)))
        self.assertNotIn("\t", read(spaced))
        self.assertEqual(len(V.circuit(spaced)["parts"]), 3)
        self.assertEqual(V.circuit(spaced), V.circuit(board))

    def test_the_fab_fingerprint_and_the_release_comparison_ignore_the_copy(self):
        vdir = os.path.join(self.base, "releases", "demo", "v1.0")
        bare = os.path.join(self.tmp.name, "bare")
        shutil.copytree(vdir, bare)
        shutil.rmtree(os.path.join(bare, "kicad"))
        self.assertEqual(V.fab_fingerprint(vdir), V.fab_fingerprint(bare))
        # a changed board, a stored fab fingerprint that no longer matches: release compares the files themselves with
        # v1.0's folder, kicad/ in it, and finds them the same
        root = self.project("compare")
        rdir = os.path.join(root, "releases", "demo")
        rs = entries(root)
        rs[-1]["fab"] = "0" * 40
        tomlw.dump({"key": "demo", "release": rs}, os.path.join(rdir, "releases.toml"))
        edit(root, comment)
        out = release(root, "--dry-run")
        self.assertIn("current v1.0 (1.0.0): changed files, same fab output (the same as v1.0's files)", out)

    def test_an_unchanged_board_is_not_released(self):
        root = self.project("unchanged")
        out = release(root)
        self.assertRegex(out, r"boards/demo/demo\.kicad_pcb +current v1\.0 \(1\.0\.0\)\n")
        self.assertEqual(sorted(os.listdir(os.path.join(root, "releases", "demo"))), ["releases.toml", "v1.0"])

    def test_a_value_change_bumps_the_minor_version(self):
        root = self.project("value")
        edit(root, value("R1", "4.7k"))
        out = release(root, "--dry-run")
        self.assertIn("would release v1.1 (1.1.0): minor after 1.0.0: R1 value 10k -> 4.7k", out)
        self.assertIn("would release v1.0.1 (1.0.1): patch after 1.0.0 (--patch): R1 value 10k -> 4.7k",
                      release(root, "--dry-run", "--patch"))
        out = release(root)
        self.assertIn("released v1.1 (1.1.0): minor after 1.0.0: R1 value 10k -> 4.7k", out)
        old, new = entries(root)
        self.assertEqual(new["note"], "minor after 1.0.0: R1 value 10k -> 4.7k")
        self.assertNotEqual(old["circuit"], new["circuit"])
        # the two versions open side by side, each as it was released
        import pcbnew
        boards = [pcbnew.LoadBoard(os.path.join(root, "releases", "demo", v, "kicad", "demo.kicad_pcb"))
                  for v in ("v1.0", "v1.1")]
        self.assertEqual([b.FindFootprintByReference("R1").GetValue() for b in boards], ["10k", "4.7k"])
        self.assertEqual([b.GetTitleBlock().GetRevision() for b in boards], ["v1.0", "v1.1"])

    def test_a_moved_track_bumps_the_patch(self):
        root = self.project("track")
        edit(root, move_track)
        out = release(root, "--dry-run")
        self.assertIn("would release v1.0.1 (1.0.1): patch after 1.0.0: same netlist and BOM, new fab output", out)
        self.assertIn("would release v1.1 (1.1.0): minor after 1.0.0 (--minor): same netlist and BOM",
                      release(root, "--dry-run", "--minor"))

    def test_a_release_without_a_circuit_fingerprint(self):
        root = self.project("old")
        rdir = os.path.join(root, "releases", "demo")
        rs = entries(root)
        fp = rs[-1].pop("circuit")
        tomlw.dump({"key": "demo", "release": rs}, os.path.join(rdir, "releases.toml"))
        # a changed circuit can't be told: a patch, and why
        edit(root, value("R1", "4.7k"))
        self.assertIn("would release v1.0.1 (1.0.1): patch after 1.0.0: v1.0 has no netlist/BOM fingerprint",
                      release(root, "--dry-run"))
        # unchanged since that release, it gets the release's recorded
        board = os.path.join("boards", "demo", "demo.kicad_pcb")
        shutil.copy(os.path.join(self.base, board), os.path.join(root, board))
        self.assertIn("current v1.0 (1.0.0): would record v1.0's netlist/BOM fingerprint", release(root, "--dry-run"))
        self.assertIn("current v1.0 (1.0.0): recorded v1.0's netlist/BOM fingerprint", release(root))
        self.assertEqual(entries(root)[-1]["circuit"], fp)

    def test_an_equivalent_recorded_before_the_fingerprint_is_checked_against_it(self):
        root = self.project("equivalent")
        rdir = os.path.join(root, "releases", "demo")
        rs = entries(root)
        rs[-1].pop("circuit")
        tomlw.dump({"key": "demo", "release": rs}, os.path.join(rdir, "releases.toml"))
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        with open(board, "rb") as fh:
            released = fh.read()
        # with no fingerprint to tell by, an MPN that no JLC file shows is the same fab output: an equivalent
        edit(root, mpn("R1", "RC0603FR-0710KL"))
        with open(board, "rb") as fh:
            with_mpn = fh.read()
        self.assertIn("same fab output: recorded as equivalent", release(root))
        # back to the release's own board, which records the fingerprint
        with open(board, "wb") as fh:
            fh.write(released)
        self.assertIn("recorded v1.0's netlist/BOM fingerprint", release(root))
        self.assertEqual(states(root)[0], {"demo": "released"})
        # the equivalent again: its circuit isn't the release's, so it is a change, a minor one
        with open(board, "wb") as fh:
            fh.write(with_mpn)
        self.assertIn("would release v1.1 (1.1.0): minor after 1.0.0: R1 MPN (none) -> RC0603FR-0710KL "
                      "(the fab output is the same)", release(root, "--dry-run"))
        state, problems = states(root)
        self.assertEqual(state, {"demo": "changed"})
        self.assertIn("boards/demo/demo.kicad_pcb: changed since v1.0: run pcbkit release", problems)

    def fresh(self, name, toml=""):
        """A project of the fixture board, never released, KiCad closed."""
        root = os.path.join(self.tmp.name, name)
        make_project(root)
        os.remove(os.path.join(root, "boards", "demo", "~demo.kicad_sch.lck"))
        if toml:
            path = os.path.join(root, "pcbkit.toml")
            write(path, read(path).replace("previews = false\n", "previews = false\n" + toml))
        return root

    def test_a_first_release_needs_its_version(self):
        root = self.fresh("first")
        out = release(root, "--dry-run")
        self.assertIn("not released: a first release needs --version, since the title block reads v1.0, the version "
                      "of any board already built from it; git has no earlier copy of the board reading v1.0 to "
                      "compare with. --version 1.0.0 if no board of v1.0 was built, else the next one: 1.1.0 after a "
                      "change to the circuit, 1.0.1 to the layout only", out)
        # in git: the commit where the title block first read v1.0, and what changed since
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "the board as built")
        commit, day = git(root, "log", "-1", "--format=%h %as").split()
        edit(root, value("R1", "4.7k"))
        self.assertIn(f"since {commit} ({day}), when it first read v1.0, its netlist and BOM changed (1 change: pcbkit "
                      f"changelog --since {commit})", release(root, "--dry-run"))
        self.assertIn(f"### demo, since v1.0 as at {commit} ({day}), when its title block first read v1.0\n\n"
                      "Circuit (netlist and BOM):\n- R1 value 10k -> 4.7k\n", changelog(root))
        self.assertIn("would release v1.1 (1.1.0): first release, --version 1.1.0 (its title block read v1.0)",
                      release(root, "--dry-run", "--version", "1.1.0"))
        # a draft's rev is adopted: no board was built under it
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        write(board, read(board).replace('(rev "v1.0")', '(rev "0.1-draft")'))
        self.assertIn("would release v0.1 (0.1.0): first release, its title block's 0.1-draft",
                      release(root, "--dry-run"))

    def test_the_version_and_date_as_text_variables(self):
        root = self.fresh("variables", 'date_format = "%m.%Y"\n')
        edit(root, silk_text("${REVISION} ${ISSUE_DATE}"))
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        self.assertIn("released v1.0 (1.0.0)", release(root, "--version", "1.0.0"))
        when = V.date_text(V.today(), "%m.%Y")
        text = read(board)
        self.assertEqual((V.title_rev(text), V.title_field(text, "date")), ("v1.0", when))
        self.assertIn('(gr_text "${REVISION} ${ISSUE_DATE}"', text)        # KiCad fills it in when it plots
        sch = read(root, "boards", "demo", "demo.kicad_sch")
        self.assertEqual((V.title_rev(sch), V.title_field(sch, "date")), ("v1.0", when))
        self.assertEqual(entries(root)[0]["date"], V.today())               # releases.toml keeps the ISO date
        # the release's files compared with a board made again: stamped with the release's own date text
        copy = os.path.join(self.tmp.name, "variables-compare")
        shutil.copytree(root, copy, symlinks=True)
        rs = entries(copy)
        rs[-1]["fab"] = "0" * 40
        tomlw.dump({"key": "demo", "release": rs}, os.path.join(copy, "releases", "demo", "releases.toml"))
        edit(copy, comment)
        self.assertIn("current v1.0 (1.0.0): changed files, same fab output (the same as v1.0's files)",
                      release(copy, "--dry-run"))
        # the next version: the same text on the board, another label in the Gerbers' silkscreen
        edit(root, value("R1", "4.7k"))
        self.assertIn("released v1.1 (1.1.0)", release(root))
        self.assertIn('(gr_text "${REVISION} ${ISSUE_DATE}"', read(board))
        z = [os.path.join(root, "releases", "demo", v, f"GERBER-demo-{v}.zip") for v in ("v1.0", "v1.1")]
        self.assertNotEqual(silk_gerber(z[0]), silk_gerber(z[1]))
        self.assertEqual([x for x in V._zip_files(z[0]) if "Silkscreen" not in x[0]],
                         [x for x in V._zip_files(z[1]) if "Silkscreen" not in x[0]])

    def test_what_would_print_wrong_is_not_released(self):
        root = self.project("vv")
        edit(root, value("R1", "4.7k"))
        edit(root, silk_text("v${REVISION}"))
        self.assertIn("not released: F.SilkS text 'v${REVISION}' would print vv", release(root, "--dry-run"))
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        write(board, read(board).replace('"v${REVISION}"', '"${CURRENT_DATE}"'))
        self.assertIn("not released: F.SilkS text '${CURRENT_DATE}' prints the day the Gerbers are made",
                      release(root, "--dry-run"))

    def test_the_silkscreen_check_sees_what_the_variable_prints(self):
        """DRC measures ${REVISION} as KiCad fills it in: a longer label that runs over a pad is a new finding, as
        restamp() counts them."""
        from pcbkit.release import release as R
        root = self.project("silk")
        edit(root, silk_text("${REVISION}", x=2, y=10, left=True))
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        before = R.checks(board, {"checks": ["drc"]})
        V.stamp(board, "v1.0", "v1.0.0-and-then-a-long-label", "2026-11-15")
        after = R.checks(board, {"checks": ["drc"]})
        self.assertGreater(after["silk"], before["silk"])

    def test_the_changelog_since_the_last_release(self):
        root = self.project("changelog")
        edit(root, value("R1", "4.7k"))
        edit(root, move_track)
        self.assertEqual(changelog(root), "## Unreleased\n\n### demo, since v1.0 (2026-11-01)\n\n"
                                          "Circuit (netlist and BOM):\n- R1 value 10k -> 4.7k\n\n"
                                          "Layout:\n- tracks or vias moved or resized (as many, as long)\n")
        release(root)
        out = changelog(root, "--all")
        self.assertIn("### demo, since v1.1 (%s)\n\n- no change to the netlist, BOM or layout\n" % V.today(), out)
        # the heading a project's CHANGELOG.md gives a version (docs/CONVENTIONS.md)
        self.assertIn("## demo v1.1 (released %s)\n\nSince v1.0.\n\nreleases.toml: minor after 1.0.0: R1 value 10k -> "
                      "4.7k\n\nCircuit (netlist and BOM):\n- R1 value 10k -> 4.7k\n" % V.today(), out)
        self.assertIn("## demo v1.0 (released 2026-11-01)\n\n", out)
        # against a board named: an as-built copy kept in the project
        built = os.path.join(root, "archive", "demo-as-built.kicad_pcb")
        os.makedirs(os.path.dirname(built))
        shutil.copy(os.path.join(root, "releases", "demo", "v1.0", "kicad", "demo.kicad_pcb"), built)
        self.assertIn("### demo, since archive/demo-as-built.kicad_pcb\n\nCircuit (netlist and BOM):\n"
                      "- R1 value 10k -> 4.7k\n", changelog(root, "--since", built))

    def test_a_current_board_with_a_label_problem_is_warned(self):
        """Released before pcbkit refused v${REVISION}: still current, and the line says what its next release will
        be refused for."""
        from pcbkit.config import Project
        from pcbkit.release import release as R
        root = self.project("current-vv")
        edit(root, silk_text("v${REVISION}"))
        cwd = os.getcwd()
        os.chdir(root)
        try:
            project = Project()
            src = R.source_key(project, project.pcb("demo"))
        finally:
            os.chdir(cwd)
        rs = entries(root)
        rs[-1]["source"] = src
        tomlw.dump({"key": "demo", "release": rs}, os.path.join(root, "releases", "demo", "releases.toml"))
        self.assertIn("current v1.0 (1.0.0): warning: F.SilkS text 'v${REVISION}' would print vv",
                      release(root, "--dry-run"))

    # ---- the standard as a gate (pcbkit standard; "standard" in the profile's checks) ----
    def with_standard(self, name, more=""):
        """A copy of the released project whose profile checks the standard. The fixture board prints no version, and
        its power sheet has no title block: two errors of the standard."""
        root = self.project(name)
        toml = os.path.join(root, "pcbkit.toml")
        write(toml, read(toml).replace("checks = []", 'checks = ["standard"]') + more)
        return root

    WAIVED = ('\n[[standard.waive]]\nboard = "demo"\ncheck = "version"\nnote = "a 30 x 20 mm fixture: no room; v2"\n'
              '\n[[standard.waive]]\ncheck = "title-block"\nitems = ["sheets/power.kicad_sch"]\n'
              'note = "a generated sheet; its title comes with the generator\'s next run"\n')

    def test_a_changed_board_with_an_error_of_the_standard_is_not_released(self):
        root = self.with_standard("standard-refused")
        edit(root, value("R1", "4.7k"))
        out = release(root)
        self.assertIn("not released: no silkscreen text prints the version: add one with ${REVISION} (and "
                      "${ISSUE_DATE}), which release fills from the title block; no title block: "
                      "sheets/power.kicad_sch (pcbkit standard says more: fix, or waive with a note in pcbkit.toml)", out)
        self.assertEqual([e["label"] for e in entries(root)], ["v1.0"])
        self.assertFalse(os.path.exists(os.path.join(root, "releases", "demo", "v1.1")))
        self.assertEqual(V.title_rev(read(root, "boards", "demo", "demo.kicad_pcb")), "v1.0")     # nothing stamped

    def test_a_waiver_with_a_note_lets_the_board_out_and_is_counted(self):
        root = self.with_standard("standard-waived", self.WAIVED)
        edit(root, value("R1", "4.7k"))
        out = release(root)
        self.assertRegex(out, r"released v1\.1 \(1\.1\.0\): minor after 1\.0\.0: R1 value 10k -> 4\.7k; "
                              r"standard: \d+ notes, 2 waived")
        self.assertEqual([e["label"] for e in entries(root)], ["v1.0", "v1.1"])
        # a waiver without its note waives nothing, and is an error itself
        root = self.with_standard("standard-no-note", self.WAIVED.replace('note = "a 30 x 20 mm fixture: no room; v2"\n', ""))
        edit(root, value("R1", "4.7k"))
        out = release(root)
        self.assertIn("not released: no silkscreen text prints the version", out)
        self.assertIn("a waiver without a note: say what is left out and why: version", out)

    def test_a_waiver_written_wrongly_stops_the_release_with_its_reason(self):
        """It is one of the standard's errors, in the line that says the board is not released: a waiver the tool
        can't read must not end the run without a word, nor let the board out."""
        root = self.with_standard("standard-bad-waiver", self.WAIVED + '\n[[standard.waive]]\ncheck = "mounting"\n'
                                  'items = 5\nnote = "held by its connector"\n')
        edit(root, value("R1", "4.7k"))
        out = release(root)
        self.assertIn("not released: a waiver's items are a list of references, nets or sheets: mounting (5)", out)
        self.assertEqual([e["label"] for e in entries(root)], ["v1.0"])

    def test_a_board_that_meets_the_standard_is_released(self):
        root = self.with_standard("standard-met")
        edit(root, silk_text("demo ${REVISION} ${ISSUE_DATE}"))
        sheet = os.path.join(root, "boards", "demo", "sheets", "power.kicad_sch")
        write(sheet, read(sheet).replace('\t(lib_symbols)', '\t(title_block (title "demo"))\n\t(lib_symbols)'))
        out = release(root)
        self.assertRegex(out, r"released v1\.0\.1 \(1\.0\.1\): patch after 1\.0\.0: same netlist and BOM, new fab output; "
                              r"standard: \d+ notes;")
        self.assertEqual(V.title_rev(read(sheet)), "v1.0.1")           # and its title block is stamped with the others

    def test_a_board_unchanged_since_its_release_is_warned(self):
        root = self.with_standard("standard-current")
        out = release(root, "--dry-run")
        self.assertIn("current v1.0 (1.0.0): warning: no silkscreen text prints the version", out)
        self.assertRegex(out, r"sheets/power\.kicad_sch \(pcbkit standard says more: fix, or waive with a note in "
                              r"pcbkit\.toml\); standard: \d+ notes")

    def test_with_releases_off_the_standard_is_still_checked(self):
        root = self.with_standard("standard-checks-only")
        toml = os.path.join(root, "pcbkit.toml")
        write(toml, read(toml).replace("[release]\n", "[release]\nenabled = false\n"))
        out = release(root)
        self.assertIn("checked: no silkscreen text prints the version", out)
        self.assertIn("no title block: sheets/power.kicad_sch", out)
        # nothing after the checks runs, release's own refusal of v${REVISION} neither: it is said here, once
        edit(root, silk_text("v${REVISION} ${CURRENT_DATE}"))
        out = release(root)
        self.assertIn("checked: F.SilkS text 'v${REVISION} ${CURRENT_DATE}' would print vv", out)
        self.assertEqual(out.count("would print vv"), 1)
        self.assertEqual(out.count("prints the day the Gerbers are made"), 1)
        self.assertIn("no title block: sheets/power.kicad_sch", out)
        self.assertEqual(entries(root)[-1]["label"], "v1.0")           # and nothing is released

    def test_the_default_profile_checks_the_standard(self):
        from pcbkit.config import DEFAULT_PROFILE
        self.assertEqual(DEFAULT_PROFILE["checks"], ["erc", "drc", "parity", "standard"])
        from pcbkit.release import release as R
        self.assertEqual(R.standard("no.kicad_pcb", dict(checks=["erc", "drc"])), dict(errors=[], prints=[], said=""))

    def test_the_fab_fingerprint_is_of_the_board_as_stamped(self):
        """A board without a title takes the schematic's when stamped; ${TITLE} then prints it, so the fab
        fingerprint recorded is made after the stamp."""
        from pcbkit.config import Project
        from pcbkit.release import release as R
        root = self.fresh("title")
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        write(board, re.sub(r'\n\t*\(title "demo"\)', "", read(board)))
        edit(root, silk_text("${TITLE} ${REVISION}"))
        self.assertEqual(V.title_field(read(board), "title"), "")
        release(root, "--version", "1.0.0")
        self.assertEqual(V.title_field(read(board), "title"), "demo")
        cwd = os.getcwd()
        os.chdir(root)
        try:
            project = Project()
            pcb = project.pcb("demo")
            self.assertEqual(entries(root)[0]["fab"], R.fab_fingerprint(project, board, pcb["profile"]))
        finally:
            os.chdir(cwd)

    def test_the_changelog_checks_a_releases_base_commit(self):
        """Without a kicad/ copy, the board at the release's base commit stands in only when it is the release's
        netlist and BOM."""
        root = self.project("base-commit")
        shutil.rmtree(os.path.join(root, "releases", "demo", "v1.0", "kicad"))
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "as released")
        same = git(root, "rev-parse", "--short", "HEAD")
        edit(root, value("R1", "4.7k"))
        git(root, "commit", "-q", "-am", "R1 changed, not released")
        other = git(root, "rev-parse", "--short", "HEAD")
        path = os.path.join(root, "releases", "demo", "releases.toml")
        for base, said in ((same, f"### demo, since v1.0 (2026-11-01) as at its base commit {same} (the same "
                                  "netlist and BOM; the layout as committed then)\n\nCircuit (netlist and BOM):\n"
                                  "- R1 value 10k -> 4.7k\n"),
                           (other, f"- nothing to compare with: v1.0 has no kicad/ copy, and the board at its base "
                                   f"commit {other} isn't its netlist and BOM: --since a board or git revision\n")):
            rs = entries(root)
            rs[-1]["base_commit"] = base
            tomlw.dump({"key": "demo", "release": rs}, path)
            self.assertIn(said, changelog(root))

    def test_a_board_without_a_title_block_goes_by_its_schematics(self):
        """KiCad's blank board has no title block: a first release reads the root schematic's rev instead."""
        root = self.fresh("no-title")
        board = os.path.join(root, "boards", "demo", "demo.kicad_pcb")
        text = read(board)
        s, e = V.title_block(text)
        write(board, text[:text.rfind("\n", 0, s)] + text[e:])
        self.assertEqual(V.title_rev(read(board)), "")
        self.assertIn("not released: a first release needs --version, since the schematic's title block reads v1.0",
                      release(root, "--dry-run"))
        # the changelog goes by the same rev: the board at the commit where the schematic first read it
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "as built")
        commit, day = git(root, "log", "-1", "--format=%h %as").split()
        edit(root, value("R1", "4.7k"))
        self.assertIn(f"since {commit} ({day}), when it first read v1.0, its netlist and BOM changed",
                      release(root, "--dry-run"))
        self.assertIn(f"### demo, since v1.0 as at {commit} ({day}), when its schematic's title block first read "
                      "v1.0\n\nCircuit (netlist and BOM):\n- R1 value 10k -> 4.7k\n", changelog(root))
        sch = os.path.join(root, "boards", "demo", "demo.kicad_sch")
        write(sch, read(sch).replace('(rev "v1.0")', '(rev "0.2-draft")'))
        self.assertIn("would release v0.2 (0.2.0): first release, its schematic's title block's 0.2-draft",
                      release(root, "--dry-run"))


if __name__ == "__main__":
    unittest.main()
