---
name: ui-ux-design
description: "Writes a web/mobile UI spec (flows, screens with all states, tokens, components, platform rules, accessibility) and runs design QA of built UI. Use for 'design screens', 'make a UI spec', 'review the UI against the design'. Not for backend or API design."
---

# UI/UX design

A developer should be able to build every screen state from the UI spec without asking.

## Procedure
In UI design mode follow `references/design-gate.md` (pack `DESIGN`) around these steps: inventory first, the design kept to the UI spec with wireframes, approved by the user in the chat.

1. Read the spec (`has_ui`, `platforms`), project profile (`ui:` field) and existing UI code: components, theme/tokens, CSS/Tailwind config, navigation.
2. **Flows**: map each acceptance criterion to the screens and steps the user goes through.
3. **Screen inventory**: one entry per screen/modal/sheet.
4. **Wireframes** per screen (ASCII, `references/design-gate.md` §3). Always include loading, empty, error, success and disabled states; for mobile apps using online data also `offline` and `reconnecting` (`ai-dev-team:pwa-headless-ui` → `references/connectivity.md` §3).
5. **Tokens**: reuse existing tokens; only add new ones with a reason. New palettes and typography follow `references/authentic-design.md` §1 and §4, starting from a style preset of `references/presets.md` when one fits.
6. **Components**: name, props, variants, interactions, and which existing component it extends.
7. **Platform rules**: web breakpoints (e.g. 360 / 768 / 1024 / 1440), hover vs touch, keyboard navigation; mobile safe areas, native navigation patterns (iOS back swipe, Android back), keyboard covering inputs. The rules of `ai-dev-team:pwa-headless-ui` apply to the spec as to the build — lists and pickers (`references/list-page.md`), the status filter, active switch, row menu and bulk bar (`ai-dev-team:technical-design` → `references/record-lifecycle.md`), pull to refresh with its indicator style, threshold haptic and the data each tab refreshes (`references/pull-to-refresh.md`), phone space, text overflow, touch targets and instruction text (`references/compact-layout.md`; every text element states truncate / clamp / wrap, wireframes use worst-case content).
8. **Accessibility**: contrast ≥ 4.5:1 for text, visible focus, labels for icons/inputs, logical reading order, no information by color alone.

## Visual identity and authenticity
Every screen looks designed for this product, not generated: rules, process and checks in `references/authentic-design.md` (`REAL`); ease of use wins over looks (`references/ease-of-use.md`, `EASE`).

## Template: `$TEAM_WS/02_ui-spec.md`

```markdown
# UI Spec: <feature>
direction / primary + accent (light, dark) / density: (new product or template only, `references/design-gate.md` §1)
platforms: web | ios | android (as the spec's flag); mobile stack: flutter | capacitor | native | none
## Main tasks
| Task | Start point | Steps |
|---|---|---|
## Flows
## Screens
### S1 <name>
- Purpose / entry points
- Design source: <wireframe | prototype | screenshots>
- Wireframe (default state)
- States: loading / empty / error / success / disabled
- Responsive / platform notes
- Mobile density: rows shared by buttons/fields, icon-row layout, overflow rule per text element (truncate / clamp / wrap)
## Tokens (new or changed)
## Components
| Component | Base | Props / variants | Behavior |
## Accessibility checklist
## Open questions
## Changelog
```

## Design QA
Compare the implemented UI with the spec and with the design source side by side (`REAL-12`), from code and the contact sheets of this build from the developer and qc; capture only a state no sheet shows, through `$TEAM_BIN/run-heavy.sh` (`ai-dev-team:dev-team` → `references/resource-budget.md` §1). Report each deviation with `file:line` as `blocker` (broken main flow, any a11y failure), `major` (missing state, another broken flow, broken layout at a breakpoint, a wrong token that changes meaning, legibility or what a user notices, a difference from the design source that `REAL-12` ranks major, a main task harder than the design) or `minor` (spacing, polish, a token slip nobody would notice). Measured phone checks (overflow, clipping, touch targets, empty space, scrollbars, edge contrast) belong to qc; design QA files them only in a single-verifier pass. Return the `## Rule check T{id}` table for the rules `ai-dev-team:dev-team` → `references/rule-packs.md` §2 gives the reviewer (`REAL` and `EASE` except the qc-verified IDs, `GOLDEN-1`): one row per rule ID, `pass | fail | n-o` with evidence (`file:line` or screenshot); a `fail` is a deviation with the rule ID in its title.
