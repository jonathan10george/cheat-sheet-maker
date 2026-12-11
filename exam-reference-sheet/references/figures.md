# Figures

A figure costs 8 to 15 lines of a column, so it has to earn its space. Use one when the exam asks the student to read, match or label a picture, or when a process is far quicker to see than to read. If the exam bans printed diagrams, put no figures on a typed sheet.

## Geometry

- Draw SVG with a `viewBox` exactly one column wide; `build_sheet.py --capacity` prints the width (187.2 on Letter, 181.6 on A4). Then one unit is one point on paper, and font sizes mean what they say. The builder reads the size from the root `<svg>` element only: its `viewBox`, or else its `width` and `height`, in single or double quotes.
- The height is up to you; most figures are 80 to 140 units tall. A column holds a figure a little shorter than itself, because LibreOffice sets a figure slightly below the top. A figure taller than a column can hold cannot fit at that width: the build warns and gives the largest `width` that fits, or redraw it shorter. On a one-column card the side's first section bar stays above the figure, so a long title that wraps leaves less room, and the build counts its lines, a line break typed in the title or its tag included.
- `"width": 0.5` on the block places a figure at half the column width and halves everything in it, labels included. Check that the labels still meet the floor.
- Leave 2 to 3 units of margin so strokes at the edges are not cut.

## Text

- Use `font-family="Liberation Sans, Arial, Helvetica, sans-serif"`. Liberation Sans is bundled with the skill, so labels render the same everywhere.
- Labels at 6 to 7 units and a bold title line at 7. Never below 5.5, and never below the exam's `min_font_pt`; the build warns when an SVG label prints under the floor.
- Put labels beside line ends or in clear space, not on top of curves, and keep text horizontal.

## Lines and color

- Axes 0.6 to 0.8 units wide, curves 1.2 to 1.5, guides 0.6 and dashed.
- Use the course's colors when its slides have a convention; until the student confirms course files may be shared, ask them what it is. Otherwise: red #C62828 for the result that matters, blue #2F6FD0 for the main curve, gray #8A8A8A for "before" or reference, and near-black #1A1A1A for axes and text.
- For arrowheads, a `<marker>` with `markerUnits="userSpaceOnUse"` keeps them the same size in every renderer.

## Make it look like the course

Match the slide's orientation, axes, symbols and colors, so the student recognizes the picture in the exam instead of decoding a new one. If the course draws the supply curve in blue, so does the sheet. Until the student confirms course files may be shared (SKILL.md step 1), don't ask for the slide: ask them how the course draws it, and have the student check the figure against the slide.

## Supported SVG

Shapes, paths, `text` and `tspan`, markers, dash arrays, opacity and fills. Avoid filters, `foreignObject`, `<style>` sheets with classes, embedded fonts and external images; renderers disagree about them.

## How it is rendered

The builder turns each SVG into a PNG at 576 dpi, trying cairosvg, rsvg-convert, Inkscape, headless Chrome and then LibreOffice; on a Mac, headless Chrome goes first, since cairo there cannot find the label font. It caches the PNG in `figures/` inside the output folder, under a hash of the SVG's bytes and the pixel width, so an edited SVG is drawn again, one SVG used at two widths prints right at both, and two figures with the same file name in different folders are fine. The report's FIGURES line names each figure by its `src` as written in the content file and says which renderer drew it, or `cached` when an earlier build already did. LibreOffice is a weak last resort that can change fonts and symbols, so look at the preview; if it went wrong, draw that figure with matplotlib instead.

## matplotlib instead

```python
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLUMN_IN = 187.2 / 72                       # the column width from --capacity, in inches
plt.rcParams.update({"font.family": "sans-serif", "font.size": 6.5, "axes.linewidth": 0.6})
fig, ax = plt.subplots(figsize=(COLUMN_IN, COLUMN_IN * 0.55), layout="constrained")
# ... draw ...
fig.savefig("figures/shift.png", dpi=576)    # not bbox_inches="tight", which changes the size
```

With the figure exactly one column wide, matplotlib's point sizes are the printed sizes.

## Pictures from elsewhere

Use a course figure only once the student confirms course files may be shared (SKILL.md step 1), and only if the exam allows printed diagrams. A photo of the student's own drawing needs only the diagram rule. Set `alt` on every figure: it appears in the sources file and in the .docx for screen readers.
