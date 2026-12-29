"""Parts we keep using: LCSC numbers for the stock resistors and capacitors, by value and package.

All JLC Basic or Preferred (no extended-part fee) unless noted. Harvested from the projects' builder.py tables;
check stock with `pcbkit jlc --lcsc C25744 ...` or bomi before an order. Add a part here only once it has been
ordered and worked.

The catalog of proven ICs, drivers and connectors is library/PARTS.md (written for people, with the notes);
`pcbkit parts [TEXT]` lists its parts with the current stock from the JLC parts cache, and `pcbkit parts --watch` the
ones whose stock is watched, with the levels to alert at, as the daily stock watch reads them.
"""
import json
import os
import re
import sys

CATALOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "library", "PARTS.md")
FP = {
    "R0402": "Resistor_SMD:R_0402_1005Metric",
    "R0603": "Resistor_SMD:R_0603_1608Metric",
    "C0402": "Capacitor_SMD:C_0402_1005Metric",
    "C0603": "Capacitor_SMD:C_0603_1608Metric",
    "C0805": "Capacitor_SMD:C_0805_2012Metric",
    "C1206": "Capacitor_SMD:C_1206_3216Metric",
}

# 0402 resistors (1 %)
RES = {"27": "C25156", "33": "C25105", "1k": "C11702", "1.2k": "C25862", "4.7k": "C25900", "5.1k": "C25905",
       "10k": "C25744", "22k": "C25768", "100k": "C25741"}
# 0603 resistors, for hand-soldered sides that want nothing smaller than 0603
RES0603 = {"1k": "C21190", "10k": "C25804", "22k": "C31850", "100k": "C25803"}

# capacitors: value -> (LCSC, footprint key)
CAP = {"15pF": ("C1548", "C0402"), "100nF": ("C1525", "C0402"), "1uF": ("C52923", "C0402"), "4.7uF": ("C23733", "C0402"),
       "10uF": ("C19702", "C0603"), "22uF": ("C45783", "C0805"), "100uF": ("C15008", "C1206")}
CAP0603 = {"100nF": "C14663", "10uF": "C19702"}


def resistor(value, pkg="0402"):
    """(footprint, LCSC) for a stock resistor."""
    if pkg == "0603":
        return FP["R0603"], RES0603[value]
    return FP["R0402"], RES[value]


def capacitor(value, pkg=None):
    """(footprint, LCSC) for a stock capacitor; pkg="0603" forces 0603 where a 0603 part exists."""
    lcsc, fpkey = CAP[value]
    if pkg == "0603" and fpkey != "C0603":
        lcsc, fpkey = CAP0603[value], "C0603"
    return FP[fpkey], lcsc


def catalog(path=CATALOG):
    """Parts from the tables in library/PARTS.md: dicts with section, group (the heading right above the table), part,
    lcsc, codes (every LCSC number in the cell), package, use, proven_by, and low and out: the stock levels to alert
    at, None when the part isn't watched."""
    rows, section, group = [], "", ""
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith(("## ", "### ")):
                group = line.lstrip("#").strip()
                if line.startswith("## "):
                    section = group
            cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else []
            if len(cells) < 5 or not re.fullmatch(r"C\d{3,9}(, *C\d{3,9})*", cells[1]):
                continue
            codes = re.findall(r"C\d+", cells[1])
            low, out = _levels(cells[3], cells[0])
            rows.append(dict(section=section, group=group, part=cells[0], lcsc=codes[0], codes=codes, package=cells[2],
                             use=cells[4], proven_by=cells[5] if len(cells) > 5 else "", low=low, out=out))
    return rows


def _levels(cell, part):
    """(low, out) from an "Alert below" cell, "1000 / 20"; (None, None) for a dash."""
    if cell in ("–", "-", ""):
        return None, None
    m = re.fullmatch(r"(\d+) */ *(\d+)", cell)
    if not m or int(m[1]) <= int(m[2]):
        raise ValueError('%s: "Alert below" is "%s"; write it low / out, as 1000 / 20, or – for a part not watched'
                         % (part, cell))
    return int(m[1]), int(m[2])


def watched(rows):
    """The watched rows as the stock watch takes them: id (the first LCSC number), name, codes, group, use, out, low."""
    return [dict(id=r["lcsc"], name=r["part"], codes=r["codes"], group=r["group"],
                 use=r["use"] + ("; %s" % r["proven_by"] if r["proven_by"] else ""), out=r["out"], low=r["low"])
            for r in rows if r["low"] is not None]


def main(argv=None):
    """pcbkit parts [TEXT] [--low N] [--watch]: the catalog with current stock; TEXT filters by part or use."""
    import argparse
    import sqlite3
    from .jlc import DB
    ap = argparse.ArgumentParser(prog="pcbkit parts", description=main.__doc__)
    ap.add_argument("text", nargs="?", help="filter on part number or use (case-insensitive)")
    ap.add_argument("--low", type=int, help="flag stock below this (default: the part's own level in the catalog's "
                                            "\"Alert below\" column, 5000 where it has none)")
    ap.add_argument("--watch", action="store_true", help="print the watched parts and their levels as JSON, no stock")
    a = ap.parse_args(argv)
    try:
        rows = [r for r in catalog() if not a.text or a.text.lower() in (r["part"] + " " + r["use"]).lower()]
    except ValueError as e:
        sys.exit("library/PARTS.md: %s" % e)
    if a.watch:
        print("[\n%s\n]" % ",\n".join(json.dumps(w, ensure_ascii=False) for w in watched(rows)))
        return
    live = {}
    if os.path.exists(DB):
        db = sqlite3.connect(DB)
        codes = [c for r in rows for c in r["codes"]]
        q = "select LCSC, Stock, Library_Type, Price from components where LCSC in (%s)" % ",".join("?" * len(codes))
        live = {r[0]: r[1:] for r in db.execute(q, codes)} if rows else {}
        import time
        print("stock from %s (cache of %s)" % (DB, time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(DB)))))
    else:
        print("no parts cache at %s; showing the catalog only" % DB)
    group = None
    for r in rows:
        if r["group"] != group:
            group = r["group"]
            print("\n" + group)
        found = [live[c] for c in r["codes"] if c in live]
        stock = sum(f[0] for f in found) if found else None
        kind, price = found[0][1:] if found else ("", None)
        low = a.low if a.low is not None else r["low"] or 5000
        flag = "  LOW" if stock is not None and stock < low else ("  not in cache" if live and stock is None else "")
        print("  %-22s %-10s %-12s %8s %-9s %-7s %s%s" % (r["part"], r["lcsc"], r["package"],
              "-" if stock is None else stock, kind, "" if price is None else "$%.3f" % price, r["use"], flag))


if __name__ == "__main__":
    main(sys.argv[1:])
