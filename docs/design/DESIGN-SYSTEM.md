# PDF Studio — Proposed design tokens and components

These are implementation starting values inferred from the concepts, not measured pixel specifications. Use logical Qt pixels with high-DPI scaling.

| Token | Light | Dark (proposed) |
|---|---|---|
| App background | #F5F7FA | #171B22 |
| Panel | #FFFFFF | #222832 |
| Canvas surround | #E4E9F0 | #303641 |
| Text | #172337 | #EDF1F7 |
| Secondary text | #526174 | #B0BDCD |
| Border | #D5DDE8 | #465264 |
| Accent | #0866D9 | #75B4FF |
| Selection | #DCEBFF | #243E61 |
| Success | #167A42 | #74D99D |
| Warning | #9B5800 | #FFC36B |
| Error | #B42318 | #FF9690 |

Keep PDF page colours unchanged in dark mode by default. Validate actual foreground/background contrast (WCAG AA target). Font: Segoe UI, fallback system sans-serif; body 13–14 px, panel heading 15–16 px, dashboard heading 26–30 px. Spacing 4/8/12/16/24/32; radius 4–8; icons 16/20/24; normal control height 32–36. Toolbar actions may be taller. Avoid decorative gradients except optional home branding.

Shared components: window/tab bar, navigation rail, compact contextual ribbon, command palette, tool button, split button, dropdown, numeric input, font picker, colour picker, checkbox, radio, switch, slider, search box, tooltip, menu, dialog, toast, progress bar, empty state, page thumbnail, page grid, selection frame/handles, floating formatting toolbar, property inspector, layer tree, status bar, confidence indicator, diff marker. Define default/hover/pressed/focused/selected/disabled/loading/error states where applicable. Reuse Qt actions and theme tokens. Provide visible focus, accessible labels, keyboard shortcuts and non-colour status cues. No extra paid icon or widget dependencies; verify licenses for any bundled assets.
