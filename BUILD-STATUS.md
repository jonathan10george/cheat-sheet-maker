# Claude skill build: status (Dec 10, 2026)

## Built
- `exam-reference-sheet/` is the skill. SKILL.md (workflow: rules first, sources and the sharing go-ahead, weak-spot ledger, capacity, content JSON, fact-check, build and fit, look, deliver and quiz), 8 references, a content template, and a sample course (Econ, with an SVG figure). Fonts: EB Garamond and Liberation Sans, both OFL, with license files.
- `scripts/build_sheet.py`: two-pass build (pass 2 fills the banner index), fit report, a verdict per side, sources table, previews. Flags: `--out`, `--name`, `--no-previews`, `--capacity PAPER`, `--mode`, `--min-font PT`. Exit codes: 0 fits, 1 a side runs over, 2 content or command-line error, 3 LibreOffice or PDF problem (the report still prints the capacity lines and flags any unmeasured PDF), 4 figure problem, 5 internal error (a bug).
- `scripts/sheet/`: presets (letter, a4, index-5x8, index-4x6, index-3x5, each with a handwriting master), content checks and warnings, a .docx writer with embedded fonts, the LibreOffice wrapper (claude.ai's docx helper when present, else soffice; one profile per process, so builds can run at once), PDF measuring and section-bar matching, banner sizing from TrueType metrics, wrap and figure-label checks, SVG renderers, previews.
- `scripts/chat_export.py` with `scripts/chats/` (text, loading, formats, signals, render, writing): reads ChatGPT and Claude exports (zip, folder or conversations.json). Flags: `--list`, `--ids`, `--grep`, `--since`, `--until`, `--user-only`, `--attachments`, `--max-chars`, `--out`. Lists the student's confusion signals and writes a capped Markdown file; attachment text waits for the sharing go-ahead.
- `package_zip.py`: builds `dist/exam-reference-sheet.zip` with the skill-creator's exclusions, and refuses an output folder inside the skill.
- Tests: `tests/` (unittest), 350 tests: test_chat_export 77, test_content_checks 76, test_fit_cli 63, test_docs 59, test_render 38, test_builder 30, test_package_zip 7. They pass on Python 3.12 (`.venv-test`, which has pypdf, cairosvg, fontTools and pillow), 3.9 (`/usr/bin/python3`) and 3.15 (Homebrew); on 3.9 and 3.15 21 tests that need those packages skip. Run: `cd tests && ../../.venv-test/bin/python -I -m unittest discover -s . -p 'test_*.py'` (one file: `-p 'test_docs.py'`).

## Fixed along the way
- LibreOffice lets trailing blanks overhang a right tab: the last legend chip lost its final letter. A word joiner (U+2060) now ends the legend line.
- A minimum font size above the preset now raises the line height and banner rows too (no clipping).
- A shared LibreOffice profile made concurrent builds fail; each process now gets its own.
- Three rounds of adversarial review (Dec 10). Every fix has a test, and each test was checked against deliberately broken code on all three Pythons:
  - Fit and sides: a section bar is matched by its number chip, so a body line such as "4.", "4th" or "4声" (or one typed with a leading blank) is never taken for a bar; titles that start with a circled number, have no Latin letters, or carry a tag are found; a line break in a title or tag and a tag printed at the exam's minimum size are counted when naming a figure width.
  - Exam rules: a misspelled rule or top-level key (`rule` for `rules`) warns that the rule is NOT applied, and those warnings print first; a line break in the banner warns that it hides text.
  - Robustness: huge numbers, and table widths that overflow, are content errors (exit 2), not crashes; SVGs with CDATA are accepted; an output folder inside the skill under another spelling is refused.
  - Chat export: a cut message keeps the student's own words before its files and never splits a note; an empty export says so; deep nesting on 3.15, unreadable folders and pipes give clear errors; more student-correction and assistant-concession phrasings are told apart.
  - Docs: every step that needs course files waits for the student's go-ahead to share them; the exit-3 report, the Mac renderer order, card legends, the one-column 3x5 handwriting master and the line-break rules are described as they behave.

## Install
- claude.ai (Pro, Max, Team or Enterprise): turn on code execution and file creation in Settings > Capabilities, then Skills > Upload skill > `exam-reference-sheet.zip` (from the GitHub Releases page, or `dist/` after packaging).
- Claude Code: copy the `exam-reference-sheet` folder into `~/.claude/skills/` (or a project's `.claude/skills/`). The machine needs LibreOffice and `pip install pypdf`; cairosvg is optional, for SVG figures (on a Mac, Chrome is used first when installed).
- Rebuild the zip after any change: `python3 -I package_zip.py exam-reference-sheet dist` (from this folder).

## Open
- Not yet run inside claude.ai's Linux sandbox (helper path, fontconfig, svp plugin), and whether that sandbox has pypdf and LibreOffice is unverified. A local Linux test in Docker would need image downloads, so ask first.
- Code license undecided (fonts are OFL). Ask before adding one.
- A `min_font_pt` given as a huge number is refused, but the message prints the whole number.
- Double-struck letters such as ℝ ℕ 𝔼 read back out of order from the PDF; bars whose titles use them are found by the fallback key.

## Tracking downloads

- GitHub counts every download of a release zip. The README links to `releases/latest/download/exam-reference-sheet.zip`, which always serves the newest release and is counted there.
- Never replace a zip with `gh release upload --clobber`: replacing it resets its count to 0. Ship each update as a new release instead: `gh release create v0.1.1 dist/exam-reference-sheet.zip --title v0.1.1 --notes "..."`.
- Total downloads across all releases: `gh api repos/jonathan10george/exam-reference-sheet/releases -q '[.[].assets[].download_count] | add'`
- Page views, unique visitors, clones and referring sites (last 14 days, owner only): the repo's Insights > Traffic page, or `gh api repos/jonathan10george/exam-reference-sheet/traffic/views`.

## Commits

- Commit as jonathan10george with no co-author lines, so the repo lists one contributor.
