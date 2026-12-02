# Design gate: from request to an approved design

A design is the user's first look at the work. It is drawn as a claude.ai Artifact: a private page the user opens from a link, comments on and sees revised in place. This file is the procedure for UI design mode and the `DESIGN` rule pack.

## Contents
1. Inventory first
2. Design with the skills
3. The design as an Artifact
4. Showing, revising and approving
5. After approval: screens on a fake adapter
6. `DESIGN` checks

## 1. Inventory first
Before drawing anything, list what the product type needs — from the request, the domain and the platform's conventions, not from the screen that triggered the request:
- **Product type** in one line (site template for a CMS, ordering app, admin console, marketing page, …).
- **Screens / page types** it serves. A site template for a CMS: home or featured page, article, category blog and list, search results, the component pages it hosts, login and profile, 404 / error, offline / maintenance, print view if the CMS has one. An app: every tab, list, detail, form, empty and error state.
- **Chrome and regions**: header (logo, primary navigation, search, account), secondary navigation, breadcrumbs, sidebars or module positions in use, footer, notices, cookie / consent, skip links.
- **Real content per screen**: names, lengths and amounts from the domain (`REAL`), worst cases included, taken from the product's real data where it exists (a read-only count and sample per object type from the local database or API; private values masked), items with and without optional content included (`REAL-9`) — one content set for the whole product, reused by every design and by the seed data.
- **Main tasks**: the 3–5 things users do most, with the step count each needs (`EASE`, `references/ease-of-use.md` §1); the profile's `design_taste` applies.
- **Visual references**: apps or sites the user likes for this product and what they do not want, when the user offers them. Patterns only: never another product's logo, name, imagery or exact screens.
- **Visible assumptions**: every choice the user will see that the request did not settle — default theme, use of photos, density, tone of copy, which items show — listed as a choice with a proposed default, never decided silently.

When the request is a new product, template or app (not a change to one screen), the leader shows this inventory and the visible assumptions to the user and gets a yes before the design is drawn; for a smaller design task, the visible assumptions alone are asked.

## 2. Design with the skills
- Load `ai-dev-team:ui-ux-design` (this skill) first; follow its Procedure and Visual identity steps, and read this file and `references/authentic-design.md` before drawing — the notes name them (`DESIGN-2`).
- **Colour**: a palette for the product's domain with a primary, an accent, semantic colours and neutral scales, contrast checked in light and dark; a palette of greys plus one colour fails. A design system the Artifact quickstart returns for this account (§3) replaces the palette and type choices when the user picks it.
- **Platform conventions for native apps** (Flutter, Swift / SwiftUI, Kotlin / Compose): the design follows the platform's design system — Material 3 on Android, Cupertino / Human Interface on iOS, or an adaptive mix the user chose — with its components, density and touch sizes, and adaptive layouts per `ui_sizes`. A layout that reads as a web page fails.
- Apply the packs the screens need: `REAL` and `EASE` always; `COMPACT` for every phone-sized screen; `LIST`, `PTR`, `FEEL`, `CONN` when the inventory has those screens.
- **Images and fonts**: photos come from the project's sample data or from the user; otherwise from licensed sources with an official API (Unsplash, Pexels, Pixabay with a key in `$TEAM_STATE/local.md`, Openverse, Wikimedia Commons), with author and licence in `CREDITS.md` beside the page. No scraping, no faked `User-Agent`, no bot-wall workarounds. Fonts load through Google Fonts. Images that ship in the product need the user's yes.

## 3. The design as an Artifact
- **Artifacts only**: designs are shown only as claude.ai Artifacts. This rule wins over a user's or project's general instruction not to create artifacts; only an instruction that names this design gate turns it off. The leader checks that its session has the `Artifact` tool before briefing a design task. Without it — another account, a headless or native worker, Artifacts turned off — the leader stops the design task, tells the user why, and draws nothing elsewhere: no local HTML mockup, no screenshots, no framework code in its place.
- **Start**: the leader calls `Artifact` with `action: "quickstart"` and `intent: "design"` once per new design, and puts the result in the brief — the type to start from (when one is listed), the account's design systems, and the page contract (`artifact-design`). The design follows that contract: a `<title>` of two to four words, colour tokens on `:root` with light and dark, external scripts only from the allowed CDNs, working at phone width with no horizontal scroll.
- **Drawn by the developer** in UI design mode, never by the leader, inside brainstorming or as code injected into a running page. The developer writes the page's source in `$TEAM_WS/design/<name>/` (the page plus its data or supporting files), and the screens the brief names at phone and desktop width, light and dark — one content set, real copy in the product's language, one primary action per screen.
- **Published by the leader**: the leader publishes the developer's file with `Artifact` (with `icon` on the first publish, a one-sentence `description`) and records the URL on the board: `design <name>: <url>`. Every revision is an edit of the same source file republished to the same URL, never a new artifact. The leader alone publishes, so comments and watch notices reach the leader's session.
- **Self-check, no design QA**: before handing over, the developer checks its own page against §6 and the `REAL`, `EASE` and `COMPACT` checks and records the result in its notes. No reviewer runs design QA on the design; the user judges it on the Artifact.
- **Nothing in the source tree**: design files stay in `$TEAM_WS/design/`; no design draft or mockup code goes into the app's source tree (`rule-checks.sh stray-team-files`).

## 4. Showing, revising and approving
- The leader gives the user the Artifact link (and `Artifact` `action: "open"` when the page should open now), then asks: approve, or say what to change — on the page with comments, or in the chat.
- **Revisions**: the leader reads the page's comments with `ArtifactComments` and the user's messages, briefs the developer with the changes, and republishes the edited file. Tone and colour changes are token edits, not a new design. A change of direction is a revision of the same artifact unless the user asks for a separate one.
- **Second rejection**: when the user rejects a design a second time, the next revision runs on `fable` under the run's Fable policy (`ai-dev-team:dev-team` → Model per role, case 5), briefed with both rejections in the user's words.
- **Approval**: build tasks start only after the user approves. The board records `design <name> approved by user <time>: <url>`; the UI spec and every build task's notes carry that URL and the path of its source in `$TEAM_WS/design/<name>/`, so later changes and `REAL-12` compare against it.
- **Unattended**: a design is settled while the user is present; the build of its screens waits for the approval.

## 5. After approval: screens on a fake adapter
- **Build the approved design in the project's own frontend**: when the project has a runnable frontend (profile dev / build commands; a new project runs its scaffold task first), the screens are real code in the project's framework and conventions — on the feature branch — with every page of the inventory, every state that matters and every preset the request names. Data comes through a **fake adapter**: an interface per data need (repository, service or store, in the project's pattern) with an in-memory implementation that serves the `DESIGN-6` content set. After the user checks the running screens, build tasks only swap the fake adapter for the real API client and add loading, error and permission handling — the screens are not rewritten. These tasks are reviewed like any code (reviewer, with design QA of the built UI against the approved design). A project with no runnable frontend keeps the Artifact as its design source. The same route applies when the user supplies a finished design (`ai-dev-team:technical-design` step 6k).
- **Fakes of existing endpoints come from real answers**: where the server already exists, the fake adapter returns responses captured from the running app (`curl` against the demo into fixture files beside the fakes), and a contract test checks the client's models against those fixtures.
- **Contract from the design**: when the API the screens need does not exist yet, the fake adapter's interface is the draft API contract. After the user approves the screens, the leader turns it into the plan's contract, a reviewer checks it against the server-side rules the screens cannot show (pagination and limits, `LIFE`, `QUERY`, `ABUSE`, `SEC-n`), the user hears about any change it forces on the screens, and then the server tasks build it. When the API already exists, the fake adapter implements the existing contract and the screens adapt to it.

## 6. `DESIGN` checks
1. **Inventory** — the product type, every page type and chrome region it needs, real content per screen and the visible assumptions were listed before drawing; the user confirmed the assumptions (and, for a new product, template or app, the whole list).
2. **Skills used** — `ai-dev-team:ui-ux-design` was loaded and `design-gate.md` and `authentic-design.md` were read; the notes name them.
3. **Artifacts only** — the design was shown only as a claude.ai Artifact published by the leader, revised in place at one URL; without the `Artifact` tool the design task stopped and the user was told, with nothing drawn elsewhere; no design draft went into the app's source tree.
4. **Rules hold** — the design passes `REAL` and `EASE` and, for phone-sized screens, `COMPACT`; the developer's notes hold its self-check per §6.
5. **Approved before build** — the user had the link before being asked, and no build task of the design's screens started before the board recorded `approved by user` with the URL; the UI spec and build tasks' notes carry the URL and the source path.
6. **One content set** — every design of one product draws from one content set (names, categories, items, amounts), built from the product's real data where it exists, recorded with the inventory and reused as the seed data.
7. **Drawn in UI design mode** — the design came from a developer in UI design mode under this gate, never from the leader, inside brainstorming or as code injected into a running page.
8. **Taste and platform** — the user's references and `design_taste` are followed; native-app designs follow the platform design system and adaptive layouts for every size tier; the palette has primary, accent, semantic and neutral colours with checked contrast.
9. **Licensed images and fonts** — photos and fonts came from the project, the user, or official open-licence sources with `CREDITS.md`; no scraping, no faked `User-Agent`.
10. **Screens on a fake adapter** — with a runnable frontend, the approved design was built in the project's frontend on a fake adapter before the wiring task, fakes of existing endpoints from captured answers.
11. **Terminal UIs stay in the terminal** — for a product that runs inside a terminal (a TUI, a CLI with screens), no Artifact or browser page is made: when a design is needed, it is shown as ANSI renders `cat`-able in the user's terminal at the profile's sizes, or as the app's own snapshot output; a change to an existing TUI screen skips the design step — the developer builds it, design QA runs on the built app's snapshots, and the user sees the real build — unless the user asks for options first.
