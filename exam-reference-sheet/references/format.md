# The sheet format

What the builder makes and why each part is there. The builder enforces the layout; the content rules at the end are yours to follow.

## Page

- Letter or A4 portrait, or a landscape index card (the table in SKILL.md lists the presets). Printed at actual size. Any other allowed size gets the largest preset that fits inside it and prints on the student's paper, never a larger one (legal takes `letter`; see SKILL.md step 1).
- Letter: 0.2 in margins and three columns 2.6 in wide with a 0.15 in gap.
- Text: EB Garamond 9.5 pt on an exact 10 pt line (smaller on cards, larger in handwriting mode). Code and sequences use Courier New, or Liberation Mono where Courier is missing, 1.5 pt smaller. A few math symbols EB Garamond lacks (such as ∪ ∈ ⊂ ≡ ⇔) print from a fallback font, and the build warns about them.
- One side per page. Side 1 usually holds the first half of the course and side 2 the second, with a research paper last if the exam covers one.
- Target: exactly the allowed number of sides, each ending within about one line of the bottom of its last column.

## Banner

Every side starts with a banner.

- **Title bar** (navy #1E2A44): the exam title in white, the side label in gold (#FFD966), then the subtitle in smaller white type, usually the lessons the side covers. Legend chips sit at the right, one per unit whose `legend` is true; 4x6 and 3x5 cards leave the legend out.
- **Index strip** (light gray, Letter and A4 only): for each column, the sections that start in it, as a number chip in the unit's ink and the short name on the unit's pastel. The builder measures a first build and fills the index on a second pass, so it always matches the page. A crowded cell shrinks its chips down to 5.5 pt; past that, the build asks for shorter `short` names.

## Color shows where a line came from

Each unit gets one pastel fill and one dark ink, used for its section bars, index chips and legend chip, so a glance tells the student which part of the course a fact belongs to.

| `color` | Fill | Ink | Typical use |
|---|---|---|---|
| `yellow` | #FFEF9A | #6B5500 | first exam unit |
| `green` | #C9EDC4 | #1D5E20 | second unit |
| `blue` | #C8DFFB | #174A8C | third unit |
| `orange` | #FFD7B0 | #8A4300 | lab |
| `purple` | #E2D2F8 | #4B2A86 | research paper |
| `teal` | #C4ECEA | #0E5E5A | another unit |
| `gray` | #E4E4E4 | #333333 | exam habits, kept out of the legend |

Match units to how the exam is built: by midterm, by chapter group or by lecture block. Five or six units is plenty; past that, the colors stop meaning anything.

## Building blocks

- **Section:** a full-width bar in the unit's pastel with a white number on a dark-ink chip, the title in bold capitals and a lesson tag at the right ("L21 22", "slides 9 to 11"). The capitals work on runs of letters, digits and apostrophes, and notation such as pH, mRNA, HbA1c and McNemar’s keeps its case. A space, hyphen, slash or any other character ends a run, so β-galactosidase prints β-GALACTOSIDASE; `content-schema.md` has the full rule. `"caps": false` keeps the whole title as written. A bar never sits alone at the bottom of a column: it always stays with its first line.
- **Item:** a bold label and a colon, then the rule in one to three lines, with a hanging indent. The label prints exactly as typed. Three kinds:
  - `fact` (black label): what is true.
  - `trap` (dark red label on a pink highlight): the mistake the exam is built to catch, and the rule that avoids it.
  - `method` (blue label): how to work a type of problem, as short numbered steps.
- **Rows:** one-line rows, "what you see → the answer", for "which one?" questions.
- **Table:** a small grid with a header row, for side-by-side comparisons.
- **Box:** a gray boxed paragraph for the one rule that governs a section.
- **Text:** a plain paragraph, for anything that is not a labeled rule.
- **Figure:** a column-wide diagram drawn to look like the course's slides (`figures.md`).
- **Column break:** starts the next column; two in a row leave an empty column.

Inline marks, in text, rows and table cells: `**bold**` for the words that carry the answer, `!!red!!` for a warning inside a line, backticks for code and sequences, and `[[chip]]` for a small white-on-color tag.

## What goes on the sheet

1. **Exam rules first.** Size, sides, typed or handwritten, minimum font size, banned material. The sheet obeys them exactly.
2. **Course order.** Number sections in the order the course taught them, so the index works like a table of contents.
3. **Space follows weakness.** The most room, and trap formatting, go to topics missed on graded work, topics asked about more than once and topics the student flagged. Topics the exam covers with no evidence yet keep their key rules and formulas. Topics they know get one line, or none on a card unless space is left.
4. **The course's own words.** Use its terms, symbols, numbers and conventions, even where a textbook differs.
5. **Concrete beats general.** Names, numbers, directions and "X → Y" outcomes.
6. **Checked against sources.** Every line has a source and is checked against it before it goes on, including lines added while fitting; until the student confirms course files may be shared, the student does that check against their own notes (SKILL.md step 1). A source names the graded item (graded quiz 3), never a question number.
7. **No exam questions.** Never copy or point to past exam or quiz questions. State the rule each one tests.
8. **Plain words.** No em or en dashes, no emoji, no filler that reads as AI. Curly quotes and apostrophes in sheet text; a straight ' is fine as a prime, as in f'(x); keep straight quotes inside backtick code.
9. **The student's cuts are final.** Anything they don't need comes off, and the space goes to their weakest topics.
10. **Paper last.** If the exam covers a research paper, its essentials go at the end: the story, which figure answers which question, and how to judge claims.

## The fit loop

The builder writes the .docx, converts it to PDF with LibreOffice, measures where every column ends and where each section landed, then rebuilds with the index filled in. It reports the free lines in each column and a verdict per side: FULL, fits with N free lines at the end, or OVER by about N lines. Cut, shorten or move content until each side is FULL, never shrinking the type to make room. If everything worth adding is already on and space is left, leave it, enlarge the figures or raise the type a little; never pad with generic or unsourced lines.
