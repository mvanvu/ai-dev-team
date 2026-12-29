# Compact mobile layout: no wasted space, no overflowing text

**Rule:** on a phone (mobile web, installed PWA, Capacitor, Flutter or native app) every screen fits as much useful content as it can without hurting readability or touch targets, and no text ever leaves its container or the screen.

Applies below the `md` breakpoint and on every phone-sized app screen. Desktop keeps its own spacing.

## Contents
1. Space rules
2. Buttons and actions
3. Icon-left / text-right rows
4. Text overflow
4a. No redundant instruction text
5. Where it lives in the architecture
6. Flutter and native
7. Checks

## 1. Space rules
- Screen gutter 16px (12px on dense list screens); never nest gutters (a card inside a padded page adds no second full gutter).
- Vertical rhythm from the template's spacing tokens: 8–12px between related items, 16–24px between sections. Spacers and empty bands: `REAL-11`.
- Short content takes no full row: pair short fields (city + zip, date + time, quantity + unit), label/value pairs and stat tiles two per row (`grid-cols-2`) when each still fits its longest realistic content.
- Label + short value on one line (label left, value right); stack only when the value is long or editable multi-line.
- A section header's action ("See all", "Edit", "+ Add") sits on the title's line.
- No space-only decoration: oversized illustrations on screens with content, repeated titles (app bar title + same page heading), empty card headers, dividers plus margins doing one job.
- Chrome stays small: one app bar row and a bottom nav at the platform default height or less (Material 3 top app bar 64dp, navigation bar 80dp; iOS navigation bar 44pt, tab bar 49pt) plus safe area; secondary toolbars collapse on scroll or move into a menu or sheet.
- Never save space by shrinking touch targets (`COMPACT-9`), body text below 14px (inputs stay 16px against iOS zoom) or contrast.

## 2. Buttons and actions
- Two adjacent buttons share one row when both labels fit on one line: `grid grid-cols-2 gap-2` or `flex gap-2` with the primary `flex-1` (Cancel / Save, Back / Next, Decline / Accept, Reset / Apply).
- Stack them full-width only when a label would wrap or truncate at 360px in the longest supported locale (decide with the real translated strings).
- Three or more actions: one primary button plus the rest in an overflow menu or sheet, or icon buttons with `aria-label` in one row. Never a column of three full-width buttons, except equal alternatives each primary for some users: sign-in / auth providers and onboarding choices.
- A lone secondary or text action sits inline (end of the row, section header), not on its own full-width line.
- Sticky bottom action bars hold a single row and include the safe-area inset once.
- Filter chips, tabs and segmented controls stay on one horizontally scrollable row.
- Phone horizontal scrollers are swipe-only with no scrollbar, owned by `UiScrollRow` (§5) through `[data-scroll-row]` (CSS in `native-feel.md` §8). Show there is more (last visible item cut at the edge, or edge fade). Items stay keyboard-reachable (focus scrolls them into view); `scroll-snap` optional. `md:` and up may show the scrollbar.

## 3. Icon-left / text-right rows
For every `[icon] title / description` row:
- The icon column is only as wide as the icon: 20–24px (avatar/thumbnail 40px) + 12px gap. No wide fixed column; icon padding only for a tappable icon's touch target.
- Text much taller than the icon (3+ lines, or a title followed by a paragraph, fields or buttons): no empty strip under the icon; put the icon inline with the title and let the rest span full width. Indented text under an icon only for 1–2 lines.
- No icon indent on icon-less rows: in one list every row has an icon or none does; a few lacking one get a fallback icon.
- Content below a row (helper text, error, nested actions, expanded details) aligns to the container edge unless it is a single short line.
- The icon aligns to the first text line (`items-start`, icon box matching the title line-height); centered only for a single-line row.
- Text column `min-w-0 flex-1`; trailing elements (value, chevron, switch, badge) `shrink-0` on the title's line.
- Remove a decorative icon with no meaning or scanning value.

## 4. Text overflow
No text is clipped without an ellipsis, overlaps a neighbor, or pushes the page wider than the viewport.
- Every flex or grid child holding text has `min-w-0` (the most common cause of overflow).
- Decide per text element and state it in the UI spec:
  - **Single line, identifying** (row titles, tabs, chips, buttons, app bar): `truncate`; full value reachable (detail screen, expand on tap, or `title`/long-press).
  - **Multi-line, bounded** (descriptions, previews, notifications): `line-clamp-2` / `line-clamp-3`.
  - **Must be read in full** (errors, legal text, form labels, prices, totals): wrap, never truncate.
- Unbreakable strings (emails, URLs, IDs, tokens, file names, long German/Finnish words) get `[overflow-wrap:anywhere]` (Tailwind 4.1+: `wrap-anywhere`; `break-words` does not shrink min-content in flex or grid items) or middle truncation when both ends matter.
- Numbers and money are never truncated: `tabular-nums`, `shrink-0`, `whitespace-nowrap`, and the label beside them truncates. Compact notation (`1.2M`) when the full number cannot fit.
- A button label that does not fit one line means the layout is wrong: shorten the copy, stack the pair (§2) or use an icon button; never three lines or clipped.
- A list row or card carries at most one status badge (the state the user must act on), other tags neutral; secondary facts form one muted line joined by ` · ` that truncates from the end, never wrapping mid-item (filter chip rows: §2).
- Badges and chips have `max-w-*` and truncate; mobile table cells become cards (`list-page.md`) rather than a horizontally scrolling page; when columns must be compared, the table scrolls inside its container with a sticky first column (`list-page.md`).
- No fixed heights on text containers (`h-10` on a two-line-capable block); use `min-h-*` so larger font scale or translation grows the box.
- Test with worst realistic content: longest locale, a 60-character name without spaces, a 7-digit amount, OS font scale 130%.
- Only intended scrollers (chip row, carousel, code block) scroll horizontally; the page never does.

## 4a. No redundant instruction text
The screen explains itself through layout, labels and familiar controls.
- No subtitle or description restating a title ("Orders — View and manage your orders").
- No helper text repeating the label or placeholder; only for a constraint the user cannot guess (format, limit, consequence), one short line.
- No intro paragraphs, "how to use this screen" boxes or permanent tip banners; teach a non-obvious gesture once (a hint that disappears after first use).
- Placeholders are examples or nothing, never instructions; labels stay visible above or beside the field.
- Empty states: one short line saying what to do next plus the action button, no paragraph, no large illustration on functional screens.
- Errors and confirmations say what happened and what to do in one sentence.
- Tooltips and info icons only for useful information not visible elsewhere; never on every field.
- A screen that seems to need instructions gets a better design (labels, defaults, grouping, order).

## 5. Where it lives in the architecture
- Density is a template concern: spacing tokens (`--space-*`, `--gutter`, `--row-gap`) in `tokens.css` and recipes; core components expose semantic props (`<UiButtonGroup>`, `<UiListItem icon title description trailing>`, `<UiField inline>`), not spacing classes.
- `UiScrollRow` (and every horizontally scrolling core component: tabs, chip groups, carousels) owns the hidden scrollbar, edge fade and `overscroll-behavior-x: contain` (no swipe-back or page scroll chaining).
- `UiButtonGroup` owns "one row when it fits, stacked otherwise"; `UiListItem` owns the icon column, `min-w-0` and truncation.
- Feature code adding margins, fixed widths or a padded wrapper around a core component is a review finding.

## 6. Flutter and native
- Flutter: text in a `Row` goes in `Expanded`/`Flexible` with `maxLines` + `overflow: TextOverflow.ellipsis` (`softWrap: true` for must-read text); two buttons as `Expanded` in a `Row` with 8px gap, falling back to a `Column` via `LayoutBuilder` or `Wrap`; horizontal lists (`ListView` / `SingleChildScrollView` with `scrollDirection: Axis.horizontal`) have no `Scrollbar` and use `ScrollConfiguration.of(context).copyWith(scrollbars: false)` where a platform adds one; `ListTile` with `dense: true`, `visualDensity: VisualDensity.compact`, `minLeadingWidth` sized to the icon, `horizontalTitleGap: 12`; no `SizedBox` spacers above 24. Touch targets: `MaterialTapTargetSize.padded` / `kMinInteractiveDimension`, tested with `androidTapTargetGuideline` / `iOSTapTargetGuideline`.
- Flutter cut-text tests (`COMPACT-11`): text scale through `MediaQuery(data: …copyWith(textScaler: TextScaler.linear(1.3)))`; the helper reads `RenderParagraph.didExceedMaxLines`. Tile grids (`COMPACT-12`): `SliverGridDelegateWithMaxCrossAxisExtent` with `childAspectRatio` or an `AspectRatio` child; switches inside a tile from `LayoutBuilder`.
- SwiftUI: `lineLimit` + `truncationMode`, `minimumScaleFactor` only for single-line numbers, `layoutPriority` for text that must stay whole, `ViewThatFits` for `HStack`/`VStack` button pairs; Dynamic Type (`dynamicTypeSize` in tests); horizontal `ScrollView` uses `showsIndicators: false` (`.scrollIndicators(.hidden)`).
- Compose: `maxLines` + `TextOverflow.Ellipsis`, `Modifier.weight(1f)` on the text column, `FlowRow` or a measured fallback for button pairs; font scale (`fontScale` in tests); tile grids with `GridCells.Adaptive`. `LazyRow` / `horizontalScroll` draw no scrollbar; do not add one.
- Web tile grids (`COMPACT-12`): `repeat(auto-fill, minmax(<min>, 1fr))` with `aspect-ratio`; switches inside a tile from container queries.

## 7. Checks
Run at every width of the profile's `ui_widths` (Flutter and native: `ui_sizes`), then at font scale 130% and 200% with the longest locale (Flutter and native: also phone landscape and keyboard open, `SWEEP-5`):
1. No horizontal page scroll: `document.documentElement.scrollWidth <= document.documentElement.clientWidth` (not `window.innerWidth`, which grows on zoom-out).
2. No element sticks out of the viewport and no text is clipped (either axis) without ellipsis or line clamp. Items 1 and 2 are decided by `node $TEAM_BIN/overflow-check.mjs <url>...` (Playwright; every width, then font scale 130%; `--allow <selector>` for a deliberate exception). On an agent-driven browser (team Chrome over CDP, Playwright MCP), evaluate its `findOverflow` function in the page. Intended horizontal scrollers are skipped.
3. Adjacent button pairs whose labels fit share one row; no stacked full-width column where a row fits.
4. Icon/text rows: §3 (column no wider than icon + gap, no empty strip, no blank icon slot).
5. Short fields and label/value pairs that fit are paired; section actions sit on the header line.
6. Worst-case strings on every screen: the task notes give the path of the sweep's contact sheet that shows them (Flutter and native: a test render), no separate screenshot; Flutter test and debug output contains no `overflowed` (`RenderFlex overflowed` is a defect, never accepted).
7. Horizontal scrollers (chip rows, tabs, carousels, wide tables) swipe and draw no scrollbar on phones (also reported by `overflow-check.mjs`).
8. No redundant instruction text (§4a).
9. Touch targets: every control has a hit area of at least 44 × 44 px on the web (48 × 48 dp in Android-sized app screens and their designs); a smaller drawn control is padded or extended with a pseudo-element. Decided by `overflow-check.mjs --touch 44` (`--touch 48` for Android-sized screens and designs), which probes with `elementFromPoint`; Flutter and native per §6.
10. Merged into `REAL-11`.
11. Flutter and native screens are checked for cut text, not only overflow errors (an ellipsis hides overflow with no `overflowed` message). Widget tests of every changed screen pump it at the narrowest `ui_sizes` width and the widest phone width, in each theme, at text scale 1.0 and 1.3 (APIs in §6); a shared helper walks the render tree and fails when must-read text (button and tab labels, status tags, table, booking, customer, product and menu-item names, amounts, prices, error messages) is cut or an error message lies outside the visible area. The developer runs these before `DONE` (test names and output are the evidence). Text allowed to truncate is listed in the test with the reason: only free text (notes, addresses, descriptions) whose full value a test shows one tap away; names, labels, statuses and amounts never go on it (wrap to a second line or change layout). The helper fails on an allowed entry that never matched.
12. Repeated tiles and cards keep their shape at every width: a grid of like items (tables, products, rooms, photos, stat tiles) takes its column count from the available width and a minimum tile size with a fixed aspect ratio (APIs in §6), never a fixed column count. Lay tile content out for the smallest tile; every layout switch inside a tile (where a tag, icon or second line goes) is decided from the tile's own size, never the screen width; tests walk each switch for every content variant (photo, icon, drawn placeholder, empty) at every width and text scale. Measured, not eyeballed: a widget or browser test reads tile size at the narrowest and widest `ui_widths` / `ui_sizes` width and at text scale 1.3, asserts height-to-width ratio (±5% unless the UI spec fixes it exactly) and that column count grows with the grid's own width (read the grid's width, not the screen's: a side pane opening at a breakpoint narrows it, so fewer columns is correct).
13. Moved to `GOLDEN-1` (`code-review-checklist/references/golden-review.md`).
