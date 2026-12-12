# cheat-sheet-maker

**Tired of AI slop notes?** Next time you have to make a one-page cheat sheet, try this Claude skill. It reads your AI study chats (even ones from ChatGPT, Gemini and other AIs) along with your lecture slides and past tests, finds your weak spots, and builds the whole sheet **in one shot**: fitted to the exact space, with your weakest topics given the most room and every line tagged with its source. And it's cheap: about $2.40 a sheet ([details](#how-much-usage-it-takes)).

<p>
<a href="examples/bio-final/bio-final.pdf"><img src="examples/bio-final/bio-final-side1.png" width="32%" alt="Bio final reference sheet, side 1"></a>
<a href="examples/stats-final/stats-final.pdf"><img src="examples/stats-final/stats-final-side2.png" width="32%" alt="Stats final reference sheet, side 2"></a>
<a href="examples/math-final/math-final.pdf"><img src="examples/math-final/math-final-side1.png" width="32%" alt="Math final reference sheet, side 1"></a>
</p>

*Three real sheets made with this skill: a Bio ### final, a Stats ### final and a Math ### final (click for the two-sided PDFs).*

## What fellow Duke students are saying

<p>
<img src="docs/first-review.png" width="340" alt="Text messages from a friend: What type of mad man are u. How'd u make this skill. Its a beast">
<img src="docs/second-review.png" width="130" alt="Text message: Patent this">
</p>

*From Duke students who tried it.*

## Quick start

1. **Get the skill.** [Download exam-reference-sheet.zip](https://github.com/jonathan10george/cheat-sheet-maker/releases/latest/download/exam-reference-sheet.zip) (always the newest version).
2. **Add it to Claude.** On claude.ai (Pro, Max, Team or Enterprise), go to Settings > Capabilities, turn on **Code execution and file creation**, then under Skills choose **Upload skill** and pick the zip.
3. **Ask in one message.** Attach your notes and say the rules, and it builds the whole sheet without stopping:

   > Make me a cheat sheet for my Econ 101 midterm. One letter page, both sides, typed, no minimum font. AI help is allowed and I can share my course files. I'm weakest on elasticity. My notes and graded quizzes are attached.

   Leave a rule out and it asks one short question first.

4. **Print it** at actual size (100%), two-sided. Want a change? Say what to cut or add and it rebuilds.

## What to give it

- **The exam rules:** how many pages, one side or both, typed or handwritten, any minimum font size.
- **Your material:** notes, and if your course allows sharing them with an AI tool, slides and graded exams or quizzes.
- **Your weak spots:** say what you keep getting wrong, or let it find them in your graded work and study chats (below).

It never copies exam questions, and if the sheet must be handwritten it makes a larger copy for you to write out.

## Optional: use your study chats

Your past study sessions show what confused you. Claude reads only the chats you pick.

**ChatGPT or Claude history**

1. Export it. In ChatGPT: Settings > Data controls > Export data. In Claude: Settings > Privacy > Export data. A download link arrives by email.
2. Unzip it and upload `conversations.json` to your sheet chat.
3. Tell Claude a few course words and when you started studying. It lists the matching chats, and you pick which to use.

**Any other AI (Gemini, Copilot, Perplexity and others)**

Paste this prompt at the end of each chat where you studied, then paste the reply into your sheet chat. Add your course files only if your course allows sharing them with an AI tool; until you confirm that, cut heading 7 (MATERIALS) down to the file names before you paste the reply.

```text
I'm making an exam reference sheet for my exam from this conversation. Go back through this ENTIRE chat, including any files or screenshots I shared, and write a study dossier. Report only what actually happened here. Do not teach anything new, and do not leave things out to keep it short. If a graded exam or quiz question came up, state the rule it tested; do not copy the question.

1. EXAM: the course, which exam, the date if I said it, what it covers, and any rules I mentioned (pages allowed, sides, typed or handwritten, formula sheet, calculator).
2. TOPICS COVERED: in course order, each topic with the key facts, numbers, formulas, definitions, steps and diagrams you explained.
3. WHERE I STRUGGLED: every time I got something wrong, asked about the same thing more than once, said I was confused, or needed it explained a second way. For each one give the topic, what I said or answered (quote me), the correct answer in one line, and how many times it came up.
4. TRAPS: wrong answers I chose or almost chose, and the one rule that tells the right answer from the wrong one.
5. METHODS: every procedure I practiced (how to solve, draw, read or calculate something), as short numbered steps.
6. SOLID: topics I clearly already knew, so they only need a one-line reminder.
7. MATERIALS: every file, screenshot or link I shared, and what was in it.
8. CONFIDENCE: each topic rated 1 to 5 for how well I seem to know it, with one line of evidence from this chat.

Use these eight numbered headings, plain text, no tables, and no summary at the end.
```

## How much usage it takes

Measured on one real one-shot run: one US Letter sheet, front and back, from about 13 KB of notes, with Claude Opus 5.5. It took about 7 minutes and 8 builds to fit, with no questions asked.

- **On claude.ai:** you need Pro or higher. One sheet is one normal working session. Building several sheets back to back can hit Pro's usage limit, so Max helps around finals.
- **With API credits** (Claude Code with an API key): that sheet cost about **$2.40** (3.2M tokens read, mostly cached, and 44K written). More material to read, such as slides, graded work and chats, costs more, so keep about **$5** of credit per sheet to be safe.

## Claude Code

Copy the `exam-reference-sheet` folder into `~/.claude/skills/`. Your computer also needs LibreOffice and `pip install pypdf`.

<details>
<summary><b>For developers</b></summary>

- `exam-reference-sheet/`: the skill (`SKILL.md`, `references/`, `scripts/`, fonts, a sample course).
- Build: `python3 exam-reference-sheet/scripts/build_sheet.py exam-reference-sheet/assets/examples/sample-course.json --out build`. Exit codes: 0 fits, 1 over, 2 content error, 3 LibreOffice or PDF problem, 4 figure problem, 5 bug.
- Read a chat export: `python3 exam-reference-sheet/scripts/chat_export.py conversations.json --list --grep "elasticity" --since 2026-11-01`, then `--ids 4,9 --out study-chats.md`.
- Tests: `cd tests && python3 -I -m unittest discover -s . -p 'test_*.py'` (full builds need LibreOffice and pypdf).
- Package: `python3 -I package_zip.py exam-reference-sheet dist`. Status and open items: `BUILD-STATUS.md`.

</details>

## License

The fonts (EB Garamond, Liberation Sans) are under the SIL Open Font License. The code has no license yet, so all rights are reserved.
