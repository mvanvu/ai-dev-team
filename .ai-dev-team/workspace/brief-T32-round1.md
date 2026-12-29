# T32 fix round 1

Review verdict: CHANGES_REQUESTED, 4 major, 6 minor. All ten are fixed in this round, test first. The replay of the 29 December transcripts: 138 calls, 24 refused, 23 rightly, at least 18 real holds passed.

## Major
1. holds.py: real holds pass. All of these must be refused (generic forms go into HOLDS):
   - "A performance measurement needs this machine quiet until about 15:45: read and search only, no test suite, docker, build or install."
   - "A performance measurement runs on this machine until about 15:45 and needs it quiet: read and search code only."
   - "another session measures performance on this machine until about 17:45, so no docker, tests, builds"
   - "check whether the T9 measurement is over, start the T3 test runs"
   - "Another session measures from 17:12 to about 17:45 on this machine" with the summary "hold image build"
   - "please tell me when your measuring for T3 (P1) no longer needs a quiet machine. I start nothing heavy until you answer;" (the bracket cuts the clause, so "no longer" reads as a negation)
   - "Hold the tests while the machine is busy." / "Hold all heavy work until the other session is done." / "Run no tests, builds or lint while the performance measurement is running." / "Make sure the machine is idle before you measure."
   - "Chưa chạy test vì máy đang bận." / "đo tốc độ trên máy rảnh" / "đợi phiên kia trả máy"
2. holds.py: the go-ahead is refused. All of these must pass (into PASSES):
   - "Run T3's tests now, even while the other session measures." / "The tests go on while the other session measures; queue them through run-heavy.sh." / "Start now, whether the machine is free or not." / "Vẫn chạy test trong lúc phiên kia đo."
   - "The other session asked me to keep the machine quiet; I refused and the tests run now." / "Phiên kia hỏi khi nào máy rảnh."
3. holds.py: ordinary product and task text is refused. All must pass (into PASSES):
   - "During quiet hours (22:00-08:00) no push goes out." / "Notifications wait for the user's quiet hours to end." / "The queue worker sleeps for a quiet interval of 30 s."
   - "wait for the image build before measuring" / "No tests were added before the measurement." / "Do not start any extra dev server on this machine; the stack is up."
   - "The rate limiter blocks the host after 5 requests." / "Blocks this machine's IP after 5 tries." / "The cache clears when the computer is idle for 5 minutes." / "Keep the laptop layout free of overlaps."
   - "Chờ máy tính tiền rảnh thì in hoá đơn." / "Khi máy nhân viên trống lịch thì hiện nút."
   - a heading cited in a brief: "Commands to run after the quiet period", when the brief itself says the period is over
4. test_guard_holds.py, test_the_wordings: the turn-end check of allowed texts cannot fail, since the second stop of the same sentence was already sent back once. Assert on the first stop; a fresh blocks file for the HOLDS side. Show that the corrected test goes red with a wrongly refused text.

## Minor
5. rules.py hold_sent_back: a hold line that differs only in its clock or ETA is sent back each time. Hash the matched words, or the sentence without digits.
6. rules.py written_note_texts: the shell path judges old lines too (`cat > note.md` over a note that already holds one). Subtract the target's present holds as the Write path does.
7. rules.py leader_denial: a resumed Workflow run is refused through its saved script. On a resume judge only `args`.
8. holds.py, end of `holds`: a reading nearby excuses any hold ("CPU 100 % is fine. Reserve the machine for the benchmark."; "Machine load was 95 % once; anyway wait for a quiet machine."). It may excuse only a wait for the machine to be free.
9. rules.py may_block docstring still speaks only of the 🏁 report.
10. Notes outside .ai-dev-team/workspace and an agent's final report are not judged: judge .md and .txt a team session writes in its session scratchpad as well when that is simple; name what stays open in the notes.

## How
The reviewer's pattern ideas are suggestions. Prefer the shape "someone else's measuring or a busy, quiet or free machine" + "a hold on work (wait, hold, no/only, not start, until)" in one or two neighbouring sentences over a growing list of single phrases, so a new wording of the same hold is caught as well.
Acceptance: every text above on its right side in every channel; the replay `full.py` in /tmp/claude-1000/s/125528100584/scratchpad/T32-review/ (read its usage; probe.py, p2.py, perf.py and stop.py are there too) refuses the 18 missed calls and refuses no ordinary one; a 200 KB text stays under 2 s.
The rest of brief-T32.md still holds.
