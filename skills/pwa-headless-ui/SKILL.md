---
name: pwa-headless-ui
description: "Mobile-first Vue 3 / React PWA on headless core components with swappable templates, PWA setup, mobile platform choice (Flutter, Capacitor, native). Use for core components, templates, PWA setup, mobile apps, Capacitor. Not for backend work or visual specs."
---

# PWA + headless UI + Capacitor

## When this applies
The three-layer architecture below is required for new Vue/React frontends and for projects whose profile records `frontend_arch: headless-core`. An existing frontend on another architecture or framework (Angular, Svelte, server-rendered templates, a component kit) keeps its own conventions; the cross-platform rules here (compact layout, connectivity, pull to refresh, native feel, lists, PWA, mobile platform choice) still apply where their rule packs are assigned.

## Goal of the architecture
One codebase → responsive PWA (mobile-first, desktop-ready) → a mobile app on the platform the user chose (`references/mobile-options.md`). The look is a **replaceable template pack**: changing or adding a template must not touch any core or feature component.

## The three layers

```
features/pages  ──imports only──▶  ui/core  ──uses──▶  headless primitives (reka-ui | radix-ui | react-aria-components)
                                      │
                                      └──reads styles from──▶  active template (tokens.css + recipes + shells)
```

| Layer | Location | Owns | Must not |
|---|---|---|---|
| Headless primitives | npm package | behavior, focus, ARIA | be imported outside `src/ui/core` |
| Core components | `src/ui/core/` | typed props API, composition, a11y, slots | contain visual classes or colors |
| Template packs | `src/templates/<name>/` | CSS variables, per-component style recipes, layout shells | contain behavior or business logic |
| Features | `src/features/`, `src/pages/` | screens, data fetching | import primitives or templates |

Library choice:
- **Vue 3** → `reka-ui` (the successor of Radix Vue).
- **React** → `radix-ui` primitives by default; `react-aria-components` when the spec needs heavy i18n / complex accessibility (date pickers, comboboxes).
- Styling engine: Tailwind CSS v4 + CSS variables + a recipe helper (`tailwind-variants` or `class-variance-authority`). Recipes return class strings; tokens live in CSS variables so a template can restyle without rebuilding components.

Read `references/architecture.md` for the template contract, provider, core component examples, directory layout and lint enforcement.

## Procedure for a frontend task
1. Read the task, the design contracts and the UI spec section; from the must-read references of the rule packs in the task's `Rules` column, only the sections behind the rules the task exercises (`ai-dev-team:dev-team` → `references/rule-packs.md` §2, §6).
2. Need a component the core layer lacks? Add it to `src/ui/core/` first (with behavior tests), add its recipe slot to the `UiTemplate` contract, then implement the recipe in **every** existing template (the compiler will list the ones you missed).
3. Build the feature screen using only core components. Mobile layout first; add `md:` / `lg:` enhancements and the desktop shell second.
4. Implement every UI-spec state (loading, empty, error, success, disabled).
5. Run once, at the end: type-check (`vue-tsc --noEmit` or `tsc --noEmit`), lint of changed files, the profile's `test (related)` command on the changed files plus mapped guards, and the production build only when the task changes built output or a browser check needs it. Record real output in task notes. Never the whole suite per task.
6. After that build, run the sweep once (`ai-dev-team:dev-team` → `references/resource-budget.md` §3): every changed screen with worst-case strings at every `ui_widths` × `ui_themes` of the profile, in one `overflow-check.mjs --sheet` run through `run-heavy.sh`. Open every contact sheet, fix what is wrong, and rerun the sweep only for the screens you fixed (`references/compact-layout.md` §7).
7. Done: the `## Rule compliance` table per `ai-dev-team:dev-team` → `references/rule-packs.md` §6; used standalone (no assigned packs), run the numbered checks of every reference the task touched.

## Adding a new template
1. Copy `src/templates/default/` to `src/templates/<name>/`.
2. Change only `tokens.css`, recipes and shells; a style preset (`ai-dev-team:ui-ux-design` → `references/presets.md`) gives the structure and neutral tokens to start from. Type-check must pass — it proves the contract is complete.
3. Register it in `src/templates/index.ts`; select it by env (`VITE_UI_TEMPLATE`) or at runtime via the provider.
4. Run the full component test suite against the new template — behavior must be identical.

## Mobile-first rules
- Base styles target ~360px; enhance with `sm/md/lg/xl` breakpoints. Never write desktop-first then override down.
- No hover-only interactions; use `:focus-visible`. Touch targets: `COMPACT-9`.
- Use `dvh` units for full-height layouts (mobile browser bars); safe areas in the shells (`references/native-feel.md` §8, `.app-shell`).
- Adaptive shells: `MobileShell` (bottom nav, top app bar) and `DesktopShell` (sidebar, wider content) chosen by a media-query composable/hook, both supplied by the template.

## References (read the ones the task's packs name)
- Phone space and text: `references/compact-layout.md` (`COMPACT`).
- Pull to refresh: `references/pull-to-refresh.md` (`PTR`).
- Native feel — library stack, gestures, transitions, motion tokens, performance: `references/native-feel.md` (`FEEL`). Interaction libraries are used only inside `src/ui/core/` and template shells.
- PWA — `vite-plugin-pwa`, manifest, caching, update prompt: `references/pwa.md` (`PWA`).
- List pages, pickers and truncated pagination: `references/list-page.md` (`LIST`), `references/architecture.md` §4a.
- Connectivity — offline state and automatic reconnect for mobile apps with online data: `references/connectivity.md` (`CONN`).
- Mobile app platform — the user's choice of Flutter (Recommended), Capacitor or native: `references/mobile-options.md`.
- Capacitor wrapping the remote HTTPS URL: `references/capacitor.md` (`CAP`) before touching native config, and `references/capacitor-native-feel.md` (`CAPFEEL`).
