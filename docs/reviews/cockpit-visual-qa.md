# Cockpit visual QA log — 2027-01-02 (Factory 2.3.1)

Dataset: `docs/demo/generate.py` with `FACTORY_DEMO_DATA=/home/ubuntu/factory-qa-data` (non-`/tmp` so Overview shows runs without Include tests). Claude CLI intentionally absent → “Claude Code not found”.

Viewports: 390×844, 820×1180, 1180×820, 1440×900 × light/dark. Tool: Playwright Chromium headless.

Before shots: `/opt/cursor/artifacts/qa-before/`. After: `/opt/cursor/artifacts/qa-after/`. Selected copies under `docs/images/qa/`.

## Iteration 1 — baseline (pre-CSS polish, post-demo seed)

| Issue | Severity | Notes |
|---|---|---|
| Phone routines table header wraps “Stat us” | bug | Fixed table-layout + narrow columns |
| Phone Actions buttons overlap “Last” timestamps | bug | Fixed: card layout under 720px |
| Signal / routine buttons `min-height: 36px` | inconsistency | Below 44px tap target |
| Production line CSS `repeat(6)` / `16.66%` after Ship | bug | Fixed earlier in safe-fix pass (`--nodes`) |
| `COLS` fallback omitted Shipping | bug | Cards in shipping column dropped if API columns missing |
| No plugin version in chrome | inconsistency | Fixed: header + footer `__VERSION__` |
| Desktop board crops Shipping/Done | polish | Horizontal scroll by design; README shot also captured scrolled |
| Dark theme white boxes | — | None found (body `#0b0b0b`, ink `#efefef`) |

## Iteration 2 — design tokens + phone routines + tap targets

**Fixes in `cockpit.html`:**
- CSS variables: `--space-*`, `--radius*`, `--tap:44px`, `--font*`
- `.sig-btn` / `.sig-more>button` / `.r-actions button` / sheet actions → `min-height: var(--tap)`
- Checkbox labels use 44px hit area
- `@media (max-width:720px)` routines table → stacked cards with `Status ·` / `Divergence ·` / `Last ·` labels; no header wrap; action buttons in a wrap row
- Header brand group for title + version
- `COLS` includes `shipping`

**Verified (Playwright measure at 390px):**
- `.sig-btn` 44×44, `.sig-more>button` 44×44, `.r-actions button` height 44, sheet actions height 44, view tabs height 44
- Dark theme: zero near-white backgrounds on cards/columns/buttons
- Phone board: version `2.3.1` visible; routines cards readable; no “Stat us”

## Iteration 3 — re-screenshot after 2.3.1 bump + cloud rebuild

Rebuild `cloud/index.html` via `cockpit.py --cloud`. Re-captured after matrix. Regenerated README images:
- `docs/images/cockpit-overview.png`
- `docs/images/cockpit-planning-board.png` (+ `-390`, `-1024`)
- `docs/images/cockpit-signal-card-sheet-390.png`
- overview band crops for step-trace / evals / memory graph

## Iteration 4 — owner visual pass, then final capture

Fixes after the second owner review, plus the last Overview pass:

- Collapsed Ideas no longer reserves a kanban column
- Signal actions keep full labels; confidence and hop render as chips
- Card previews use the Problem sentence, without markdown
- Review cards size to content; empty action rows stay hidden
- Board Recent runs is a table with status badges
- Footer version removed (header already shows 2.3.1)
- Board columns size to content with a max height
- Header keeps the literal `--ship`
- Phone columns are about 85vw with a peek of the next column
- Overview runs become stacked cards at 1024px and below, with the metric fields in two columns
- A finished unsuccessful run marks the stop stage in red with “stopped here”; completed stages keep the check
- Phone attention rows keep View on the same line as the title

Final capture: 390, 820, 1180, and 1440, light and dark, Overview and Planning board. Copies also live in `/opt/cursor/artifacts/qa-after/`.

## Remaining minor issues

| Item | Notes |
|---|---|
| Six kanban columns scroll horizontally below ~1560px | By design (scroll-snap) |
| Desktop and iPad-landscape run tables leave a wide gap between Status and Lead time | All columns stay readable; Cost is not clipped |
| iPad stacked run cards leave empty space in the second metric column | Labels and values stay aligned |
| Phone production line wraps the seven stages onto two rows | Done, live, and stop markers stay visible |
| Demo board prints the local workdir path | Demo dataset path, not a layout defect |

## Before / after paths

| Viewport | Before | After |
|---|---|---|
| Phone board light | `docs/images/qa/before-phone.png` | `docs/images/qa/after-phone.png` |
| iPad portrait board | `docs/images/qa/before-ipad.png` | `docs/images/qa/after-ipad.png` |
| Desktop board light | `docs/images/qa/before-desktop.png` | `docs/images/qa/after-desktop.png` |
| Desktop board dark | `docs/images/qa/before-desktop-dark.png` | `docs/images/qa/after-desktop-dark.png` |
| Phone overview light | — | `docs/images/qa/after-overview-phone.png` |
| Phone overview dark | — | `docs/images/qa/after-overview-phone-dark.png` |
| iPad overview light | — | `docs/images/qa/after-overview-ipad.png` |
| iPad overview dark | — | `docs/images/qa/after-overview-ipad-dark.png` |
| Desktop overview light | — | `docs/images/qa/after-overview-desktop.png` |
| Desktop overview dark | — | `docs/images/qa/after-overview-desktop-dark.png` |
