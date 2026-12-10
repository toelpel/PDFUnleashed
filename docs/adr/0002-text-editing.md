# ADR-0002: How existing text is edited

Status: **accepted** · 2026-12-10 · Evidence: `spikes/edit_gate.py`

## Decision
Edit text by **rewriting only the string operand of the original text-showing operator** in the
page's content stream (strategy B). Do not use redact-and-reinsert (strategy A, the PRD 6.5 prototype).

## Measured (28 everyday edits, 13 that must be refused; list fixed before the first run)
| | A: redact + reinsert | B: operand rewrite |
|---|---|---|
| Safe edits | 5 / 28 | **27 / 28** |
| Dangerous edits refused | 13 / 13 | **13 / 13** |
| Silent damage | 0 (verifier refuses it) | **0** |

A is a minimal prototype, so 5 is not its ceiling. Its weaknesses are structural, though: PyMuPDF
reports CMYK as RGB, so colours get converted; text always lands on top, losing z-order, clipping
and layers; the font must be re-embedded; and `apply_redactions` also executes every redaction
mark already in the user's file. B leaves all of that alone because it never touches it.

## Safety: every edit is proven or refused
Runs on a copy, is saved and reopened, then must satisfy all of:
1. Every other PDF object is byte-identical.
2. Pages, links, annotations, form values, attachments, outline and images are unchanged.
3. Glyphs outside the edited line are identical; per-glyph style on the line is preserved.
4. No pixel changes outside the changed glyphs (144 dpi).
5. Every new glyph leaves ink (catches glyphs missing from subset fonts).
6. New text covers only its old area or plain background (catches collisions).

Regression tests damage files on purpose to prove the verifier notices. One such hole was found
and fixed in Phase 0: a bold run redrawn as regular initially passed.

## Limits (refused with a reason, never approximated)
Text in form XObjects, Type 3 fonts, right-to-left and vertical text, fonts without Unicode mapping,
characters the embedded font lacks, signed, encrypted or repaired files, multi-line replacements.
Subset fonts make the missing-character case **common**: in Edge-generated PDFs 5 of 10 edits
were refused. Phase 2 needs an explicit, previewed font substitution.
