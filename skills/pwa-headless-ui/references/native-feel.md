# Native-feel interactions for the PWA

Goal: the PWA should feel like a native app on a phone — instant feedback on touch, gesture-driven navigation, smooth 60fps motion, no layout jank, content visible immediately on launch (even offline). The numbered checks in §11 are the rules; the sections before them say how.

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
| Gestures (drag, pan, swipe) | `motion-v` drag/pan + `@vueuse/core` (`usePointerSwipe`, `useScrollLock`) | `motion` drag/pan (default); `@use-gesture/react` only if a gesture Motion cannot express |
| Page transitions | View Transitions API + Vue Router hook | View Transitions API + React Router / TanStack Router |
| Bottom sheet / drawer | core `UiSheet` = Reka `Dialog` + `motion-v` drag (default) | core `UiSheet` = Radix `Dialog` + `motion` drag (default) |
| Toasts | `vue-sonner` | `sonner` |
| Virtualized lists | `@tanstack/vue-virtual` | `@tanstack/react-virtual` |
| Data tables (column visibility, selection, manual sort) | `@tanstack/vue-table` (inside `UiDataList`) | `@tanstack/react-table` (inside `UiDataList`) |
| Server state, optimistic UI, cache | `@tanstack/vue-query` | `@tanstack/react-query` |
| Persist query cache (instant offline launch) | `@tanstack/query-persist-client-core` + `@tanstack/query-async-storage-persister` + `idb-keyval` | `@tanstack/react-query-persist-client` + `@tanstack/query-async-storage-persister` + `idb-keyval` |
| Haptics | `@capacitor/haptics` (§9) | same |
| Icons & iOS splash screens | `@vite-pwa/assets-generator` | same |

Before adding a library, check it is maintained (recent releases, open issue activity) and its bundle cost; sheets and gestures build on Motion, and `vaul`, `vaul-vue` or `@use-gesture/react` come in only after that check. Do **not** add: full UI kits that impose their own look (they break template swapping), or scroll-hijacking libraries (e.g. smooth-scroll emulators) — native momentum scrolling on touch devices is already the best.

## 2. Where the libraries live

- Interaction libraries are used **only inside `src/ui/core/` and template shells**. Features get native feel by using core components (`UiSheet`, `UiPullToRefresh`, `UiSwipeAction`, `UiVirtualList`, `UiToaster`, `UiPage`), never by importing the libraries — enforced by the lint rules of `architecture.md` §7.
- Motion *values* (durations, easings, spring stiffness/damping) come from the active template (section 10), so a template can be snappy or calm without touching components.
- TanStack Query is the exception: features use it directly through composables/hooks in `src/features/**/api/` (it is data, not UI).

## 3. Navigation & page transitions

- Use the **View Transitions API** for route changes (supported in Chromium and Safari 18+), direction-aware per `FEEL-5`: set a `data-nav-direction` attribute on `<html>` before starting the transition and style `::view-transition-old/new(root)` from the template.
- Shared-element transitions (list thumbnail → detail header) via `view-transition-name` on both elements.
- Going back keeps page state alive (§12) and restores scroll (`FEEL-6`) with `behavior: 'instant'`, since `scroll-behavior: smooth` in §8 would animate it.
- iOS-style edge swipe-back inside the app (not in Safari, which has its own): `UiPage` listens for a pointer swipe starting within 20px of the left edge and calls `router.back()` past a threshold; drives the page translate with the finger via motion values.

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
| Edge swipe back | `UiPage` | See section 3 |
| Long press | `UiPressable` | 450–500ms, haptic on trigger, cancels on move > 10px |

Every gesture uses pointer events (the one exception is `UiPullToRefresh`, `pull-to-refresh.md` §5) and meets `FEEL-7`, `FEEL-8` and `FEEL-9`.

## 5. Sheets, toasts, overlays

- On mobile, prefer bottom sheets over centered modals for actions and pickers; `UiDialog` can render as a sheet below the `md` breakpoint and as a dialog above it.
- Sheets: snap points, drag handle, background scale/dim effect from the template, scroll inside the sheet without dragging the sheet (drag only from handle/header or when content is scrolled to top).
- Toasts: one `UiToaster` in the shell, positioned above the bottom nav and safe area; swipe to dismiss.
- Lock body scroll while an overlay is open (`useScrollLock` or the primitive's built-in lock).

## 6. Lists & scrolling

- Virtualize any list that can exceed ~100 rows (`UiVirtualList`).
- Native momentum scrolling only; never `preventDefault` on touchmove for scroll containers (the one exception: `UiPullToRefresh` while its direction lock is vertical at `scrollTop` 0, `pull-to-refresh.md` §5).
- `scroll-snap` for carousels/tabs; `content-visibility: auto` for long non-virtualized sections.
- Sticky headers with `position: sticky`, not scroll listeners.
- Infinite scroll via `IntersectionObserver` + TanStack Query `useInfiniteQuery`.

## 7. Perceived performance

- **Instant launch**: persist the query cache to IndexedDB; on start, render cached data immediately and revalidate in the background (stale-while-revalidate).
- **Optimistic updates** for user actions (like, toggle, reorder, move to trash with an undo toast) — the UI responds in the same frame as the tap. Which actions confirm and which offer Undo: `ai-dev-team:technical-design` → `references/record-lifecycle.md` §2.
- **Skeletons** matching final layout (no spinners for content areas); reserve space for images (`aspect-ratio`, width/height) to prevent layout shift.
- **Prefetch** the next likely route's code and data on link visibility or touchstart; split code per route.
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
- Forms: each field sets `inputmode` for its data (`numeric`, `decimal`, `tel`, `email`, `url`, `search`), `enterkeyhint` (`next` until the last field, then `done` or `send`; `search` on a search box) and `autocomplete`. IDs, phone numbers and codes take `inputmode="numeric"` with a `pattern`, never `type="number"`, which drops leading zeros and adds a spinner.
- The keyboard never hides a form's or sheet's primary action: `interactive-widget=resizes-content` in the viewport meta (Safari ignores it) plus a `visualViewport` resize listener that lifts the action bar by `innerHeight - visualViewport.height - visualViewport.offsetTop` (0 where the meta already resized the page); the listener stays off in the native shell (`html[data-shell='native']`), which lifts it as `capacitor-native-feel.md` §4 says.
- `index.html`: `viewport-fit=cover` in the viewport meta, `apple-mobile-web-app-capable`, `apple-mobile-web-app-status-bar-style`, iOS splash `apple-touch-startup-image` links (generated by `@vite-pwa/assets-generator`).

## 9. Device APIs & haptics

Wrap each in `src/native/` with feature detection and a no-op fallback:
- `haptics.impact('light' | 'medium')`, `haptics.selection()` → `@capacitor/haptics` in the native shell, no-op on the web (installed PWA included). Use on: toggle, snap, long-press trigger, pull-to-refresh threshold, destructive confirm.
- Web Share (`navigator.share`) / `@capacitor/share`.
- Badging API (`navigator.setAppBadge`) for unread counts.
- Screen Wake Lock for scanning/reading flows.
- Network status → offline banner / offline screen, automatic reconnect and queued mutations — see `connectivity.md`.

## 10. Motion tokens in templates

Extend the `UiTemplate` contract (see `architecture.md`):
```ts
export interface UiMotion {
  durations: { press: number; fast: number; base: number; slow: number } // ms
  easing: { standard: string; emphasized: string; exit: string }          // CSS easing strings
  spring: { stiffness: number; damping: number; mass: number }            // for drag release / sheets
  pageTransition: 'slide' | 'fade' | 'none'
}
export interface UiTemplate { name: string; recipes: UiRecipes; shells: { /* … */ }; motion: UiMotion }
```
The shipped templates set `fast` and `base` to 150–220 ms with an ease-out `standard` curve; only `slow` (sheets, route changes) goes past that, never beyond ~400 ms. These bound CSS transitions — springs and the long-press hold time are not animations. Templates also expose the durations/easings as CSS variables (`--motion-fast`, `--motion-ease-standard`, …) for CSS transitions and view-transition styles. Core components read springs/durations from `useTemplate().motion`.

## 11. Performance budget & verification

1. Animate only `transform` and `opacity`; never animate layout properties (`top`, `height`, `width`) on mobile.
2. Targets on a mid-range Android device: INP < 200ms, CLS < 0.1, LCP < 2.5s, no dropped frames during transitions in the DevTools Performance panel (CPU throttling 4x). The device part is `n-a` with the reason when no real device is available; the throttled DevTools run still applies.
3. Initial JS for the first route ≤ ~170KB gzipped; lazy-load routes and heavy libraries (charts, editors, maps).
4. Verify on real devices (iOS Safari standalone + Android Chrome installed PWA + Capacitor builds): gestures don't conflict with system gestures, keyboard doesn't cover focused inputs, safe areas correct in both orientations, reduced-motion respected. `n-a` with the reason when no real device is available.
5. Route transitions are direction-aware (push = slide in from the right, back = slide out to the right, tab switch = cross-fade) and become an instant switch when unsupported or under `prefers-reduced-motion: reduce`.
6. Going back restores the previous page's scroll position and state without a refetch flash.
7. Drag gestures follow the finger 1:1 through `transform` and hand off to a spring with the release velocity on release.
8. Every gesture has a non-gesture alternative (button or menu item) reachable by keyboard and screen reader.
9. Every custom gesture surface sets `touch-action` for its axis (e.g. `pan-y` on horizontally swipeable rows), so native scrolling still works.
10. Every navigation level (menus, submenus, tabs, drawers) is reachable at every width tier by pointer or touch and by keyboard, tested with nested items in the seed data; a level hidden at one width has another way in there.
11. A page restored from the back/forward cache (`pageshow` with `event.persisted`) restarts its polling or live updates, re-enables controls left busy and refreshes data that may be stale; a page that may hold stale data after Back does this on every `pageshow`.
12. Selecting a chip, tab or filter changes no element's size and moves none of its siblings (counts sit in fixed-width slots, empty options are marked disabled, not hidden); filtering keeps the scroll position. qc measures chip boxes and `scrollY` before and after each selection.

## 12. Rendering performance in Vue / React

These rules apply to every build and matter most inside a WebView (`capacitor-native-feel.md`).

**Both frameworks**
- Gesture and animation values never go through framework state: drive `transform` from Motion values (`useMotionValue` / `useTransform` in `motion` and `motion-v`) so `pointermove` causes zero component re-renders. Commit to state only on release.
- No task over 50ms on the main thread during interaction: move parsing, sorting, diffing, crypto and image processing to a Web Worker (`comlink`); split remaining long work with `scheduler.yield()` (feature-detected, fallback `setTimeout(0)`).
- Listeners for `touchstart`/`touchmove`/`wheel`/`scroll` are `{ passive: true }` (except the non-passive `touchmove` of `UiPullToRefresh`, `pull-to-refresh.md` §5); no scroll listeners for layout effects (use `position: sticky`, `IntersectionObserver`, CSS scroll-driven animations).
- `will-change: transform` only while an element is animating or being dragged, removed afterwards — permanent layers exhaust WebView GPU memory on low-end Android.
- Search/filter inputs: update the input immediately, defer the expensive result (debounce or a deferred value), never re-filter a large list on every keystroke synchronously.
- Stack pages and tabs stay alive so back navigation and tab returns are instant, keep scroll and do not refetch: Vue `<KeepAlive :max="N">` around `<RouterView>` (a cap bounds memory); React `<Activity mode="hidden">` (React 19.2+) or list routes kept mounted.

**Vue 3**
- Large or external objects (API collections, map/chart/editor instances) live in `shallowRef` or are wrapped with `markRaw`; deep reactivity on thousands of rows is the most common Vue slowdown.
- `v-memo` on rows of long non-virtualized lists; `v-once` for static content; stable `:key`s.
- Avoid inline object/array/function props in hot lists — each render creates a new value and re-renders the child; hoist them or use `computed`.
- `computed` over methods in templates; no `deep: true` watchers on large structures.
- Pinia: keep big collections in `shallowRef` state or in the TanStack Query cache, not in deeply reactive store state.

**React**
- Enable the React Compiler (`babel-plugin-react-compiler`) for automatic memoization; without it, `memo` list rows and stabilize callbacks/objects passed to them.
- `useTransition` / `useDeferredValue` for filtering, tab switches and other non-urgent updates so taps and typing stay responsive.
- Fast-changing shared values do not go in React Context (every consumer re-renders); use a store with selectors (`zustand` or `useSyncExternalStore`) or keep them local.
- Colocate state with the component that uses it; lift only what must be shared.
