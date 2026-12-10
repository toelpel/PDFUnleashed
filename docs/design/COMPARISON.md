# Implementation against the mockups

Real Windows 11 captures: `screenshots/` (made by `spikes/screenshots.py`, 150 % scaling).
References: `mockups/01`, `02` and `05`.

## Matches
Command bar with icon above label, accent-tinted active tool, document tabs, thumbnails on the left,
grey canvas around a white page, status bar with page navigation and zoom. Page grid with
multi-selection and an insertion line. Home with drop zone and recent files. Colours, spacing and
radii come only from `ui/theme.py`. Light and dark both complete.

## Deliberate differences
| Mockup | Implementation | Why |
|---|---|---|
| Custom title bar | Native Windows title bar | Snap layouts, accessibility, dark mode for free |
| Ribbon tabs (Start, Seiten, OCR, …) | Ordinary menu bar, one command bar | Full keyboard access; empty tabs would be placeholders |
| Icon rail on the left | Two tabs, Seiten and Lesezeichen | Comments, attachments and layers do not exist yet |
| Properties panel on the right | Omitted | Phase 2 |
| Quick actions, documents list in the organiser | Omitted | Repeats the commands already visible |
| Favourites, tools on Home | Omitted | Not in the PRD, or later phases |
| Merge, split, extract | Omitted | Phase 2 (P03) |
| Print, annotate | Omitted | Phase 2; nothing non-functional is shown |
| Coloured icons, varying logos | Single-colour Lucide set | The mockups disagree with each other |
| "Größe" | "Grösse" | de-CH |

## Found by looking at screenshots, then fixed
Scroll bar at fit-width; outline on the inactive tab; double tint where selected lines overlap;
clipped labels and an invisible overflow button in narrow windows; clipped slider handle;
edge-to-edge error bar; disabled tool looking active; accent on selection below WCAG AA (4.44:1).
Phase 1: error message after closing a tab; overlapping status bar in narrow windows; off-centre
thumbnails; broken arrows on dialog fields; search highlight dimming the text.

## Token changes against DESIGN-SYSTEM.md
Added `border_control` (3:1 outlines for inputs) and hover, pressed, disabled and message colours.
Active-tool text uses the darker accent. Contrast is enforced by `tests/unit/test_theme.py`.

## Checks
| Check | Result |
|---|---|
| Scaling 150 % | PASS (viewed) |
| Scaling 100 %, 200 % | PASS in Phase 0; new Phase 1 screens NOT RUN |
| Minimum window 640 × 480 | PASS |
| Light, dark | PASS |
| Accessible names, focus ring, unique shortcuts | PASS (automated) |
| Screen reader (Narrator), real monitor change between scalings | NOT RUN |
| Usability test by both users | NOT RUN |
