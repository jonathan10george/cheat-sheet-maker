# Content file schema (`exam-reference-sheet/1`)

The content file is JSON. Paths in it are relative to the file. Unknown keys are ignored, so notes can live in keys that start with `_`. At the top level and in `rules` and `layout`, any other unknown key also gets a warning, since it is usually a misspelled key, and a misspelled rule means that exam rule is not applied. An unknown top-level key whose value holds exam rules (`paper`, `sides_allowed`, `mode` or `min_font_pt`), such as `rule` for `rules`, gets a warning that those exam rules are NOT applied. A build's report prints the top-level and `rules` key warnings first, ahead of every other warning.

## Top level

| Key | Required | Meaning |
|---|---|---|
| `format` | no | `"exam-reference-sheet/1"`. |
| `title` | yes | The banner title, in capitals: `"ECON 101 FINAL"`. |
| `doc_title` | no | The document title, used in the file's properties and the sources file. |
| `rules` | no | The exam's rules, below. |
| `layout` | no | Overrides for an unusual exam, below. Usually left out. |
| `units` | yes | The color units, at least one. |
| `sides` | yes | One object per side in print order, at most 8. |

### `rules`

| Key | Default | Meaning |
|---|---|---|
| `paper` | `"letter"` | `letter`, `a4`, `index-5x8`, `index-4x6` or `index-3x5`. For any other size, use the largest preset that fits inside it and prints on the student's paper (legal takes `letter`; see SKILL.md step 1). |
| `sides_allowed` | the number of sides | How many sides the exam allows. More sides than this is an error; fewer gives a warning. |
| `mode` | `"typed"` | `typed`, or `handwriting` for a larger copy-by-hand master. |
| `min_font_pt` | `null` | The exam's minimum font size. Body, lines, banner and chips grow to meet it, and SVG figure labels below it are flagged. `build_sheet.py --capacity PAPER --min-font PT` shows the space at that size. |

Any other key in `rules`, such as `sides` or `min_font`, gets a warning that the exam rule it was meant to set is not applied.

### `layout`

`body_pt` (5 to 16), `line_pt` (at least the body size and at most 32), `columns` (1 to 4) and `margin_in` (0.1 to 1.0). Each value must be a number in its range: a string such as `"9pt"`, or a `line_pt` of 40, is an error that names the key. Any other key, such as a misspelled `body_size`, is ignored with a warning that names these four; only notes, in keys that start with `_`, pass without one. Use them only when the exam demands it, or to use space left over once everything worth adding is on; the presets were tuned on real sheets. `--capacity` cannot see them, so budget from the capacity lines at the top of a build's report.

## `units`

```json
{"id": "u1", "name": "Midterm 1", "color": "yellow", "legend": true}
```

`id` is required and unique; sections point to it. `name` is the legend text. `color` is one of `yellow`, `green`, `blue`, `orange`, `purple`, `teal` and `gray`, and by default they cycle in that order. `"legend": false` keeps a unit, such as exam habits, out of the banner legend.

## `sides`

```json
{"label": "SIDE 1", "subtitle": "Lessons 1 to 14", "blocks": []}
```

`label` (default `SIDE n`) appears in gold in the banner and must be unique. Labels that differ only in case, spacing or punctuation, such as `SIDE 1` and `Side-1`, count as the same label and are an error, because the builder tells the sides apart by their printed labels. `subtitle` follows it in white. `blocks` is required, and its first block must be a section.

## Blocks

Every block has a `type`. Every block except `section` and `colbreak` should have a `source`: the lecture and slide, the chapter and page, or the graded item ("graded quiz 3"), never a question number. The build warns when one is missing.

| `type` | Fields | What it makes |
|---|---|---|
| `section` | `title` and `unit` (required), `short`, `tag`, `caps` | A numbered section bar. The title prints in capitals, except notation whose case carries meaning (see Section titles below). `short` is the index name, one or two words (default: the title, with any line break as a space). `tag` is the right-aligned lesson tag. |
| `item` | `label` (required), `text`, `kind`, `keep_lines` | A labeled rule. `kind` is `fact` (default), `trap` or `method`. `"keep_lines": true` keeps it in one column. |
| `rows` | `rows`, a list of at least one row, each a string or a number (required) | One-line decision rows in a thin-ruled table. |
| `table` | `rows`, a list of at least one row, each a list of cells (required), `widths`, `head`, `plain`, `unit` | A grid. `widths` is a list of numbers, the column fractions, adding up to 1. `head` (default true) makes the first row a header, filled with `unit`'s pastel if given. `plain` (default false) drops the bold first column. |
| `figure` | `src` (required), `alt`, `width` | An `.svg` or `.png` file. `alt` describes it. `width` is the share of the column it fills, a number with 0 < width ≤ 1 (default 1). |
| `text` | `text` (required) | A plain paragraph. |
| `box` | `text` (required) | A gray boxed rule. |
| `colbreak` | none | Ends the column here. Two in a row leave an empty column. |

## Section titles

A section title prints in capitals, but notation keeps its case. The builder splits the title into runs of letters, digits and apostrophes (' or ’); a space, hyphen, slash or any other character ends a run. A run keeps its case when its letters have a capital after the first letter (pH, mM, cDNA, DNase, McNemar’s, HbA1c) or include a Greek letter (μM, α), and it also contains a lowercase or Greek letter. Only the letters before an apostrophe inside a run decide, so McNemar’s keeps its case and DNA’s still prints DNA’S. Every other run prints in capitals.

| Title as written | Prints as |
|---|---|
| McNemar’s test | McNemar’s TEST |
| HbA1c levels | HbA1c LEVELS |
| β-galactosidase assay | β-GALACTOSIDASE ASSAY |
| Ka/Kb and NaCl | KA/KB AND NaCl |
| mM vs μM, α and β | mM VS μM, α AND β |
| Km, Vmax and pH | KM, VMAX AND pH |
| DNA’s role | DNA’S ROLE |
| Cloning | CLONING |

`"caps": false` prints the title exactly as written. Use it when a run such as Ka must keep its case, and type the rest of the title in capitals yourself.

## Field types

- `text`, `label`, `title`, `tag`, `short`, `alt` and `source` must be strings when present. `null` is an error that names the field; leave the key out instead.
- `caps`, `head`, `plain` and `keep_lines` on a block, and `legend` on a unit, must be `true` or `false` when present. A string such as `"no"` is an error that names the field.
- A cell of `rows` or a table may be a string or a number. Numbers print as written: `30` prints 30 and `0.05` prints 0.05. A `true`, `false`, `null`, list or object cell is an error that names the block, the row and the column.
- `rows` and table blocks need at least one row.
- A figure's `width` must be a number with 0 < width ≤ 1, and `widths` a list of numbers.

## Inline marks

These work in `text`, `rows` and table cells only. Anywhere else a mark prints as typed: labels print exactly as typed, and the build warns when a label contains a mark. The one exception is `\n`, which also breaks the line in a section title, its tag and an item label; a section's index name, when it comes from the title, shows the break as a space. Keep `\n` out of the banner (`title`, side labels and subtitles, unit names and `short`): the banner's rows have a fixed height, so a break there hides the text after it, and the build warns.

| Mark | Prints as | Use for |
|---|---|---|
| `**words**` | bold | the words that carry the answer |
| `!!words!!` | bold dark red | a warning inside a line |
| `` `code` `` | Courier, 1.5 pt smaller | code, sequences, exact syntax |
| `[[tag]]` | a small white chip in the section's ink | tags such as `[[R]]` or `[[L7]]` |
| `\n` | a line break | stacking inside one block |

Marks must be paired; an unpaired mark prints as typed, and the build warns.

## Typography

- Curly quotes (“ ” ‘ ’), arrows (→ ←), ≤ ≥ ≠ ≈ ±, × and Greek letters print correctly, so use them. Use curly quotes and apostrophes in sheet text; a straight ' is fine as a prime, as in f'(x); keep straight quotes inside backtick code.
- EB Garamond lacks some math symbols: ∪ ∩ ∈ ∉ ⊂ ⊆ ≡ ∝ ≅ ∀ ∃ ∧ ∨ ⇔. They print from a fallback font that may look out of place, and the build warns, so check them in the preview or write the idea in words.
- No em or en dashes: use a comma, a colon or "to". The build warns about them.
- To keep a short formula or phrase on one line, join its parts with no-break spaces, written `\u00a0` in JSON. After a `|` inside a formula, also put a word joiner, `\u2060`, because LibreOffice may break a line right after `|` even beside a no-break space: `"P(Z\u00a0=\u00a01\u00a0|\u2060\u00a0X)"` prints P(Z = 1 | X) on one line.
- The build warns when one unbreakable word or glued formula is wider than its column or table cell. Split it with an ordinary space, or widen that table column.

## Errors and warnings

Errors stop the build (exit code 2) and name the place, for example `sides[1].blocks[4].unit: 'u9' is not a unit id (u1, u2)`. They cover invalid JSON, a missing required field, a field of the wrong type (see Field types), a flag such as `head` that is not true or false, a `layout` value that is not a number or is out of range (such as a `line_pt` above 32), an unknown block type or unit, an empty `rows` list, table rows of unequal length, widths that don't add up to 1, a missing figure file, a side that doesn't start with a section, duplicate unit ids, side labels that are the same apart from case, spacing or punctuation, and more sides than allowed.

Warnings let the build finish. A build's report prints the first two kinds ahead of every other warning, because they can drop exam rules:

- an unknown top-level key, such as `rule` for `rules`, which the build ignores; when its value holds exam rules (`paper`, `sides_allowed`, `mode` or `min_font_pt`), the warning says those exam rules are NOT applied;
- an unknown key in `rules`, such as `sides` for `sides_allowed`, so that exam rule is not applied; the warning names the four rules;
- em or en dashes and emoji anywhere: the text, the `title` and `doc_title`, side labels and subtitles, unit names, section `short` and `tag`, and figure `alt`;
- an unpaired mark, or a mark in a label, which prints as typed;
- a line break in the banner (`title`, side labels and subtitles, unit names, section `short`), which hides the text after it;
- a character EB Garamond lacks, which prints from a fallback font; the first 12 are named one by one and the rest are counted, so a sheet in a script EB Garamond does not cover gets a short report;
- an unknown key in `layout`, such as `body_size`, which the build ignores; the warning names the four keys it takes;
- a missing `source`, and fewer sides than allowed;
- a word too wide for its column or cell, and a crowded banner;
- a figure label below the size floor, and a figure taller than a column can hold.
