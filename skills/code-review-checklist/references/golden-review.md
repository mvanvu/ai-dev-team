# Golden and snapshot review

Pack `GOLDEN`, verified by the reviewer, for any task that regenerates or changes golden or snapshot images (Flutter, native, web visual tests).

## 1. Checks
1. Changed goldens are looked at: a task that regenerated golden or snapshot images lists every changed image in its notes with one line on why it changed (`git diff --name-only -- '*.png'` against the task base). The reviewer runs `python3 $TEAM_BIN/golden-diff.py --base <task base> --expect-unchanged '<globs of images the task must not change>'`, which compares every changed image with its base, prints the changed share per image and writes one contact sheet per screen (old | new | changed pixels) under `$TEAM_WS/qa-artifacts/golden-diff/`; the reviewer opens every sheet and the full-size old and new image of each line flagged `UNEXPECTED`, `SIZE`, `OUTLIER`, `NEW` or `GONE` — never a sample of the pairs; a change the task did not intend — another screen or element moved, a tile or card that changed shape, a cut or wrapped label — or a changed image missing from the list is a `major` finding. A golden test that passes proves only that the image matches what was regenerated.
