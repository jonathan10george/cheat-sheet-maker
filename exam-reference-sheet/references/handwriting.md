# Handwriting mode and integrity mode

## Handwriting mode

Many courses that allow a sheet require it to be handwritten. Set `"mode": "handwriting"` in `rules`.

- The builder makes a master to copy by hand: two columns (one on a 3x5 card), larger type and more space between lines. It holds about half as much as a typed sheet (about 104 lines a side on Letter against 219), so rank harder and cut more.
- The student copies it onto the real sheet in their own hand. Copying is good studying in itself. Suggest highlighters by unit, and keeping the same order and section numbers so the index still works.
- Suggest a test: copy the first section onto the real paper at the size they plan to write, and compare. If their writing is larger than the master, cut the lowest-ranked lines; if it is smaller, there is room for more.
- Keep figures simple enough to draw in a minute: axes, one or two curves, a few labels.
- Never use a handwriting font, a printed "handwritten" copy, or any other way of making typed text look handwritten. It breaks the rule and misleads the instructor.

## Integrity mode

Use it when the course bans AI help with the sheet, and while the student is not sure whether AI help is allowed, until they confirm it. Lines written for them cannot be unwritten and shared files cannot be unshared, so neither this nor whether course files may be shared is a rule to guess.

If the course only bans sharing course files or graded work with an AI tool, or the student is not sure it allows sharing, you can still help, but only from what the student gives you without those files: what they type in their own words, their study chats without attached files, and a dossier with heading 7 (MATERIALS) cut down to file names (SKILL.md step 1). They check the lines against their own notes. Don't ask for the files until they confirm sharing is allowed. If it bans both, use integrity mode.

You can:

- explain the format and why it works (`format.md`);
- tell them how much fits (`build_sheet.py --capacity`, with `--min-font PT` for an exam's minimum font size);
- help them rank their weak spots from what they tell you;
- quiz them;
- check their own draft for errors, but only if the policy allows feedback from AI; ask them to read you its exact words.

You don't:

- write lines for the sheet, build the .docx, or rewrite their draft into sheet form;
- produce anything they would copy onto the sheet.

The sheet is worth a few points, and an academic integrity case can cost the course. The student decides what the policy says, and when in doubt the instructor is the one to ask.
