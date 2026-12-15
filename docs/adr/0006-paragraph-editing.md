# ADR-0006: How paragraphs are edited and text is replaced

Status: **accepted** · 2026-12-10 · Evidence: `tests/integration/test_text_flow.py`

## Decision
A PDF contains placed letters, no paragraphs. The app reads the page's drawing commands, works out
where every letter lies (`text_model.py`), and from that guesses lines, columns, alignment and line
breaks (`text_flow.py`). When a paragraph changes:

1. Lines whose text stays the same are not touched. The others are removed from the page content.
2. The new lines are drawn at the same place in the drawing order, with the original fonts, sizes,
   colours and spacing.
3. The result is checked: every other letter and every pixel outside the block must be unchanged, the new
   letters must be visible and lie on plain ground. Otherwise nothing is changed.

Replacing a hit first tries the smallest change, within its line, then the whole paragraph. Longer text
goes straight to the paragraph. What fails is listed with its reason.

## Missing characters
Files usually contain only the letters they use. With the user's consent, the app adds the missing
ones: from the same typeface if Windows has it and its licence permits embedding, otherwise from the
bundled lookalike. The size never shrinks silently.

## Emoji and signs
Word and "Microsoft Print to PDF" write a colour emoji as one glyph per colour, all called spaces. The app compares
their outlines with the emoji font of Windows. An emoji it does not know makes the edit refuse; it is never dropped.
Emoji, arrows and currency signs the font lacks are drawn as glyphs of a Type 3 font (`symbols.py`) without asking,
because they belong to no typeface. They stay searchable, editable text. Flags and families are not supported:
the Windows font has no single glyph for them.

## Formatting (2026-12-15)
The editor offers only what the fonts of the file allow, right above the text:
- **Size** for the whole block: every style is scaled, and the line distance with it.
- **Colour** for a part or the whole: the new fill is written as an RGB colour.
- **Bold and italic**: only if the page already has that font in the needed style. It is used
  in the size of the block. Otherwise the button is off and points to «Frei umschreiben».
  A lookalike font would be a different typeface; that is what «Frei umschreiben» is for.

The proof after the change still compares every new glyph with the old ones. It accepts
exactly the sizes and colours that were asked for, nothing else.

## Alternatives
| Alternative | Why not |
|---|---|
| Cover the old text and write over it | Old text stays in the file; forbidden by the PRD |
| MuPDF redaction plus `insert_htmlbox` | Loses font, kerning and drawing order |
| Remember our own paragraph structure | Works only for files made here |
