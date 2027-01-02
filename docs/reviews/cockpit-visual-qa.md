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

## Remaining / deferred visual

| Item | Reason |
|---|---|
| Six kanban columns always need horizontal scroll below ~1560px | By design (scroll-snap); not a defect |
| Recent-runs mute text is dense | Readable; further redesign deferred |
| Icon-only signal actions on phone hide `.lbl` | Intentional compactness; targets now 44px |

## Before / after paths

| Viewport | Before | After |
|---|---|---|
| Phone board light | `docs/images/qa/before-phone.png` | `docs/images/qa/after-phone.png` |
| iPad portrait board | `docs/images/qa/before-ipad.png` | `docs/images/qa/after-ipad.png` |
| Desktop board light | `docs/images/qa/before-desktop.png` | `docs/images/qa/after-desktop.png` |
| Desktop board dark | `docs/images/qa/before-desktop-dark.png` | `docs/images/qa/after-desktop-dark.png` |
