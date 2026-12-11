# The weak-spot ledger

The ledger decides what goes on the sheet and how much room each topic gets. It is a plain Markdown file, `weak-spots.md`, that the student keeps. Write it before drafting any content.

## Template

```markdown
# [Course] [exam]: weak spots

Exam: [date and time], [format: multiple choice, free response, calculator].
Sheet rules: [paper], [sides], [typed or handwritten], [minimum font], [banned material].
Graded so far: [for example, midterm 40/55]. Goal: [for example, about 47/55 on the final].
In their words: [the main weakness as the student put it].

## Points lost on graded work
- [Topic] (-[points], [the graded item, such as graded quiz 3]): [what they did] → [the rule that earns the points]. Source: [slide or page].

## Confusions from study chats
- [Topic] (came up [n] times, chats [3] and [7]): [what they asked or answered, briefly] → [the fix in one line].

## Flagged by the student
- [Topic]: [why: "?" in the margin, "I never get these", skipped on the practice exam].

## Not yet tested
- [Topic] (on the exam, no graded or chat evidence yet): [its key rules and formulas]. Source: [slide or page].

## Solid
- [Topic] ([the evidence that they know it: full marks on graded work, the dossier's SOLID list, or their own word]): one line if space is left, or off the sheet.

## Ranking
1. [Topic]: [evidence], [budget in lines]
2. ...
```

The statistics ledger this skill was built from opened with the student's own words, "recognizing the type of question, then knowing the sentence template to answer it", and listed every lost point as "what they did → the rule". That one line of self-diagnosis shaped the whole sheet: side 1 became "spot the question, fill the template".

## Reading graded work

- Go question by question through each graded exam, quiz or problem set, once the student confirms graded work may be shared (SKILL.md step 1); until then, don't ask for it, and work from what they tell you, in their own words, about the points they lost. For every lost point, name the topic and write the rule that would have earned it, in the course's words. Write the rule, never the question, and cite the graded item (graded quiz 3), never a question number: the sheet must not reproduce or point to exam questions.
- Tell slips from gaps. A slip (a sign error, a misread axis) gets a short trap. A gap (didn't know how to start) gets a method or a sentence template.
- Read the grader's comments and partial credit (until graded work may be shared, ask the student what they say). "Missing units" or "not in context" points to a template rule that will cost points again.
- Look across exams: the same rule missed twice outranks two different single misses.
- List every topic the exam covers that no graded work or chat has touched yet. No evidence is not proof the student knows it, so these go under "Not yet tested" with their key rules and formulas.

## Reading study chats

- `chat_export.py` lists two kinds of confusion signal: places where the student said they were stuck, asked for a difference or asked again, and places where the assistant opened its reply by correcting them. Open each in context before trusting it; some are false alarms.
- Count recurrences across chats. Asking about odds versus probability in three chats is stronger evidence than asking once.
- The student's own wrong answers make the best traps. Quote them briefly in the ledger so the trap targets the exact confusion.
- From a dossier (`dossier-prompt.md`): section 3 feeds confusions and lost points, 4 traps, 5 methods, 6 solid topics, and 8 breaks ties in the ranking. It is another assistant's summary, so check its facts against the course files, or, until the student confirms they may be shared, have the student check them against their notes.

## From rank to space

| Evidence | Treatment | Rough budget on a Letter side |
|---|---|---|
| Points lost on graded work | traps with the rule, plus a method, template or figure | 6 to 15 lines |
| Asked about more than once | a trap or decision rows | 4 to 8 lines |
| Flagged by the student | a method or rows | 3 to 6 lines |
| Asked once | a fact item | 1 to 3 lines |
| Not yet tested | its key rules and formulas | 1 to 3 lines |
| Solid | one line, or off the sheet | 0 to 1 line |

"Asked once" and "Not yet tested" share a rank: an untested topic never ranks below one asked about once. Scale the budgets to the capacity from `build_sheet.py --capacity`. On an index card, solid topics get no line unless space is left, and the other budgets shrink; but never drop the key formulas of a topic not marked solid, because a missing formula can cost a whole question.

## Keep it with the student

The ledger is personal: their grades and their own words. Keep it in the files you give them and nowhere else. Suggest they bring it back for the next exam, since a weak spot from a midterm often returns on the final.
