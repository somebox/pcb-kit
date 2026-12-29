---
name: bom-cost
description: Keep a KiCad board's BOM, stock and cost honest with bomi and the JLC parts cache. Use when choosing parts, checking stock before an order, finding what drives the cost, or writing BOM.md for a project.
license: MIT
compatibility: bomi 1.1.0 or later, the pcbkit CLI, and konnect's JLCPCB parts cache.
---

# BOM, stock and cost

Two tools: `pcbkit jlc` for quick look-ups in konnect's JLCPCB cache (no network), and **bomi** for the project BOM
(a `.bomi/` project per board folder, synced from the KiCad schematic, stock and prices refreshed from JLC's search
API; datasheets from LCSC). The commands below need bomi 1.1.0 or later (`bomi --version`).

## Start from what worked

`library/PARTS.md` in the kit lists the parts that have been on built boards, with their circuit notes and the
lessons from them. Check it before searching, and run `pcbkit parts` for their current stock. When a new part has
been built and works, add it there with the project and what to watch for; parts in a design that isn't built yet go
in its second section. Its "Alert below" column (`1000 / 20`: low, out) puts a part on the daily stock watch: give a
level to one that is hard to replace or has run out before, and `–` to the rest.

## Commands

```bash
pcbkit jlc --desc "%buck%" --package "SOT-23%" --basic     # first look, local cache
bomi init --name <b> --datasheet-dir ../../docs/datasheets  # once, in the board folder (pcbkit new does it)
bomi import kicad <b>.kicad_sch --replace                   # in the board folder: sync LCSC numbers and values
bomi list --check                                           # refresh stock and price, flag problems
bomi status --format json                                   # cost at qty 1, Basic/Preferred/Extended counts, data age
bomi info U201                                              # one part, by designator (also in a range) or LCSC code
bomi compare C2913202 C2913201                              # candidates side by side
bomi datasheet C9864 --summary                              # PDF plus a markdown summary, into docs/datasheets
```

Run bomi in the board folder. From the repository root, `--project boards/<b>` picks the board's BOM, and `bomi
import kicad boards/<b>/<b>.kicad_sch` finds it too; but `--project` doesn't move bomi: `init` always makes `.bomi/` in
the folder it runs in, and a path given to `-o` is relative to that folder. A board made before `--datasheet-dir`
existed has no datasheet folder of its own: add `datasheet_dir: ../../docs/datasheets` to its `.bomi/project.yaml`
(relative to the board, so it works from anywhere), or pass `-o ../../docs/datasheets` in the board folder
(`-o docs/datasheets` from the root).
Set `low_stock_threshold: 5000` in bomi's config so `list` and `status` flag the same lines as the stock-risk rule
below.

`import kicad` keeps each line's KiCad value in `value`, and the notes for what was written by hand. The first import
of a BOM made with bomi 1.0 lists "Check notes": old notes that differ from the current KiCad value. They are usually
the value from before a part change; fix or remove them.

## BOM.md

Write it from bomi's output, dated, in the board's project. The sections that have earned their place:

- **Source and scope:** the sync command, the date the prices were taken, what is excluded (kit parts, PCB; the assembly fees have their own section).
- **Cost drivers:** the ten most expensive lines, with LCSC code, part, refs, quantity, cost per board at 1 and 100.
- **Extended parts:** count them (`bomi status` gives Basic, Preferred and Extended), and list the cheap swaps: a
  Basic value that shifts a threshold by a negligible amount, one LED colour instead of four. Under Economic a swap saves the part's loading fee per order; under
  Standard, where Basic and Extended pay the same, only the difference in part price (fee table below).
- **Stock risks:** any line under 5,000 in stock (`pcbkit parts --low 5000`), with the nearest substitute
  and what changes in the circuit if it is used.
- **Assembly estimate:** the per-order fees for the PCBA type and sides the order will use (below). For a handful of
  boards they outweigh the parts, so the cost per set isn't the parts alone.

## What JLC's assembly costs

Read off Orbitchron's quotes, 2026-10-26, 5 boards (its PRODUCTION.md, Costs). Re-read them from a fresh quote
before relying on them.

| Fee | Standard PCBA | Economic PCBA |
| --- | --- | --- |
| Setup | $25.75 per side | $8.24 |
| Stencil | $8.27 per side | $1.55 |
| Parts loading | $1.55 per unique part, Basic or Extended alike | $3.09 per unique Extended part; Basic free |
| X-ray | $8.25 on the driver, which has a module and a WSON | - |
| Limits | the fab-order skill, "What JLC assembles" | |

At 5 boards, Orbitchron's double-sided driver came to $182.25 of assembly. $122.79 of that was fees, and $53.32 parts.

## Rules

- Stock and price numbers carry a date: `bomi status` and `bomi info` show when bomi fetched them. Re-run
  `bomi list --check` before an order and update BOM.md; it warns about a part JLC's search no longer returns,
  whose old figures it keeps. Its stock figure is JLC's search API's, which can differ from the part page: on
  2026-11-16 it showed 124 of a TPS259470A while JLC and LCSC both had none.
- **Before the user signs off on an order, read every placed part's stock on JLC itself, that day**
  (`jlcpcb.com/partdetail/<LCSC code>`: In Stock and Available Order Qty, which can differ), and again when the user
  says they are about to pay on a later day. Look into each questionable figure before going on: one under the
  order's need with a margin, stock shown with nothing orderable, two sources that disagree, a sharp move since the
  last reading. Report each with the time it was read and the way out (JLC's BOM page, a substitute, a pre-order).
- A substitute that needs a circuit change (a divider, inverted logic) goes into DESIGN.md as a decision, not just BOM.md.
- Basic parts first for passives (`pcbkit.parts` has the stock R/C table); Extended only where the function needs
  it, with the reason in BOM.md.
- Hand-soldering pays only when it takes a whole side off the assembly order (fab-order skill, What JLC assembles).
- A look is `pcbkit jlc` or `bomi info` for the parts asked about, each figure with its date and where it was read
  (the cache, bomi, JLC's page). BOM.md is not rewritten for it.
