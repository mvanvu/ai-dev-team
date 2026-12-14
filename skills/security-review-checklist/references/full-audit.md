# Full security audit

For "audit / pen-test the codebase", a full or end-to-end security review, or an audit report. A task review stays on the checklist in `SKILL.md` and opens §4 here only to go deeper on one class.

## 1. Rules of engagement
- State the scope first (repo, paths, subsystem, diff) and the depth. Anything not examined is `out_of_scope`, never "fine"; a scoped pass is reported as partial coverage.
- Target source is read-only. Target code runs only isolated: no external network, dummy users, data and secrets, writes in a scratch folder, bounded time, no installs or downloads. Nothing live, shared or third-party is probed, loaded, fuzzed or scanned.
- Prove a defect with the smallest effect that shows it (a wrong return value, a dummy record read across tenants). Without isolation, do not run it: `needs_validation` with a safe plan.

## 2. What counts
A finding names who (the lower-trust principal), what they send or do, the control that fails, the boundary crossed, whose data or resource is hit, and the result. Not findings: a missing best practice with no victim (a hardening note), self-impact or intended same-user power, a guessed deployment behaviour, a crash with no stated damage. Never inflate (a crash is not code execution); one root cause is one record.

A deployment control outside the repo (proxy, CDN, IAM, broker ACL, headers) that decides the case is neither assumed present nor absent: `needs_validation`, naming the missing fact.

| State | Meaning | Severity |
|---|---|---|
| `confirmed` | traced in source, shown locally, and survived a second reviewer's attempt to refute it | yes |
| `needs_validation` | grounded in source, blocked on one named fact; carries a safe check the owner can run | no |
| `rejected` | disproved; kept with the reason | no |

Severity: **critical** — an unauthenticated actor gets code execution, the whole data store or any account. **high** — a control fully defeated with real consequences (auth bypass, cross-tenant read or write, stored XSS against others, authenticated code execution, unauthenticated stop of a shared service). **medium** — a real boundary crossed with limited reach or unusual preconditions. **low** — non-secret internals, or much effort for little. When the concrete damage cannot be stated, rate lower.

## 3. Steps
1. **Map** without running anything, with `file:line`: entry points (HTTP, RPC, messages, files, CLI, config, CI, cloud events, model input, deep links, IPC), principals and how each authenticates, authorization and tenant scope, privilege changes, revocation and recovery, sinks; which controls live outside the repo; offline tests usable for proof.
2. **Coverage table**: surface × boundary × class (§4). Every cell ends `covered`, `candidate`, `needs_validation`, `blocked`, `deferred` or `out_of_scope` — none dropped silently.
3. **Hunt** each cell from an invariant: the principal and what it controls → the control that should stop it → every path after that control (sibling, legacy, batch, retry, cancel, error, migration routes to the same effect; compare controls for equivalence, not presence) → edge input (empty, zero, negative, max, duplicate, odd encoding, stale, revoked, reordered, concurrent, dependency down). A high or critical root cause → search its variants.
4. **Refute**: a fresh reviewer who did not raise the candidate tries to disprove it from source and local evidence.
5. **Gaps**: list what the plan missed; hunt it or mark it `deferred` with the reason.
6. **Report** (§5).

## 4. Classes to hunt beyond the checklist
- **Access depth** — a second path to the same change with a weaker check; a body field overriding scope; batch, export and import skipping per-item checks; search, filter, sort, counts and autocomplete as oracles; enumeration through errors, sizes or timing; preview tokens opening more than one item; derived copies (indexes, caches, logs, analytics, backups, replicas) without the source's access rules; soft-deleted or revoked items still usable; restore or import setting owner, tenant or role.
- **Logic and state** — steps skipped, repeated, reversed or replayed; check-then-act (double spend, lost update); negative, zero or overflowing amounts; expiry, clock and time-zone edges; behaviour when config is missing, a flag is off, a dependency is down or a migration is half done; one component's guarantee versus what the next assumes (truncation, normalization); second-order use (a name becomes a path, a string a URL, regex or template); scopes that grow after refresh or role change.
- **Web and identity** — request smuggling, cache poisoning, private answers cached, untrusted `Host` and forwarded headers in links or routing; CSRF on every cookie-authenticated change; sessions rotated on login, MFA and impersonation, killed on logout, password change and disable; JWT signature, pinned algorithm and key, `exp`/`aud`/`iss`, `kid`/`jku` untrusted; OAuth exact `redirect_uri`, `state`, PKCE, nonce; SAML signs the element it uses; MFA changes need re-authentication, step-up bound to its action, account linking only by verified email, reset tokens single-use, short-lived and bound, no host-poisoned links; API keys scoped and never in URLs or logs; certificate identity is not the app user.
- **Browser** — DOM XSS from URL, storage, `postMessage` or API data into HTML sinks; DOM clobbering, prototype pollution; `postMessage` and WebSocket origin checks; CORS reflecting origins with credentials; service-worker scope and caches serving another user or after logout; tokens in web storage; `window.opener`, clickjacking, open client-side redirects, cross-site state oracles.
- **Availability** (bounded local proof only; `automated-abuse.md`) — catastrophic regex, decompression and nesting bombs, one request fanning out; unbounded buffers or pages, work that continues after cancel; costly work before auth, quotas that multiply per key or route, one tenant starving shared pools; poison messages, retry storms, fail-open recovery.
- **AI and agents** — instructions hidden in retrieved content; memory or context shared across users; user text posing as system text; model-made tool arguments reaching SQL, shell, paths or URLs; an agent with more power than the requester; confirmation not bound to the final action; unbounded loops or spend; sub-agents and tool servers holding broad credentials, same-name tool confusion, tool descriptions trusted as policy; model output rendered unsanitized (data sent out through links or images); prompt and secret extraction.
- **Messaging and RPC** — sender and receiver disagreeing on framing; unknown values taking a privileged branch; envelope identity differing from payload identity; middleware missing on some methods, auth once per stream instead of per item; topics readable or writable across tenants; secrets in dead letters; anyone sending control messages; no idempotency, out-of-order delivery, ack and commit in the wrong order; webhooks without signature, timestamp and replay check.
- **Supply chain and CI** — dependency confusion, look-alike names, unpinned or mutable inputs, install scripts; fork pull requests running with secrets; injection from PR titles and branch names; caches shared between trusted and untrusted jobs; the released artifact not the reviewed one; release without approval; updates that allow rollback or substitution.
- **Cloud** — roles wider than the workload, cross-account trust without conditions, authorization from labels a tenant can set; admin, metrics or internal services reachable, forgeable identity headers, metadata endpoints through SSRF; privileged containers, host mounts, the runtime socket, cluster-wide tokens; an overlay that disables a control, secrets in images or state files; public buckets, broad signed URLs, unverified event sources, edge and origin assuming different things.
- **Desktop, mobile, IPC** (with MASVS in `SKILL.md`) — URL schemes another app can claim, deep links doing sensitive actions without confirmation, login handoff to the wrong app; webview bridges open to any page, file access on; IPC and exported components that do not check the caller; privileged helpers trusting the caller or writable paths; data and pending actions surviving logout or account switch.
- **Native memory** (C/C++, unsafe Rust, parsers, FFI) — bounds, integer overflow and truncation, uninitialized data; use-after-free, double free, type confusion, races and TOCTOU; ownership or layout mismatches across FFI; library search-order hijack, unsigned plugins; device and syscall interfaces without authorization, double fetch.
- **Quick wins, then odd corners** — hardcoded or seed credentials, reachable debug, admin, metrics or env routes, committed keys, `eval` on input, cookie flags, stack traces in answers (trace the impact before reporting); then legacy, fallback and experimental code, routes the UI never calls, undocumented parameters, features never meant to combine, secrets removed but still in git history, code no test covers.

## 5. Report
`$TEAM_WS/security-audit/REPORT.md` (or the user's path), written only after step 5 (Gaps):
1. Scope, commit (clean or dirty), depth and coverage — never implying the target was exhausted.
2. Confirmed findings, most severe first, in the `SKILL.md` finding format plus the conditions, a safe local reproduction with dummy data, the fix at the last trusted decision point and a regression test.
3. `needs_validation` items: the hypothesis, the missing fact, the owner's safe check.
4. Hardening notes, apart from findings.
No live-probe steps and no real credentials in the report.
