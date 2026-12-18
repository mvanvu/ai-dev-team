# Design gate: from request to an approved design

A design is the user's first look at the work. It is kept basic: the UI spec (`$TEAM_WS/02_ui-spec.md`) with a wireframe per screen, shown in the chat and approved there before any screen is built. No visual design page, mockup or published page is drawn for approval. This file is the procedure for UI design mode and the `DESIGN` rule pack; the checks in §6 are the rules, the sections before them the steps.

## Contents
1. Inventory first
2. Design with the skills
3. The UI spec as the design
4. Showing, revising and approving
5. After approval: screens on a fake adapter
6. `DESIGN` checks

## 1. Inventory first
Before drawing anything, list what the product type needs — from the request, the domain and the platform's conventions, not from the screen that triggered the request:
- **Product type** in one line (site template for a CMS, ordering app, admin console, marketing page, …).
- **Screens / page types** it serves. A site template for a CMS: home or featured page, article, category blog and list, search results, the component pages it hosts, login and profile, 404 / error, offline / maintenance, print view if the CMS has one. An app: every tab, list, detail, form, empty and error state.
- **Chrome and regions**: header (logo, primary navigation, search, account), secondary navigation, breadcrumbs, sidebars or module positions in use, footer, notices, cookie / consent, skip links.
- **Real content per screen** (`DESIGN-6`): names, lengths and amounts from the domain (`REAL`), worst cases included, from the product's real data where it exists (a read-only count and sample per object type from the local database or API; private values masked), items with and without optional content (`REAL-9`).
- **Main tasks**: the 3–5 things users do most, with their step counts (`ease-of-use.md` §1); the profile's `design_taste` applies.
- **Visual references**: apps or sites the user likes for this product and what they do not want, when the user offers them. Patterns only: never another product's logo, name, imagery or exact screens.
- **Visible assumptions**: every choice the user will see that the request did not settle — default theme, use of photos, density, tone of copy, which items show — listed as a choice with a proposed default, never decided silently. For a new product, template or app the spec opens with three lines: the direction (from `design_taste` or the user's references), the primary and accent values for light and dark, and the density; the direction names the style preset it starts from, when one fits (`presets.md`).

For a new product, template or app (not a change to one screen), the leader shows this inventory and the visible assumptions to the user and gets a yes before the design is drawn; for a smaller design task, the visible assumptions alone are asked.

## 2. Design with the skills
- Load `ai-dev-team:ui-ux-design` first, follow its Procedure and `authentic-design.md` §4, and read this file and `authentic-design.md` before drawing (`DESIGN-2`).
- Palette and type per `authentic-design.md` §1; native apps follow their platform design system (`DESIGN-8`).
- Apply the packs the screens need: `REAL` and `EASE` always; `COMPACT` for every phone-sized screen; `LIST`, `PTR`, `FEEL`, `CONN` when the inventory has those screens.
- **Images and fonts** (`DESIGN-9`): photos come from the project's sample data or the user, else from licensed sources with an official API (Unsplash, Pexels, Pixabay with a key in `$TEAM_STATE/local.md`, Openverse, Wikimedia Commons), with author and licence in `CREDITS.md`. Fonts in the design load through Google Fonts; a design that ships self-hosts them (privacy, offline). Images that ship in the product need the user's yes.

## 3. The UI spec as the design
- **Spec only** (`DESIGN-3`): the developer in UI design mode (`DESIGN-7`) writes `$TEAM_WS/02_ui-spec.md` per `ai-dev-team:ui-ux-design`: the inventory, flows, and for each screen the brief names a wireframe at phone and desktop width (ASCII), its states, the tokens and real copy in the product's language (primary action per `EASE-3`).
- **Self-check, no design QA**: before handing over, the developer checks the spec against §6 and the `REAL`, `EASE` and `COMPACT` checks and records the result in its notes (`DESIGN-4`).

## 4. Showing, revising and approving
- The leader shows the user the screen list, the wireframes and the visible assumptions in the chat, then asks: approve, or say what to change.
- **Revisions**: the leader briefs the developer with the user's changes, and the same spec file is edited. Tone and colour changes are token edits, not a new design.
- **Second rejection**: the next revision runs on `fable` under the run's Fable policy (`ai-dev-team:dev-team` → `references/fable.md` case 5), briefed with both rejections in the user's words.
- **Approval** (`DESIGN-5`): the board records `design <name> approved by user <time>`; every build task's notes carry the UI spec path, so later changes and `REAL-12` compare against it.
- **Unattended**: a design is settled while the user is present; the build of its screens waits for the approval.

## 5. After approval: screens on a fake adapter
- **Build the approved design in the project's own frontend** (`DESIGN-10`): with a runnable frontend (profile dev / build commands; a new project runs its scaffold task first), the screens are real code in the project's framework and conventions — on the feature branch — with every page of the inventory, every state that matters and every preset the request names. Data comes through a **fake adapter**: an interface per data need (repository, service or store, in the project's pattern) with an in-memory implementation that serves the `DESIGN-6` content set. After the user checks the running screens, build tasks only swap the fake adapter for the real API client and add loading, error and permission handling — the screens are not rewritten. These tasks are reviewed like any code (reviewer, with design QA of the built UI against the approved design). A project with no runnable frontend keeps the UI spec as its design source. The same route applies when the user supplies a finished design (`ai-dev-team:technical-design` step 6k).
- **Fakes of existing endpoints come from real answers**: the fake adapter returns responses captured from the running app (`curl` against the demo into fixture files beside the fakes), and a contract test checks the client's models against those fixtures.
- **Contract from the design**: when the API the screens need does not exist yet, the fake adapter's interface is the draft API contract. After the user approves the screens, the leader turns it into the plan's contract, a reviewer checks it against the server-side rules the screens cannot show (pagination and limits, `LIFE`, `QUERY`, `ABUSE`, `SEC-n`), the user hears about any change it forces on the screens, and then the server tasks build it. When the API already exists, the fake adapter implements the existing contract and the screens adapt to it.

## 6. `DESIGN` checks
1. **Inventory** — the product type, every page type and chrome region it needs, real content per screen and the visible assumptions were listed before drawing; the user confirmed the assumptions (and, for a new product, template or app, the whole list).
2. **Skills used** — `ai-dev-team:ui-ux-design` was loaded and `design-gate.md` and `authentic-design.md` were read; the notes name them.
3. **Spec only** — the design is the UI spec with its wireframes, shown in the chat; no visual design page, mockup or published page was drawn for approval, and no design draft or mockup code went into the app's source tree (`rule-checks.sh stray-team-files`).
4. **Rules hold** — the design passes `REAL` and `EASE` and, for phone-sized screens, `COMPACT`; the developer's notes hold its self-check per §6.
5. **Approved before build** — the user saw the wireframes before being asked, and no build task of the design's screens started before the board recorded `approved by user`; the build tasks' notes carry the UI spec path.
6. **One content set** — every design of one product draws from one content set (names, categories, items, amounts), built from the product's real data where it exists, recorded with the inventory and reused as the seed data.
7. **Drawn in UI design mode** — the design came from a developer in UI design mode under this gate, never from the leader, inside brainstorming or as code injected into a running page.
8. **Taste and platform** — the user's references and `design_taste` are followed; the palette meets `REAL-4`; native-app designs (Flutter, Swift / SwiftUI, Kotlin / Compose) follow the platform design system — Material 3 on Android, Cupertino / Human Interface on iOS, or an adaptive mix the user chose — with its components, density and touch sizes, and adaptive layouts for every `ui_sizes` tier; a layout that reads as a web page fails.
9. **Licensed images and fonts** — photos and fonts came from the project, the user, or official open-licence sources with `CREDITS.md`; no scraping, no faked `User-Agent`, no bot-wall workarounds.
10. **Screens on a fake adapter** — with a runnable frontend, the approved design was built in the project's frontend on a fake adapter before the wiring task, fakes of existing endpoints from captured answers.
11. **Terminal UIs stay in the terminal** — for a product that runs inside a terminal (a TUI, a CLI with screens), no browser page is made: when a design is needed, it is shown as ANSI renders `cat`-able in the user's terminal at the profile's sizes, or as the app's own snapshot output; a change to an existing TUI screen skips the design step — the developer builds it, design QA runs on the built app's snapshots, and the user sees the real build — unless the user asks for options first.
