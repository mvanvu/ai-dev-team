---
name: feedback-small-changes-in-five-minutes
description: A few small changes to the plugin take 5 minutes at most, from start to push; no padded ETA
metadata:
  type: feedback
---

A few small changes to this plugin are done, checked and pushed within about 5 minutes. The user has said this many times and does not want to repeat it.

**Why:** on 2026-12-29 a small batch took 18 minutes with an ETA of an hour; the time went into a developer with a large context, two review passes and two runs of the whole suite one after the other.

**How to apply:**
- Give the ETA from measured times (memory `history.md`, Durations), never with a margin added per step.
- Run the review and the whole suite at the same moment, the suite in eight parts at once (about 2.5 minutes); after a fix round, rerun only the parts that cover the changed files.
- Split unrelated points over developers with small contexts that work at the same time; never wait for one step when the next can start.
- Bigger work is named as such at the start, with its real time.
- Related: [[feedback-keep-plugin-compact]]
