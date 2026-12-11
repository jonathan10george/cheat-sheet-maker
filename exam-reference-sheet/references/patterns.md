# Patterns that work

These come from the sheets this skill was built from, a biology lab final and a statistics final. Each solves a problem students have in the exam room.

## Question router

The first section on side 1, tagged "read first": a table that maps what a question shows to the kind of question and the section that answers it.

```json
{"type": "section", "title": "Spot the question type", "short": "Spot the type", "tag": "read first", "unit": "u0"},
{"type": "table", "widths": [0.55, 0.45], "unit": "u0", "source": "Course outline; graded midterm",
 "rows": [["The question shows…", "It’s… → go to"],
          ["`linear_reg`, “interpret”", "Linear → 2"],
          ["`logistic_reg`, odds", "Logistic → 3"],
          ["CI, bootstrap", "CI → 4"],
          ["randomized, confounder", "Causal → 5"]]}
```

It turns "I don't know what kind of question this is" into a lookup. That was the statistics student's main weakness.

## Sentence templates

For "interpret" questions, give the exact sentence the course rewards, with [brackets] for the blanks and the graded words in bold:

```json
{"type": "item", "label": "Slope, one x", "source": "Lecture 6, slide 12",
 "text": "“For each additional [unit of x], the model predicts [y] to be **[b1] [units] higher, on average**.”"}
```

## Decision rows

"What you see → the answer", one line each, for "which one?" questions such as which test, which technique or which picture:

```json
{"type": "rows", "source": "Lecture 7, slides 3 to 6",
 "rows": ["`y ~ x + z`, z binary → **parallel lines**", "`y ~ x * z` → **different slopes**",
          "two numerical predictors → **a plane**"]}
```

Glue the answer with no-break spaces (`\u00a0` in JSON) if it must not wrap.

## Traps

The label names the mistake in a few words; the text gives the rule. Use `!!red!!` for the wrong move:

```json
{"type": "item", "kind": "trap", "label": "Not probability", "source": "Lecture 9, slide 15; graded midterm",
 "text": "b1 is a change in **log-odds**. !!Never “probability rises by b1”!!."}
```

Write traps from the ledger: the student's actual mistake, not a generic one.

## Methods

Numbered steps of a few words each, with `"kind": "method"` and `"keep_lines": true` so the steps don't split across columns:

```json
{"type": "item", "kind": "method", "keep_lines": true, "label": "New equilibrium", "source": "Lecture 3, slide 20",
 "text": "1 which curve moves? 2 which way? 3 read the new **P** and **Q** where they cross."}
```

## Comparison tables

Two or three similar ideas side by side, one row per property. In a three-column table each cell holds about 14 characters per line, so keep cells short and use `widths` to give the first column room.

## Boxes

One per section at most: the rule that governs everything in it, such as "Every interpretation: context + units, ‘predicted … on average’".

## Glued formulas

In JSON, write a no-break space as `\u00a0` and a word joiner as `\u2060`: `"e^(b0\u00a0+\u00a0b1x)"` and `"P(Z\u00a0=\u00a01\u00a0|\u2060\u00a0X)"`. No-break spaces keep a formula on one line, and the word joiner after `|` stops LibreOffice from breaking there. The build warns if a glued piece is too wide for its column.

## Column breaks and keep-together

Let the text flow first. Add `colbreak` or `keep_lines` only to fix a bad split you can see in the preview, because each one can leave a gap at the bottom of a column, which the verdict reports.

## Exam habits

A gray unit with `"legend": false` for rules that apply everywhere: find the question type first, always give units and context, check the sign. Two to four lines.

## Research papers

Last on the sheet: the story in two lines (question, approach, finding), which figure answers which question, and how to sort claims (supported, not supported, not tested).

## What to leave off

Definitions the student already knows, long explanations, copied slide text, worked solutions if the exam bans them, figures if it bans printed diagrams, generic or unsourced filler, and anything taken from an exam or quiz question.
