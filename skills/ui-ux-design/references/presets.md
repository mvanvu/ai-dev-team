# Style presets

A preset is a fast, checked starting point for a template: its structure and neutral scale are fixed, its brand colours and type families are examples the product replaces. It is used for a new product or template, and for an existing template only when the user asks to restyle it; otherwise the existing template and its tokens win. The user's `design_taste` and references win over any preset value.

## Contents
1. How to use a preset
2. Token contract and contrast pairs
3. Technical dense — SaaS, dashboards, admin tools
4. Soft consumer — friendly mobile apps
5. Editorial reading — news, docs, long text
6. Bold commerce — shops and catalogs
7. Dark media — video, photo, music, galleries
8. Bento modular — landing pages, overviews, personal dashboards

## 1. How to use a preset

- **Pick**: the designer proposes the preset that fits the product's main tasks as a visible assumption (`design-gate.md` §1) with one line per other fitting preset; the pick goes on the UI spec's opening `direction` line, e.g. `technical dense, brand primary #…`.
- **Fixed by the preset**: radius, separation (border or shadow), density, spacing base, type scale ratio, shell and the neutral scale (canvas, surface, raised, text, borders).
- **Replaced per product**: `--color-primary`, `--on-primary`, `--color-accent`, `--focus-ring` and the type families. The example values below count as stock values (`authentic-design.md` §4 item 6): the product's own brand colour or a hue chosen for this product goes there, and the families come from `authentic-design.md` §1. Semantic colours may stay.
- **Check**: every replaced value meets the pairs of §2 in both themes; the review of `authentic-design.md` §2 and §4 still runs on the result, and the screen keeps one memorable element of its own.
- **Stacks**: headless web templates put the tokens in `src/templates/<name>/tokens.css` (`ai-dev-team:pwa-headless-ui`, "Adding a new template"); a CMS or server-rendered theme maps them to its CSS variables or theme settings; Flutter, SwiftUI and Compose map only colours, radius and density onto the platform design system (`DESIGN-8`) and keep its own shells.
- **Motion**: durations come from the template's motion tokens (`ai-dev-team:pwa-headless-ui` → `references/native-feel.md` §10); a preset only says whether its feel is snappy (`fast`) or calm (`base`).
- Font names are examples; confirm that the version the project installs covers the product's languages (`authentic-design.md` §1) and check its licence.

## 2. Token contract and contrast pairs

Every preset defines these colours in `:root` (light) and `[data-theme="dark"]`: `--bg-canvas`, `--bg-surface`, `--bg-raised`, `--text-primary`, `--text-secondary`, `--border-subtle`, `--border-strong`, `--color-primary`, `--on-primary`, `--color-accent`, `--color-success`, `--color-warning`, `--color-danger`, `--on-danger`, `--focus-ring`. Info messages use `--color-primary`. Primary and the state colours are also used as text (links, error messages); `--color-accent` is never text. `--border-subtle` only divides content inside a block (rows, sections); every edge that tells one element from another — inputs, buttons, chips, cards, tiles, blocks — uses `--border-strong` or a fill that reaches 3:1 (`REAL-13`); a shadow does not count as an edge.

| Pair | Minimum |
|---|---|
| `--text-primary` and `--text-secondary` on canvas, surface and raised | 4.5:1 |
| `--on-primary` on `--color-primary`; `--on-danger` on `--color-danger` | 4.5:1 |
| `--color-primary`, success, warning and danger on surface and raised | 4.5:1 |
| `--border-strong` and `--focus-ring` on canvas, surface and raised | 3:1 |
| `--color-accent` on surface and raised | 3:1 |

`check-plugin` measures these pairs for every preset in this file; a product's replaced values are measured the same way in its design QA (`REAL-4`).

## 3. Technical dense

For tools used for hours: SaaS, dashboards, admin and developer tools. Sharp, fast, keyboard-first, many rows per screen.

| Structure | Value |
|---|---|
| Radius | 6px controls, 8px panels |
| Separation | flat; 1px `--border-strong` around panels and controls, `--border-subtle` between rows; no shadow except overlays |
| Density | rows 36–40px, controls 32px on desktop (44px touch targets on phones), spacing base 4px |
| Type | ratio 1.2, body 14px desktop / 16px phone, tabular numbers; e.g. Inter or Be Vietnam Pro |
| Shell | sidebar + top bar on desktop, bottom nav on phones; command palette; tables with sticky headers |
| Motion | snappy (`fast`) |

```css
:root {
  --bg-canvas: #F7F8FA; --bg-surface: #FFFFFF; --bg-raised: #FFFFFF;
  --text-primary: #14161B; --text-secondary: #5B6271;
  --border-subtle: #E3E6EB; --border-strong: #848B98;
  --color-primary: #1F5FD1; --on-primary: #FFFFFF; --color-accent: #0E8A7A;
  --color-success: #1B7F4B; --color-warning: #A15C00; --color-danger: #C4321F; --on-danger: #FFFFFF; --focus-ring: #1F5FD1;
  --radius-sm: 6px; --radius-md: 8px;
}
[data-theme="dark"] {
  --bg-canvas: #0C0E12; --bg-surface: #14171D; --bg-raised: #1B1F27;
  --text-primary: #EEF0F3; --text-secondary: #9198A8;
  --border-subtle: #252A34; --border-strong: #646C7D;
  --color-primary: #6E9EF2; --on-primary: #0C0E12; --color-accent: #3CC2AE;
  --color-success: #4CC38A; --color-warning: #E3A23B; --color-danger: #F0705C; --on-danger: #0C0E12; --focus-ring: #6E9EF2;
}
```

## 4. Soft consumer

For everyday mobile apps: bookings, health, personal finance, learning. Friendly, roomy, one clear action per screen.

| Structure | Value |
|---|---|
| Radius | 12px controls, 20px cards and sheets |
| Separation | cards with a 1px `--border-strong` edge, plus a soft low shadow in light and lighter surfaces in dark |
| Density | rows 56–64px, controls 48px, spacing base 8px |
| Type | ratio 1.25, body 16px, rounded or humanist sans; e.g. Plus Jakarta Sans or Lexend |
| Shell | bottom nav with 3–5 items, large top title that collapses on scroll, bottom sheets |
| Motion | calm (`base`) |

```css
:root {
  --bg-canvas: #F5F3F7; --bg-surface: #FFFFFF; --bg-raised: #FFFFFF;
  --text-primary: #1D1A24; --text-secondary: #625C6E;
  --border-subtle: #E8E4EE; --border-strong: #8C8698;
  --color-primary: #6A3FD0; --on-primary: #FFFFFF; --color-accent: #E2557A;
  --color-success: #227A4E; --color-warning: #9A5B00; --color-danger: #C23A3A; --on-danger: #FFFFFF; --focus-ring: #6A3FD0;
  --radius-sm: 12px; --radius-md: 20px;
}
[data-theme="dark"] {
  --bg-canvas: #13111A; --bg-surface: #1C1924; --bg-raised: #25212F;
  --text-primary: #F2EFF6; --text-secondary: #A49DB2;
  --border-subtle: #2F2A3A; --border-strong: #736C80;
  --color-primary: #A98BF0; --on-primary: #13111A; --color-accent: #F08AA6;
  --color-success: #5BC58F; --color-warning: #E7AA4A; --color-danger: #F27D73; --on-danger: #13111A; --focus-ring: #A98BF0;
}
```

## 5. Editorial reading

For reading: news, documentation, blogs, knowledge bases. Quiet chrome, strong typographic hierarchy, white rather than cream paper.

| Structure | Value |
|---|---|
| Radius | 4px controls, 0–4px panels |
| Separation | thin rules between sections, no cards around running text |
| Density | text column 60–75 characters, paragraph spacing 1em, spacing base 8px |
| Type | ratio 1.333, body 17–18px, line height 1.6; serif headings with a sans body, e.g. Source Serif 4 with Be Vietnam Pro |
| Shell | slim top bar that hides on scroll, table of contents beside the text on desktop, reading progress |
| Motion | calm (`base`) |

```css
:root {
  --bg-canvas: #FFFFFF; --bg-surface: #FFFFFF; --bg-raised: #F6F6F4;
  --text-primary: #1A1A1A; --text-secondary: #5E5E5A;
  --border-subtle: #E6E5E1; --border-strong: #8C8B86;
  --color-primary: #9E2B25; --on-primary: #FFFFFF; --color-accent: #2B5C8A;
  --color-success: #2E7A3E; --color-warning: #94600A; --color-danger: #B3261E; --on-danger: #FFFFFF; --focus-ring: #2B5C8A;
  --radius-sm: 4px; --radius-md: 4px;
}
[data-theme="dark"] {
  --bg-canvas: #121212; --bg-surface: #181818; --bg-raised: #202020;
  --text-primary: #ECEBE7; --text-secondary: #A3A19B;
  --border-subtle: #2B2B2A; --border-strong: #6E6D69;
  --color-primary: #E07A70; --on-primary: #121212; --color-accent: #8DB4DA;
  --color-success: #6FBF82; --color-warning: #D9A54F; --color-danger: #EE7C72; --on-danger: #121212; --focus-ring: #8DB4DA;
}
```

## 6. Bold commerce

For shops and catalogs where product photos sell. High contrast, large type, near-monochrome chrome so the photos carry the colour; the dark neutrals are warm-tinted rather than pure grey, and the accent is the brand's own, so the result is not the stock near-black with one acid accent (`authentic-design.md` §4 item 6).

| Structure | Value |
|---|---|
| Radius | 0–4px controls and cards |
| Separation | a full-bleed photo fills each product tile; tiles without a photo take a 1px `--border-strong` edge; whitespace and a 1px rule between sections |
| Density | two-column product grid on phones, 4–5 on desktop; spacing base 8px |
| Type | ratio 1.333, display headings in heavy weight, prices in tabular numbers; e.g. Be Vietnam Pro |
| Shell | sticky top bar with search and cart, bottom add-to-cart bar on the product page, filter chips in one scrollable row |
| Motion | snappy (`fast`) |

```css
:root {
  --bg-canvas: #FFFFFF; --bg-surface: #FFFFFF; --bg-raised: #F4F4F4;
  --text-primary: #0A0A0A; --text-secondary: #555555;
  --border-subtle: #E5E5E5; --border-strong: #767676;
  --color-primary: #0A0A0A; --on-primary: #FFFFFF; --color-accent: #D63A12;
  --color-success: #1E7B45; --color-warning: #985A00; --color-danger: #C8281C; --on-danger: #FFFFFF; --focus-ring: #2357C6;
  --radius-sm: 2px; --radius-md: 4px;
}
[data-theme="dark"] {
  --bg-canvas: #0F0D0C; --bg-surface: #181513; --bg-raised: #221E1B;
  --text-primary: #F5F2EF; --text-secondary: #ADA7A1;
  --border-subtle: #2E2A27; --border-strong: #75706B;
  --color-primary: #F5F2EF; --on-primary: #0F0D0C; --color-accent: #FF7A4D;
  --color-success: #58C285; --color-warning: #E8A84A; --color-danger: #F2705F; --on-danger: #0F0D0C; --focus-ring: #7FA6F5;
}
```

## 7. Dark media

For apps where pictures and video lead: streaming, photo libraries, music, galleries. Dark theme first, chrome steps back, a muted accent rather than a neon one.

| Structure | Value |
|---|---|
| Radius | 8px controls, 12px media tiles |
| Separation | lighter surfaces as layers rise; cards and tiles without a full-bleed image take a 1px `--border-strong` edge; scrims over images for text |
| Density | media rows that scroll sideways, tiles at a fixed aspect ratio, spacing base 8px |
| Type | ratio 1.25, body 15–16px, titles over images with a scrim; e.g. Lexend or Be Vietnam Pro |
| Shell | translucent top bar over the hero, bottom nav, a mini player or viewer that stays above the nav |
| Motion | calm (`base`) for viewers, snappy (`fast`) for controls |

```css
:root {
  --bg-canvas: #F4F4F6; --bg-surface: #FFFFFF; --bg-raised: #FFFFFF;
  --text-primary: #16161A; --text-secondary: #5C5C66;
  --border-subtle: #E2E2E7; --border-strong: #878792;
  --color-primary: #B0365C; --on-primary: #FFFFFF; --color-accent: #2F6FB0;
  --color-success: #23794A; --color-warning: #985C00; --color-danger: #C0342A; --on-danger: #FFFFFF; --focus-ring: #2F6FB0;
  --radius-sm: 8px; --radius-md: 12px;
}
[data-theme="dark"] {
  --bg-canvas: #0D0D10; --bg-surface: #16161B; --bg-raised: #1F1F26;
  --text-primary: #F1F1F4; --text-secondary: #9C9CA8;
  --border-subtle: #26262E; --border-strong: #6B6B77;
  --color-primary: #E87A9C; --on-primary: #0D0D10; --color-accent: #7FB0E6;
  --color-success: #5CC48D; --color-warning: #E5A94F; --color-danger: #F27A6E; --on-danger: #0D0D10; --focus-ring: #7FB0E6;
}
```

## 8. Bento modular

For overview screens made of blocks of different sizes: product landing pages, home dashboards, profile and stats pages. Each block holds one idea.

| Structure | Value |
|---|---|
| Radius | 10px controls, 20–24px blocks |
| Separation | blocks on a tinted canvas with a 1px `--border-strong` edge; no shadow |
| Density | a 12-column grid on desktop with blocks spanning 3–8 columns, one column on phones, gap 12–16px, spacing base 8px |
| Type | ratio 1.25 with one large number or headline per block; e.g. Plus Jakarta Sans |
| Shell | top nav on desktop, bottom nav on phones; blocks reorder by priority on small screens |
| Motion | calm (`base`) |

```css
:root {
  --bg-canvas: #F3F4F2; --bg-surface: #FFFFFF; --bg-raised: #FAFAF8;
  --text-primary: #171A16; --text-secondary: #5A6058;
  --border-subtle: #E1E4DE; --border-strong: #858B82;
  --color-primary: #2E6B3F; --on-primary: #FFFFFF; --color-accent: #C2581C;
  --color-success: #21794A; --color-warning: #955B00; --color-danger: #BF3428; --on-danger: #FFFFFF; --focus-ring: #2E6B3F;
  --radius-sm: 10px; --radius-md: 22px;
}
[data-theme="dark"] {
  --bg-canvas: #0F110E; --bg-surface: #171A16; --bg-raised: #20241E;
  --text-primary: #EEF1EB; --text-secondary: #9DA598;
  --border-subtle: #282D26; --border-strong: #697165;
  --color-primary: #7CC28F; --on-primary: #0F110E; --color-accent: #EE9156;
  --color-success: #62C48C; --color-warning: #E4AA52; --color-danger: #F07B6E; --on-danger: #0F110E; --focus-ring: #7CC28F;
}
```
