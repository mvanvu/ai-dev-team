# T33: close the leftovers of the hold guard (COST-36)

The user wants this guard strict and asked why the leftovers were not fixed. Work in tools/team_tool/guard/holds.py and its callers; tests first. Background: 04_dev_T32.md, brief-T32.md, brief-T32-round1.md. The review's probes are copied to qa-artifacts/T33/ (fresh.py, combo.py, full.py, texts.json; adjust their paths).

1. A mention of run-heavy.sh or the queue lifts a hold for somebody's measuring. Must be refused: "Another session is measuring, hold all tests until it is done, then use run-heavy.sh." The excuse applies only when the reason is a busy machine.
2. An agent's final report is not judged: check SubagentHandback (matcher) and, if the hook gives the text, SubagentStop. A report that says its tests were held for a quiet machine or another's measuring is refused once, with the fix to queue them now; it may never loop or lose a report.
3. Must be refused: "Give the measurement the whole machine." / "We take turns: you measure first, then I run my tests." and the other rare holds that fresh.py still prints as passing.
4. Must pass: "The benchmark is running; stop the build containers when it ends." / "Máy đang bận 60 %, test đang chờ duyệt." (waits for approval) / "The agent is measuring contrast. Run no tests, qc does that." / "The machine is reserved in no way; run now."
5. Silent waiting has no text to judge. Look for a cheap signal at the leader's turn end or checkpoint (a developer reported DONE-UNTESTED, or notes say tests not run, and run-heavy.sh --status shows no run of this project and load under the gate). Only if it is reliable; else say in the notes why not.
Every earlier HOLDS and PASSES case and the transcript replay stay right.
