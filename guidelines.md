# Guidelines — Fast Read-Along

Read the document aloud in order. One pass, minimal analysis, no re-checking.
Aim for about 120 words per page and one or two cues per page. The whole job
should take about two minutes. The pair is `name.pdf` and `name.txt`; open it
with `pdf_reader name .`.

## Canonical syntax

Use only this syntax:

```text
[00:00] [page 1] [text: "exact phrase"] Narration begins.
[00:25] Page 1 is inherited when [page N] is omitted.
[00:50] [page 2] [rect: 15 20 85 55] Narration for a figure or table.
[01:15] [page 3] Narration with no highlight target.
[01:40] [page 4] [tag: "Results"] First cue of a major section.
```

- `[MM:SS]` starts every cue. The first cue is `[00:00]`; times never decrease.
- `[page N]` appears on the first cue and whenever the page changes. A cue
  refers to exactly one page. Omit it on later cues to inherit the page.
- `[text: "phrase"]` is optional. Copy two to six exact words from that page.
  Case and extra spaces are ignored. Do not span a line-break hyphen.
- `[rect: left top right bottom]` is optional. Use whole-number percentages
  from 0 to 100, measured from the top-left of the displayed page. Include the
  caption for a figure and the caption plus every row for a table. Fractions
  from 0 to 1 still work, but percentages are faster to write.
- `[tag: "Name"]` is optional and appears only on the first cue of a major
  section.
- Put directives on the cue's first line, before the narration. Do not use any
  other directives, Markdown, SSML, parenthetical asides, percent signs, or
  inline pause markers.
- A line without a timestamp continues the previous cue. A blank line adds a
  short paragraph pause.

## Narration

- Read-along, not commentary: quote or lightly paraphrase the document's own
  sentences in the author's order.
- Add one short signpost per section, then let the text speak. Do not critique,
  re-derive, or add field background.
- Explain a figure or table in one sentence: what it shows and what the author
  uses it to establish.
- Define acronyms at first spoken use.
- Skip references, appendices, acknowledgments, funding, and other boilerplate.
- Keep sentences speakable: no citation brackets, URLs, equations read symbol
  by symbol, ampersands, or abbreviations such as e.g. or i.e.

## Fast workflow

1. Extract the text once with `pdftotext -layout paper.pdf -`. Do not render
   pages or crop images.
2. Skim only the headings and topic sentences. Write cues in document order,
   one or two per page: one per paragraph, figure, or table.
3. Estimate a rectangle from the page layout when the visual is obvious;
   include its caption. If you cannot tell, omit the target.
4. Time each cue at about 2.6 words per second, plus a one-second gap, and
   round to the nearest second.
5. Save `<pdf-stem>.txt` beside the PDF and stop. Do not verify targets,
   re-read pages, or make a second pass; the player repairs missing targets.

## Final check

- First cue is `[00:00]` and names a page.
- Pages never go backwards; each cue stays on one page.
- Percent rectangles are ordered and include captions.
- Plain UTF-8 text with no Markdown, parentheses, percent signs, or `&`.
