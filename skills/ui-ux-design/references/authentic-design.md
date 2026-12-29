# Authentic design: no "AI-generated" look

**Rule:** every screen should look like it was designed by a team that knows the product and its users — not assembled from generic defaults. This applies to app screens, template packs, marketing pages and designs alike.

## Contents
1. Palette and typography
2. Tells to remove
3. What makes a design feel real
4. Process
5. Checks

## 1. Palette and typography
- **Palette**: a primary, an accent, semantic state colours (success, warning, danger, info) and neutral scales, chosen for the product's domain, contrast checked in light and dark. Colour marks state and action, not decoration. A palette of greys plus one colour fails (`REAL-4`).
- **Dark theme and layers**: the dark canvas is a tinted near-black, never `#000`; surfaces get lighter as they rise; the accent is lightened or desaturated on dark; in-page layers are told apart by a 1px border token rather than a shadow, in both themes (overlays — menus, dialogs, sheets — keep their shadow).
- **Typography**: one family (two at most, with clear roles), a short type scale, weights doing the hierarchy work, tabular numbers for amounts and times, glyphs for every script and diacritic of the product's languages (no fallback-font letters), body line length under ~80 characters. App screens keep the template's family (the system font stack is fine there); a new template or marketing page picks a family for this product, not the usual defaults, and no display font on functional screens.

## 2. Tells to remove
Unless the brief explicitly asks for them:
- **Color**: purple-to-blue or multi-stop decorative gradients; gradient text; glowing borders and neon shadows; a different accent color per card; glassmorphism (`backdrop-blur`) on ordinary surfaces.
- **Surfaces**: every block in an identical rounded card with the same soft shadow; cards nested in cards; one large radius on everything regardless of size.
- **Layout**: centered hero + three-column feature grid on app screens; perfectly symmetric grids where the content is not symmetric; big empty bands of whitespace on dense, task-focused screens.
- **Icons and decoration**: an icon on every heading, label and button; emoji used as UI icons; icons mixed from several sets or stroke widths; decorative blobs, sparkles, abstract 3D shapes, stock illustrations with no meaning.
- **Typography**: ALL-CAPS eyebrow labels above every heading; one accented word in a headline; display fonts on functional screens; the same font size and weight for everything inside a card.
- **Copy**: "Welcome back, John!", "Supercharge your workflow", "Seamless", "Unlock", "Effortless"; lorem ipsum, "John Doe", "Acme" (use real-looking names and content instead; placeholder and seed email addresses still use reserved domains such as `example.com` — that is correct, not a tell); round, fake-perfect numbers (`$12,345`, `99.9%`, `+12.5%` on every tile); redundant instruction text (`ai-dev-team:pwa-headless-ui` → `references/compact-layout.md` §4a).
- **Dashboards**: rows of identical stat tiles with sparklines and green up-arrows that answer no question the user has.
- **Motion**: fade-up on every element on load; hover lifts on non-interactive cards; ambient floating animations.

## 3. What makes a design feel real
1. **Start from real content.** Design with the product's actual data shapes: real field names, long and short values, missing values, realistic counts and amounts, real statuses. Lay out what the user actually reads first.
2. **Follow the domain's conventions.** Look at how established products in the same domain present the same data (a POS order ticket, a bank statement, a delivery tracker, a medical record) and the platform's own patterns (iOS Human Interface Guidelines, Material 3). Familiar beats clever.
3. **Hierarchy by frequency of use.** The most frequent action is the most prominent; rare actions go into menus. Not every element gets equal weight or a card.
4. **Density that fits the task.** Operational screens (lists, tickets, tables, forms) are dense and scannable; only onboarding and marketing breathe. On phones, follow `ai-dev-team:pwa-headless-ui` → `references/compact-layout.md`.
5. **Palette and type** per §1.
6. **Consistent, sparse iconography.** One icon set, one stroke width, icons only where they speed recognition (navigation, frequent actions, statuses).
7. **Copy in the product's voice.** Short, specific labels using the users' own terms ("Table 12 · 4 guests", not "Table entity #12"); verbs on buttons; no marketing tone inside the app; instruction text per `compact-layout.md` §4a.
8. **Real states.** Empty, loading, error, partial and long-content states designed with real wording (empty states and errors per `compact-layout.md` §4a).
9. **Purposeful detail.** A few precise details that show care (aligned numbers, correct plurals, sensible truncation, real timestamps like "2 min ago") beat decoration.

## 4. Process
1. Before designing, write down who uses the screen, on which device, in what situation (standing at a counter, one hand, glare), and the 1–3 jobs the screen does; for a new template or marketing page also the product, its audience and its world — every choice traces back to them.
2. Collect 2–3 reference products from the same domain and note the conventions to keep.
3. App screens follow the existing template. A new template, a marketing page or a restyle the user asked for first gets a compact token plan, on a style preset when one fits (`presets.md`): palette and type per §1, a layout concept with an ASCII wireframe, and 2–3 principles that make this design specific.
4. Build the wireframe with real or realistic data, including the longest and emptiest cases; write plausible, specific copy.
5. Spend boldness in one place: one memorable element, everything around it quiet; cut decoration that encodes no information; structural devices (borders, numbering, labels) carry meaning. User-triggered motion follows the template's motion tokens; ambient motion is rare — one orchestrated moment beats scattered effects.
6. Review the result against §2; for each tell found, remove it or write why this product needs it. A template or marketing page also avoids the stock palettes (cream background + serif display + terracotta accent; near-black background + one acid accent).
7. Ask: "Would this screen look the same for any other product?" If yes, it is not specific enough.

## 5. Checks
1. No tell from §2 remains without a written reason in the UI spec.
2. Screens are built with realistic domain data (no lorem ipsum, "John Doe", "Acme", fake-perfect numbers) in specs, designs, seed data and screenshots; email addresses in them use reserved domains (`example.com`, `example.org`, RFC 2606).
3. Layout, density and hierarchy follow the domain's conventions and the frequency of use; on phones, `compact-layout.md` applies.
4. Palette: primary, accent, semantic state and neutral colours with contrast checked in light and dark, and the dark theme and layers built as §1 says — greys plus one colour fails; no decorative gradients, gradient text or glows.
5. One icon set with one stroke width; icons only where they aid recognition; no emoji as UI icons.
6. Copy is short, specific and in the users' terms; no marketing tone inside the app; no redundant instruction text at any width (`compact-layout.md` §4a).
7. Motion is user-triggered and purposeful; no load-in animation on every element, no hover lift on non-interactive cards.
8. No file name, slug, id or technical key is shown where a person would write a title (`dish-photo-0412.jpg` as a dish name, `ORDER_STATUS_SENT` as a label); content without a title shows a human fallback.
9. Optional content (a photo, description, tag, sale price, avatar) is designed and checked in both states: with it, and without it shown as a designed fallback (a category image, an illustration, a tidy text-only layout) — never a blank slot, an empty box or a collapsed gap; the content set holds items of both kinds.
10. No default browser scrollbar anywhere, the page included: every scroll container has a thin scrollbar styled from the theme tokens, darker on hover, following light and dark; `scrollbar-gutter: stable`; `scroll-behavior: smooth` except under `prefers-reduced-motion: reduce`; `overscroll-behavior: contain` on inner panels and sheets; horizontal rows on touch screens hide it (`COMPACT-7`). CSS in `ai-dev-team:pwa-headless-ui` → `references/native-feel.md` §8; checked by `overflow-check.mjs --scrollbars`.
11. No wasted space at any width, designs included: no block that exists only to push layout (an empty element taller or wider than 24 px), no margin or padding beyond the largest step of the spacing scale, and no column of a row whose content ends more than 24 px above its neighbours' — a summary panel or order card grows with its lines (one compact line per item), never a fixed tall box. Image or icon on the left with content on the right uses one of: the image stretched to the row's height (`align-self: stretch` with `object-fit: cover`), the longer text flowing under the image (`grid-template-areas`: image and title on top, description and actions full width below), or a thumbnail about two text lines high for short content — never an image floating above an empty band. Checked by `overflow-check.mjs --empty 24` at every width; an intended open area (a landing hero) is listed with `--allow` and its reason.
12. Built screens match their design source: the UI spec records the approved design source (the spec's wireframes, or the prototype or design screenshots the user supplied) each screen follows; design QA of built UI puts the build's sheet beside that source at the same width and theme (`$TEAM_BIN/tool golden-diff --pair <source images> <build images>`, one sheet per screen) and opens every pair. Unrecorded differences: against a prototype or screenshot, a shape, proportion or density difference a user notices side by side is `major`, a smaller one `minor`; against a wireframe, only structure, order, missing elements and stated values are `major` (small padding, radius, spacing: `minor`); a broken user rule is always `major`; so is a failed measured check, except one for space that is only wasted (`minor`, as for `COMPACT`). A spec naming no source sends the task back.
13. Edges are visible: every boundary that tells one element from another — tiles, cards, chips, inputs, toggles, buttons without a filled label — reaches 3:1 against what is behind it in every theme (WCAG 1.4.11), by its border or its fill; checked with `overflow-check.mjs --contrast` on web and by measuring the token pairs (edge or fill colour against the surface) in a widget test on Flutter and native, in designs and in built screens.
