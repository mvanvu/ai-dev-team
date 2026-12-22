---
name: project-measure-compact-run
description: pending — compare real-run token use before/after the 1.0.52/1.0.53 compaction on the next dev-team run
metadata:
  type: project
---

On 2026-12-09 the plugin was compacted (1.0.52) and the leader gates were split out of `rule-packs.md` (1.0.53).

Static context loaded per role, before (facf5ed) → after, in bytes:
- leader: 222k → 188k
- developer: 85k → 58k
- reviewer: 83k → 60k
- qc: 94k → 69k

**Why:** the user wants proof that the compaction makes runs faster and cheaper, not only smaller on disk.

**How to apply:** after the next dev-team run on 1.0.53 or later (media-management is the first candidate), compare its tokens and turns per agent with a comparable task from an earlier run: `rule-checks.sh run-cost <repo> <since>` (1.0.54) gives both runs' tables from the transcripts. 1.0.54 cut the leader's static context further on light-tier and follow-up routes (SKILL −10 KB, gates −5 KB). Report the result, then delete this memory. Related: [[feedback-keep-plugin-compact]].
