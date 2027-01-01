# Native-feel interactions for the PWA

Goal: the PWA feels like a native phone app: instant touch feedback, gesture navigation, 60fps motion, no layout jank, content visible at launch (even offline). The rules are the numbered checks in §11; the other sections say how.

## Contents
1. Library stack
2. Where the libraries live (architecture rules)
3. Navigation & page transitions
4. Gestures
5. Sheets, toasts, overlays
6. Lists & scrolling
7. Perceived performance (data, skeletons, prefetch)
8. Touch & platform CSS baseline
9. Device APIs & haptics
10. Motion tokens in templates
11. Performance budget & verification
12. Rendering performance in Vue / React

## 1. Library stack

| Need | Vue 3 | React |
|---|---|---|
| Animation, springs, drag, layout animation | `motion-v` (Motion for Vue) | `motion` (`motion/react`) |
| Gestures (drag, pan, swipe) | `motion-v` drag/pan + `@vueuse/core` (`usePointerSwipe`, `useScrollLock`) | `motion` drag/pan (default); `@use-gesture/react` only for a gesture Motion cannot express |
| Page transitions | View Transitions API + Vue Router hook | View Transitions API + React Router / TanStack Router |
| Bottom sheet / drawer | core `UiSheet` = Reka `Dialog` + `motion-v` drag | core `UiSheet` = Radix `Dialog` + `motion` drag |
| Toasts | `vue-sonner` | `sonner` |
| Virtualized lists | `@tanstack/vue-virtual` | `@tanstack/react-virtual` |
| Data tables (column visibility, selection, manual sort) | `@tanstack/vue-table` (inside `UiDataList`) | `@tanstack/react-table` (inside `UiDataList`) |
| Server state, optimistic UI, cache | `@tanstack/vue-query` | `@tanstack/react-query` |
| Persist query cache (instant offline launch) | `@tanstack/query-persist-client-core` + `@tanstack/query-async-storage-persister` + `idb-keyval` | `@tanstack/react-query-persist-client` + `@tanstack/query-async-storage-persister` + `idb-keyval` |
| Haptics | `@capacitor/haptics` (§9) | same |
| Icons & iOS splash screens | `@vite-pwa/assets-generator` | same |

Before adding a library, check it is maintained (releases, issue activity) and its bundle cost; `vaul`, `vaul-vue` and `@use-gesture/react` come in only after that check. Do **not** add full UI kits with their own look (they break template swapping) or scroll-hijacking / smooth-scroll emulators.

## 2. Where the libraries live

- Interaction libraries are used **only inside `src/ui/core/` and template shells**. Features use core components (`UiSheet`, `UiPullToRefresh`, `UiSwipeAction`, `UiVirtualList`, `UiToaster`, `UiPage`), never the libraries (lint rules in `architecture.md` §7).
- Motion values (durations, easings, spring stiffness/damping) come from the active template (§10).
- Exception: features use TanStack Query directly through composables/hooks in `src/features/**/api/` (data, not UI).

## 3. Navigation & page transitions

- Route changes use the **View Transitions API** (Chromium, Safari 18+), direction-aware per `FEEL-5`: set `data-nav-direction` on `<html>` before starting the transition and style `::view-transition-old/new(root)` from the template.
- Shared elements (list thumbnail → detail header): `view-transition-name` on both.
- Going back keeps page state alive (§12) and restores scroll (`FEEL-6`) with `behavior: 'instant'` (§8's `scroll-behavior: smooth` would animate it).
- iOS-style edge swipe-back inside the app (not in Safari, which has its own): `UiPage` listens for a pointer swipe starting within 20px of the left edge, drives the page translate with the finger via motion values and calls `router.back()` past a threshold.

Vue Router example:
```ts
let finishTransition: (() => void) | null = null

router.beforeResolve((to, from) => {
  if (!document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  document.documentElement.dataset.navDirection = isBack(to, from) ? 'back' : 'forward'
  // Pending until afterEach has rendered the new route, so it is captured as the "new" snapshot.
  return new Promise<void>((resolveGuard) => {
    document.startViewTransition(() => new Promise<void>((done) => {
      finishTransition = done
      resolveGuard()
    }))
  })
})

// afterEach also runs on failed navigations, so a pending transition never hangs.
router.afterEach(async () => {
  await nextTick()
  finishTransition?.()
  finishTransition = null
})
```

## 4. Gestures

| Gesture | Core component | Rule |
|---|---|---|
| Pull to refresh | `UiPullToRefresh` | `pull-to-refresh.md` |
| Swipe actions on list rows | `UiSwipeAction` | Reveal actions with drag; snap open/closed with spring; full swipe = primary action with haptic |
| Drag to dismiss sheet | `UiSheet` | Velocity-aware dismissal; snap points |
| Edge swipe back | `UiPage` | §3 |
| Long press | `UiPressable` | 450–500ms, haptic on trigger, cancels on move > 10px |

Every gesture uses pointer events (except `UiPullToRefresh`, `pull-to-refresh.md` §5) and meets `FEEL-7`, `FEEL-8` and `FEEL-9`.

## 5. Sheets, toasts, overlays

- On mobile prefer bottom sheets over centered modals for actions and pickers; `UiDialog` may be a sheet below `md` and a dialog above.
- Sheets: snap points, drag handle, background scale/dim from the template; content scrolls without dragging the sheet (drag only from handle/header or with content at the top).
- One `UiToaster` in the shell, above the bottom nav and safe area; swipe to dismiss.
- Lock body scroll while an overlay is open (`useScrollLock` or the primitive's lock).

## 6. Lists & scrolling

- Virtualize any list that can exceed ~100 rows (`UiVirtualList`).
- Native momentum scrolling only; never `preventDefault` on touchmove for scroll containers (except `UiPullToRefresh` while its direction lock is vertical at `scrollTop` 0, `pull-to-refresh.md` §5).
- `scroll-snap` for carousels/tabs; `content-visibility: auto` for long non-virtualized sections; `position: sticky` headers, not scroll listeners.
- Infinite scroll: `IntersectionObserver` + TanStack Query `useInfiniteQuery`.

## 7. Perceived performance

- **Instant launch**: persist the query cache to IndexedDB; render cached data at once and revalidate in the background.
- **Optimistic updates** for user actions (like, toggle, reorder, move to trash with an undo toast): the UI responds in the same frame as the tap. Which actions confirm and which offer Undo: `ai-dev-team:technical-design` → `references/record-lifecycle.md` §2.
- **Skeletons** matching the final layout (no spinners for content areas); reserve image space (`aspect-ratio`, width/height).
- **Prefetch** the likely next route's code and data on link visibility or touchstart; split code per route.
- Images: responsive `srcset`, `loading="lazy"` below the fold, `decoding="async"`, modern formats.

## 8. Touch & platform CSS baseline (in the template's base styles)

```css
html { -webkit-tap-highlight-color: transparent; text-size-adjust: 100%; }
/* Installed PWA and native shell only — an ordinary browser tab keeps the browser's own pull to refresh (pull-to-refresh.md §4). */
@media (display-mode: standalone) { html, body { overscroll-behavior-y: none; } }
html[data-shell='native'], html[data-shell='native'] body { overscroll-behavior-y: none; }  /* set by the platform helper in Capacitor */
button, a, [role='button'] { touch-action: manipulation; }
button, [role='button'], [role='tab'], nav a { user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }  /* interactive chrome only */
:where(button, [role='button']):active { transform: scale(0.97); transition: transform var(--motion-press, 80ms) ease-out; }
input, textarea, select { font-size: max(16px, 1rem); }  /* prevents iOS zoom on focus */
html { scrollbar-gutter: stable; scroll-behavior: smooth; }
@supports not selector(::-webkit-scrollbar) { * { scrollbar-width: thin; scrollbar-color: var(--scrollbar-thumb) transparent; } }  /* themed scrollbars, REAL-10; Chromium 121+ ignores the ::-webkit-scrollbar rules once these standard properties are set, so only Firefox gets them and Chromium and Safari keep the hover thumb */
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-thumb { background: var(--scrollbar-thumb); border-radius: 8px; }
::-webkit-scrollbar-thumb:hover { background: var(--scrollbar-thumb-hover); }
::-webkit-scrollbar-track { background: transparent; }
.sheet, .panel, [data-scroll-inner] { overscroll-behavior: contain; }
[data-scroll-row] { overflow-x: auto; overscroll-behavior-x: contain; }  /* UiScrollRow, compact-layout.md §2 */
@media (pointer: coarse) { [data-scroll-row] { scrollbar-width: none; } [data-scroll-row]::-webkit-scrollbar { display: none; } }
.app-shell { min-height: 100dvh; padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left); }
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  *, ::view-transition-group(*) { animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; }
}
```
- Disable text selection and the iOS callout (`-webkit-touch-callout: none`) only on interactive chrome, never on content.
- Forms: each field sets `inputmode` for its data (`numeric`, `decimal`, `tel`, `email`, `url`, `search`), `enterkeyhint` (`next` until the last field, then `done` or `send`; `search` on a search box) and `autocomplete`. IDs, phone numbers and codes take `inputmode="numeric"` with a `pattern`, never `type="number"` (drops leading zeros, adds a spinner).
- The keyboard never hides a form's or sheet's primary action: `interactive-widget=resizes-content` in the viewport meta (Safari ignores it) plus a `visualViewport` resize listener that lifts the action bar by `innerHeight - visualViewport.height - visualViewport.offsetTop` (0 where the meta already resized the page); the listener stays off in the native shell (`html[data-shell='native']`), which lifts it per `capacitor-native-feel.md` §4.
- `index.html`: `viewport-fit=cover` in the viewport meta, `apple-mobile-web-app-capable`, `apple-mobile-web-app-status-bar-style`, iOS splash `apple-touch-startup-image` links (`@vite-pwa/assets-generator`).

## 9. Device APIs & haptics

Wrap each in `src/native/` with feature detection and a no-op fallback:
- `haptics.impact('light' | 'medium')`, `haptics.selection()` → `@capacitor/haptics` in the native shell, no-op on the web (installed PWA included). Use on: toggle, snap, long-press trigger, pull-to-refresh threshold, destructive confirm.
- Web Share (`navigator.share`) / `@capacitor/share`.
- Badging API (`navigator.setAppBadge`) for unread counts.
- Screen Wake Lock for scanning/reading flows.
- Network status → offline banner / offline screen, automatic reconnect and queued mutations: `connectivity.md`.

## 10. Motion tokens in templates

Extend the `UiTemplate` contract (`architecture.md`):
```ts
export interface UiMotion {
  durations: { press: number; fast: number; base: number; slow: number } // ms
  easing: { standard: string; emphasized: string; exit: string }          // CSS easing strings
  spring: { stiffness: number; damping: number; mass: number }            // for drag release / sheets
  pageTransition: 'slide' | 'fade' | 'none'
}
export interface UiTemplate { name: string; recipes: UiRecipes; shells: { /* … */ }; motion: UiMotion }
```
Shipped templates set `fast` and `base` to 150–220 ms with an ease-out `standard` curve; only `slow` (sheets, route changes) goes past that, never beyond ~400 ms. These bound CSS transitions, not springs or the long-press hold. Templates also expose durations/easings as CSS variables (`--motion-fast`, `--motion-ease-standard`, …) for CSS and view-transition styles. Core components read springs/durations from `useTemplate().motion`.

## 11. Performance budget & verification

1. Animate only `transform` and `opacity`; never layout properties (`top`, `height`, `width`) on mobile.
2. Mid-range Android targets: INP < 200ms, CLS < 0.1, LCP < 2.5s, no dropped frames during transitions in the DevTools Performance panel (CPU throttling 4x). The device part is `n-a` with the reason without a real device; the throttled run still applies.
3. Initial JS for the first route ≤ ~170KB gzipped; lazy-load routes and heavy libraries (charts, editors, maps).
4. Verify on real devices (iOS Safari standalone, Android Chrome installed PWA, Capacitor builds): no conflict with system gestures, keyboard doesn't cover focused inputs, safe areas correct in both orientations, reduced motion respected. `n-a` with the reason without a real device.
5. Route transitions are direction-aware (push slides in from the right, back slides out to the right, tab switch cross-fades) and become an instant switch when unsupported or under `prefers-reduced-motion: reduce`.
6. Going back restores the previous page's scroll position and state without a refetch flash.
7. Drag gestures follow the finger 1:1 through `transform` and hand off to a spring with the release velocity.
8. Every gesture has a non-gesture alternative (button or menu item) reachable by keyboard and screen reader.
9. Every custom gesture surface sets `touch-action` for its axis (e.g. `pan-y` on horizontally swipeable rows), so native scrolling still works.
10. Every navigation level (menus, submenus, tabs, drawers) is reachable at every width tier by pointer or touch and by keyboard, tested with nested items in the seed data; a level hidden at one width has another way in there.
11. A page restored from the back/forward cache (`pageshow` with `event.persisted`) restarts its polling or live updates, re-enables controls left busy and refreshes possibly stale data; a page that may hold stale data after Back does this on every `pageshow`.
12. Selecting a chip, tab or filter changes no element's size and moves none of its siblings (counts sit in fixed-width slots, empty options are marked disabled, not hidden); filtering keeps the scroll position. The verifier measures chip boxes and `scrollY` before and after each selection.

## 12. Rendering performance in Vue / React

Applies to every build, most of all inside a WebView (`capacitor-native-feel.md`).

**Both frameworks**
- Gesture and animation values never go through framework state: drive `transform` from Motion values (`useMotionValue` / `useTransform`) so `pointermove` causes zero re-renders; commit to state only on release.
- No main-thread task over 50ms during interaction: move parsing, sorting, diffing, crypto and image processing to a Web Worker (`comlink`); split the rest with `scheduler.yield()` (feature-detected, fallback `setTimeout(0)`).
- `touchstart`/`touchmove`/`wheel`/`scroll` listeners are `{ passive: true }` (except `UiPullToRefresh`'s `touchmove`, `pull-to-refresh.md` §5); no scroll listeners for layout effects (`position: sticky`, `IntersectionObserver`, CSS scroll-driven animations).
- `will-change: transform` only while animating or dragging, removed afterwards (permanent layers exhaust WebView GPU memory on low-end Android).
- Search/filter inputs update at once and defer the expensive result (debounce or deferred value); never re-filter a large list synchronously per keystroke.
- Stack pages and tabs stay alive (instant back and tab return, scroll kept, no refetch): Vue `<KeepAlive :max="N">` around `<RouterView>`; React `<Activity mode="hidden">` (React 19.2+) or list routes kept mounted.

**Vue 3**
- Large or external objects (API collections, map/chart/editor instances) live in `shallowRef` or are wrapped with `markRaw`.
- `v-memo` on rows of long non-virtualized lists; `v-once` for static content; stable `:key`s.
- No inline object/array/function props in hot lists (each render re-renders the child); hoist or use `computed`.
- `computed` over methods in templates; no `deep: true` watchers on large structures.
- Pinia: big collections in `shallowRef` state or the TanStack Query cache, not deeply reactive state.

**React**
- Enable the React Compiler (`babel-plugin-react-compiler`); without it, `memo` list rows and stabilize callbacks/objects passed to them.
- `useTransition` / `useDeferredValue` for filtering, tab switches and other non-urgent updates.
- Fast-changing shared values do not go in React Context; use a store with selectors (`zustand` or `useSyncExternalStore`) or keep them local.
- Colocate state with its user; lift only what must be shared.
