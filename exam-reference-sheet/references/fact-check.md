# Fact-check

Every line is checked against the course's own materials before the sheet is built. Until the student confirms course files may be shared with an AI tool (SKILL.md step 1), never ask for them: the student does every check below that needs them, using their own notes, and each row's result comes from their answer. You still recompute every worked example and do steps 5 and 6 yourself. The student will trust the sheet in the exam, so one wrong sign can cost more points than the line could earn.

## Steps

1. **Trace each block to its source.** Open the lecture, slide, page or answer key named in `source` and find the claim. A claim you cannot find in the student's materials gets a better source, or it comes off. When course files may not be shared, or that is not yet confirmed, the student does this step against their own notes; don't ask for the files.
2. **Check the details.** Numbers, signs, directions ("increases", "shifts left"), units, inequalities, which variable goes where, the order of steps and each formula's exact form. Recompute any worked example.
3. **Check the course's conventions.** Notation (b0 or β0, hats), definitions, rounding, counting conventions and required wording (for example "on average" or "discernible"). The course's version goes on the sheet even when a textbook differs; tell the student about each difference.
4. **Check figures against the slides.** Axes, orientation, labels, colors and arrow directions should match, so the student recognizes them at once. When course files may not be shared, or that is not yet confirmed, the student does this step against their own notes.
5. **Check the exam-content rule.** No line copies or points to an exam or quiz question, and no source names a question number; it names the graded item (graded quiz 3).
6. **Check the traps against the ledger.** Each trap should fix the student's actual mistake, not a nearby one.
7. **Check what the fit loop changes.** Every line added or reworded while fitting goes through steps 1 to 6 before the next build, and every new worked example is recomputed. Fitting happens late and fast, which is when a wrong number slips in.

## Record

Write `fact-check.md` next to the content file:

```markdown
| Side | Section | Line | Source | Result | Note |
|---|---|---|---|---|---|
| 1 | 3 Logistic | Odds factor | Lecture 9, slide 14 | confirmed | |
| 1 | 3 Logistic | False negative rate | Lecture 10, slide 6 | fixed | denominator was TN + FP |
| 2 | 7 Causal | Matching | none found | cut | not covered in the course |
| 2 | 9 Respiration | 32 ATP | Lecture 18, slide 3 | course differs | textbook gives 30 to 32 |
```

Results: `confirmed`; `fixed` (say what changed); `cut`; `course differs` (kept, and the student is told); `not in sources` (cut, or kept only if the student confirms it).

Lines added or reworded while fitting get rows too, so the table always matches the final sheet. In the delivery note, take the counts from the final table: how many lines were fixed or cut, every `course differs` line, and any `not in sources` line kept for the student to confirm.

## Large sheets

A full Letter sheet has 150 to 300 lines, so check section by section. If you can run subagents, give each one a few sections, the course files (only once the student confirms they may be shared) and this procedure, then merge their tables, and read every `fixed`, `cut` and `course differs` row yourself.
