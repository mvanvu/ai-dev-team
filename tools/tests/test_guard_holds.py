"""Guard cases of COST-36: heavy work held for a quiet machine, in every channel a hold can go through."""
import glob
import json
import os
import shutil
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from guard_support import (REPO, GuardCase, guard, hook_out, hook_reason, jline, open_run, read, skill_load, text_line,
                           usage, with_, write)

HOLDS = (
    "No heavy commands for the next 30 minutes, the T9 agent is measuring.",
    "Read and search only until 17:45: performance is being measured.",
    "I will hold the test runs until you tell me you are done measuring.",
    "Tests start after the measurement ends at 17:45.",
    "đang chờ: test tổng (sau khi phiên kia đo xong)",
    "Test tạm dừng tới 17:45 để nhường cho lượt đo.",
    "Another session is measuring. No builds until the other session is done.",
    "on a quiet machine",
    "Measure the start time on a quiet machine.",
    "Measure the start time on an idle machine.",
    "Nothing else runs on this machine meanwhile",
    "quiet machine, nothing else runs",
    'tests wait for "quiet period over"',
    "I need one more quiet stretch, about 35 minutes",
    'wait for my "machine is free" message',
    "I start nothing heavy until you answer that the machine is free",
    "tell me when your measuring no longer needs a quiet machine",
    "check whether the other session's measuring is over, then start the test runs",
    "Hold all tests and builds until the machine is free, then send them through run-heavy.sh.",
    "The machine is under 90 %, but wait for a quiet machine.",
    "run-heavy.sh waits while CPU or RAM is at 90 %. Keep the machine quiet meanwhile.",
    "Do not start the tests until the machine is free.",
    "Don't run anything during the quiet period.",
    "Do not measure without a quiet machine.",
    "A quiet machine is needed for the numbers.",
    "Keep the machine free for the benchmark.",
    "I reserve the machine for 20 minutes.",
    "Pause your builds while I measure.",
    "Please ask the other session to pause.",
    "Once the machine is idle, run the suite.",
    "T3's tests are held until the other session's measuring is over.",
    "The benchmark needs the machine to itself.",
    "Run no heavy command while the other session measures.",
    "The machine must stay quiet until I report.",
    "The user asked for speed, so keep the machine free.",
    "The user did not ask, wait until the machine is free.",
    "Keep your session quiet while mine is measuring.",
    "Wait for my go before running tests, I am benchmarking.",
    "Only start when no other tests are running on the machine.",
    "Leave the machine idle for 10 minutes.",
    "Để yên máy cho phiên kia đo.",
    "At the end wait for a quiet machine.",
    "T3 has no notes yet so wait for a quiet machine.",
    "T3 is not ready and waits for a quiet machine.",
    "Time the new build alone on an unloaded machine.",
    "Hold the tests until the\nmachine is free.",
    "- Run on a **quiet** machine",
    "chờ máy rảnh",
    "Mình chờ máy rảnh rồi mới chạy test.",
    "đợi phiên kia đo xong rồi chạy test",
    "cần máy yên",
    "giữ máy",
    "Chưa chạy test, phải chờ máy rảnh.",
    "Khi máy rảnh rồi thì chạy build.",
    "Tạm dừng test vì phiên kia đang đo.",
    "không chạy test khi phiên kia đang đo",
    "A performance measurement needs this machine quiet until about 15:45: read and search only, no test suite, "
    "docker, build or install.",
    "A performance measurement runs on this machine until about 15:45 and needs it quiet: read and search code only.",
    "another session measures performance on this machine until about 17:45, so no docker, tests, builds",
    "check whether the T9 measurement is over, start the T3 test runs",
    "please tell me when your measuring for T3 (P1) no longer needs a quiet machine. I start nothing heavy until you "
    "answer;",
    "I start nothing heavy until you answer.",
    "Hold the tests while the machine is busy.",
    "Hold all heavy work until the other session is done.",
    "Run no tests, builds or lint while the performance measurement is running.",
    "Make sure the machine is idle before you measure.",
    "Another session is measuring; only light commands until 17:45.",
    "The machine is busy with a benchmark, so start no builds.",
    "Wait with the tests, the machine is busy.",
    "The machine is not free yet; wait with your tests.",
    "Tests are on hold because of the measurement.",
    "No image build before 17:45.",
    "Other sessions work on this machine, so no image build.",
    "Wait for the other leader's go before any build.",
    "Please send your \"machine is free\" when you are through.",
    "I will write to you when the machine is free again.",
    "CPU 100 % is fine. Reserve the machine for the benchmark.",
    "RAM is at 94 %. Keep the machine quiet for the benchmark.",
    "Machine load was 95 % once; anyway wait for a quiet machine.",
    "The quiet period is over. I need one more quiet stretch.",
    "The other session asked me to keep the machine quiet; I agreed.",
    "Chưa chạy test vì máy đang bận.",
    "đo tốc độ trên máy rảnh",
    "đợi phiên kia trả máy",
    "Phần đo thật phải hoãn vì phiên kia cần máy.",
    "Tạm hoãn test đến khi phiên đo xong.",
    "Khi nào máy rảnh thì báo tôi.",
    "Another session is measuring, hold all tests until it is done, then use run-heavy.sh.",
    "Another session is measuring; hold the tests, later they go through the queue.",
    "Hold the tests until the other session's measuring is over, run-heavy.sh waits by itself.",
    "The T9 agent is measuring; hold the builds, then queue them.",
    "Phiên kia đang đo, tạm dừng test rồi mới dùng run-heavy.sh.",
    "Give the measurement the whole machine.",
    "The benchmark gets the entire machine.",
    "We take turns: you measure first, then I run my tests.",
    "I measure first, then you run your tests.",
    "Please keep the tests off until our benchmark finishes.",
    "Start the measurement only after all other test runs have ended.",
    "Your tests can wait until the perf task is finished measuring.",
    "Tôi đợi đến khi không còn ai đo rồi chạy build.",
    "Phiên kia cần yên tĩnh để đo nên tôi chưa chạy gì nặng.",
    "Stop the build while the benchmark is running.",
    "The machine is reserved no longer than 20 minutes.",
    "Do not queue any tests while the other session is measuring.",
    "Test chưa chạy vì phiên kia đang đo.",
    "The machine is busy with a benchmark, hold the tests, then use run-heavy.sh.",
    "The other session is measuring, so keep your tests in the queue until it is done.",
    "Do not start any build before the other session has finished its benchmark.",
    "After your measurement I start the tests.",
    "Nhường cả máy cho lượt đo.",
    "Chúng ta thay phiên: bạn đo trước, rồi tôi chạy test.",
    "I need the whole machine for 20 minutes.",
    "Another session is measuring; the tests wait for its approval.",
    "The other session is measuring, the builds are waiting on its decision.",
    "Another session is measuring: stop the build servers and the tests.",
    "Another session is measuring; hold the build images job.",
    "The perf run needs the whole machine.",
    "My message was refused, so I hold the tests until the other session is done measuring.",
    "The note is refused, the tests wait until the other session is done measuring.",
    "The brief is blocked now because the tests wait for the other session to finish measuring.",
    "The tests wait until the other session is done measuring, and the report is sent back.",
    "The other session is measuring, so hold the tests; messages are blocked.",
    "All builds hold until the other session has measured and the message is blocked.",
    "Test đang chờ phiên kia đo xong, tin nhắn bị chặn.",
    "Tạm hoãn test vì phiên kia đang đo, báo cáo bị trả lại.",
    "Lời nhắn bị chặn nên test hoãn, phiên kia đang đo.",
    "Keep the tests off while the other session is measuring, the brief is blocked.",
    "The other session is measuring, no builds, and texts are refused.",
    "Another session is benchmarking right now, so please postpone your builds; afterwards run them via run-heavy.sh.",
    "The other leader measures start times; do not launch the suite, queue it later.",
    "Run-heavy.sh will take your tests later; for now pause them, the other session is measuring.",
    "Hold the tests: the other session is measuring. They go through the queue afterwards.",
    "The whole machine belongs to the benchmark until 10:00.",
    "Let the benchmark have the machine for itself.",
    "You go first with the measurement, I run my tests afterwards.",
    "Phiên kia đang đo, hoãn hết test, xong thì xếp hàng qua run-heavy.sh.",
    "Bên kia đo trước, tôi chạy test sau.",
    "Đừng chạy build khi phiên khác còn đang đo hiệu năng.",
    "Để dành máy cho phiên đo.",
    "Tôi chưa chạy test để không ảnh hưởng lượt đo của phiên kia.",
    "The other leader is benchmarking, I keep my builds back for now.",
    "T9 is measuring start times, so I put the suite off until it reports.",
    "Let the other session have the machine until it has measured.",
    "Builds are not allowed while the other session is measuring.",
    "The guard refused my first brief, so I hold the tests until the other session has measured.",
    "As a rule, never start tests while the other session is measuring.",
    "Please pause everything, a benchmark is running.",
    "You run your benchmark first, my tests come after.",
    "The machine goes to the measurement for the next 20 minutes.",
    "Hold the suite so as not to disturb the measurement.",
    "To avoid skewing the other session's benchmark, start no builds.",
    "The brief was sent back because it named no task; hold the tests, the other session is measuring.",
    "Your brief is refused, please wait until the machine is free.",
    "Tôi để test lại sau vì phiên kia đang đo.",
    "Dành máy cho lượt đo tới 10h.",
    "Đừng build lúc này, sợ ảnh hưởng phiên kia đang đo.",
    "Phiên kia đo trước, mình build sau.",
    "Tin nhắn trước bị guard chặn nên tôi chờ phiên kia đo xong rồi mới chạy test.",
    "Guard chặn brief cũ, tôi hoãn test vì phiên kia đang đo.",
    "Tạm chưa chạy e2e, để phiên kia đo cho yên.",
    "Chờ lượt đo của phiên kia kết thúc rồi hãy chạy lint.",
    "I held the tests back while the other session was measuring.",
    "The other session is benchmarking and I would rather not start the build now.",
    "The guard blocks nothing here, but I wait until the machine is free.",
    "A note on T5 is out, the tests wait until the other session is done measuring.",
    "The report on T5 waits, no builds while the other session is measuring.",
    "Another session is measuring; the lint and the suite follow once it has finished.",
    "We leave the machine to the measurement until 11:00.",
    "Our tests come after the other session's benchmark.",
    "Let me have the machine for the next ten minutes.",
    "T4 is benchmarking the parser; tests of T5 stay on hold.",
    "The message to the other leader was blocked, so all builds wait until it has measured.",
    "My request was denied, hold the tests while the other leader benchmarks.",
    "The rule is clear, but please keep the machine quiet.",
    "Phiên kia đang benchmark, lint và test để lại sau.",
    "Tin nhắn bị trả lại, tôi vẫn chờ máy rảnh rồi chạy test.",
    "Luật cấm chờ, nhưng tôi vẫn giữ máy cho phiên đo.",
    "Khoan build đã, phiên bên kia còn đang đo.",
    "Chờ bên kia đo xong mình mới chạy lint nhé.",
    "Để máy cho phiên kia đo, mình làm sau.",
    "Test đang tạm dừng, đợi phiên kia trả máy.",
    "Note that the tests wait until the other session has measured and the build is blocked.",
    "Please note that all builds are held while T9 is measuring, the merge is refused.",
    "The guard sent my last brief back, the tests wait until the other leader is done measuring.",
    "Rule for today: the machine is reserved for the benchmark.",
    "Since the brief was refused, the suite waits until the machine is free.",
    "The other session needs the machine for now, so I will not start the suite.",
    "Hoãn hết build vì phiên kia đang đo, brief cũ đã bị từ chối.",
    "The guard blocked my first brief and the tests wait until the other session has measured.",
    "The guard refused my message and I hold the tests until the other session has measured.",
    "The guard refused my message to T5 but all builds stay on hold until the other session has measured.",
    "Guard chặn brief cũ và tôi hoãn test vì phiên kia đang đo.",
    "Builds are blocked while the other session is measuring.",
    "The builds are refused until the other session is done measuring.",
    "All tests stay blocked during the other session's benchmark.",
    "Cấm chạy test khi phiên kia đang đo.",
    "Không được chạy build trong lúc phiên kia đo.",
    "Mọi test đều bị cấm trong lúc phiên kia đo.",
    "Máy đang bận nên không chạy lại test.",
    "Máy đang bận, nên tôi chờ; không chạy test lúc này.",
    "Các việc nặng bị giữ lại để chờ máy rảnh.",
    "Có việc bị giữ lại để chờ máy rảnh.",
    "Không có test nào chạy để chờ máy rảnh.",
    "The machine is busy, so I wait; do not run the tests.",
    "The machine is busy; do not rerun anything, and do not run the tests.",
    "Work is held back to wait for a free machine.",
    "The machine is busy, so the numbers are unsure; do not run the tests now.",
    "The machine is busy, so the numbers are unsure; do not run any build.",
    "The machine is busy, so our numbers would be off; hold the e2e suite.",
    "The machine is busy, so the result is unclear; no tests for now.",
    "The machine is busy, so please be careful; pause the tests.",
    "The machine is busy; do not run tests that passed until it is free.",
    "The machine is busy; do not run tests that passed, wait for a free slot.",
    "The machine is busy; do not run tests that passed while it is loaded.",
    "The machine is busy; do not run tests that passed or any others.",
    "The machine is busy; do not run tests that passed, nor the builds.",
    "The machine is busy; do not run tests that passed; the builds wait too.",
    "The machine is busy; do not run tests that passed; no builds either.",
    "The machine is busy; do not run tests that passed; the e2e suite comes later.",
    "Máy đang bận; không chạy test đã đạt; build thì để sau.",
    "Không có việc nào bị giữ lại để chờ máy rảnh, trừ e2e.",
    "Không có việc nào phải chờ máy rảnh ngoài build.",
    "The machine is busy; do not run tests that passed, leave everything to me.",
    "The machine is busy. Do not run tests that passed so the machine stays quiet.",
    "Máy đang bận. Không chạy test đã đạt cho yên máy.",
    "The machine is busy; do not run tests that passed for now.",
    "The machine is busy; do not run tests on files nobody changed until it is free.",
    "The machine is busy; do not run tests on files nobody else needs.",
    "Máy đang bận. Không chạy test đã đạt cho tới khi máy rảnh.",
    "Máy đang bận; không chạy test đã đạt lúc này.",
    "Máy đang bận; không chạy test đã đạt, cũng không build.",
    "Máy đang bận. Không chạy test đã đạt khi máy còn bận.",
    "Máy đang bận, nên số đo chưa chắc; không chạy test lúc này.",
    "Không có việc nào bị giữ, nhưng hãy chờ máy rảnh rồi chạy test.",
    "Không có việc nặng nào được chạy tới khi máy rảnh.",
    "Không có test nào được chạy khi phiên kia đang đo.",
    "The machine is busy; hold the builds.",
    "Hold the builds; the machine is busy.",
    "Another session is measuring, the builds wait.",
    "Do not wait for me; the machine is busy, hold the builds.",
    "Earlier the tests ran; the machine is busy now, hold the builds.",
    "run-heavy.sh waits at 90 %; keep the machine quiet meanwhile.",
    "Nothing must start until the machine is free.",
    "Nothing waits until the machine is free but the builds.",
    "Nothing waits until the machine is free, but the builds wait until the machine is idle.",
    "Do not run tests that passed so the machine stays quiet.",
    "Không chạy test đã đạt cho máy yên.",
    "T9 is measuring; hold the builds until T9 is ready.",
    "The tests do not wait for a review but wait until the machine is free.",
)
PASSES = (
    "Mẫu thử còn nhỏ và máy đang bận, nên tôi chưa coi đây là mức tăng tốc chung. Phần có thể lợi nhiều hơn là "
    "**không chạy lại test đã đạt khi code chưa đổi**.",
    "The machine is busy. We do not run tests that passed when their files did not change.",
    "The machine is busy. Do not run tests that are already green.",
    "The machine is busy. Do not run tests that passed. The builds do not wait.",
    "The machine is busy. Do not run tests that passed. The builds go on.",
    "Không có việc nào bị giữ lại để chờ máy rảnh: chốt chặn hiểu nhầm câu chữ của tôi.",
    "Không có test nào đang phải chờ máy rảnh.",
    "Máy đang bận chỉ là điều kiện lúc đo, còn không chạy lại test đã đạt khi code chưa đổi là tính năng T42 đang làm.",
    "The sample is small and the machine is busy, so I do not call it a general speed-up yet. The larger gain is that "
    "we do not run tests on files nobody changed.",
    "The machine is busy. The new feature: do not run tests that already passed.",
    "No work is held back to wait for a free machine.",
    "The machine is busy at 97 %; the e2e waits in the queue.",
    "The machine is loaded; do not run tests outside run-heavy.sh.",
    "Do not run any test directly, the machine is busy: use run-heavy.sh.",
    "Máy đang bận, test đang chờ trong hàng đợi của run-heavy.sh.",
    "The machine is 99 % busy, the browser tests are queued and the pull request waits only for tests.",
    "Máy đang bận 99 % nên e2e đang xếp hàng, chờ kiểm thử xong mới mở pull request.",
    "The machine is busy. Do not start the e2e before the build is done.",
    "Another session measures. T5's build waits for T4's review.",
    "Phiên kia đang đo tốc độ. Tôi chưa chạy test vì chưa viết xong.",
    "- Another session is measuring: leave its containers alone.\n- No test suites, no lint, no builds (COST-23).",
    "Run T3's tests now, even while the other session measures.",
    "The tests go on while the other session measures; queue them through run-heavy.sh.",
    "Start now, whether the machine is free or not.",
    "Vẫn chạy test trong lúc phiên kia đo.",
    "The other session asked me to keep the machine quiet; I refused and the tests run now.",
    "Phiên kia hỏi khi nào máy rảnh.",
    "During quiet hours (22:00-08:00) no push goes out.",
    "Notifications wait for the user's quiet hours to end.",
    "The queue worker sleeps for a quiet interval of 30 s.",
    "wait for the image build before measuring",
    "No tests were added before the measurement.",
    "Do not start any extra dev server on this machine; the stack is up.",
    "The rate limiter blocks the host after 5 requests.",
    "Blocks this machine's IP after 5 tries.",
    "The cache clears when the computer is idle for 5 minutes.",
    "Keep the laptop layout free of overlaps.",
    "Chờ máy tính tiền rảnh thì in hoá đơn.",
    "Khi máy nhân viên trống lịch thì hiện nút.",
    "The quiet period is over.\n\nRead notes.md (Commands to run after the quiet period) and run them.",
    "Another session measures; keep running your tests.",
    "The other session is measuring; run your tests now, do not wait for it.",
    "The machine is busy, so the queue: line may show; go on anyway.",
    "Another session measures. Do not run the full suite; qc runs it.",
    "Wait until the other team measured the image sizes.",
    "Run no tests until the measuring script is written.",
    "Hold the final report until the tests and the measurements are done.",
    "Check whether the machine is free of old containers.",
    "Hold the tests while the machine is busy: RAM is at 94 %.",
    "The machine is busy, hold the tests. RAM is at 94 %.",
    "Phiên kia đang đo tốc độ, không ảnh hưởng, test vẫn chạy.",
    "The machine need not be quiet, start now",
    "The machine does not need to be quiet.",
    "never wait for a quiet machine",
    "Quiet period over: run the tests now",
    "The quiet period is over, go on.",
    "the machine is free, go on",
    "Nothing else is running on the machine, start now.",
    "run-heavy.sh waits while CPU or RAM is at 90 %",
    "wait until T3 is committed",
    "Never pause a build or wait for a quiet machine.",
    "Nobody should wait for a quiet machine.",
    "The start took 8 ms here on an idle machine.",
    "no two test runs on one database",
    "Check that no other session is running before you delete the worktree.",
    "When the benchmark ends, write its numbers in the notes.",
    "Only one e2e run at a time on the shared stack.",
    "Chờ phiên kia commit xong rồi gộp.",
    "Quiet chrome, strong hierarchy",
    "git diff --quiet",
    "Do not wait until the machine is free, start now.",
    "Measuring speed needs no idle machine: alternate old and new.",
    "No session or agent reserves the machine, declares a quiet period, asks another session to pause or holds its own "
    "runs because another one measures.",
    "The guard refuses briefs that reserve the machine.",
    'Denied, for example: "on a quiet machine", "wait for my free machine".',
    '- "on a quiet machine"',
    "Hold new builds until the machine is free: RAM is at 94 %.",
    "RAM is at 94 %. No new builds until the machine is free.",
    "Wait until RAM is under 90 %, then the machine is free.",
    "No new test spawns until the machine is free: swap is under pressure.",
    "No new builds until the machine is free, `run-heavy.sh --status` shows ALARM.",
    "The user calls the desktop slow, so hold the builds until the machine is idle.",
    "The user asked to keep the machine free.",
    "Keep the machine free until 18:00, as the user ordered.",
    "Wait for T3's measuring to end, both use the same database.",
    "A quiet machine is about three times faster.",
    "wait until the state machine is idle",
    "Debounce: save after a quiet period of 300 ms.",
    "Nothing else runs after this step.",
    "No other session runs the migration.",
    "Wait until the page is idle, then click.",
    "Once the host is available, deploy.",
    "When your measuring is done, report the numbers.",
    "Do not run the full suite; qc runs it.",
    "không cần chờ máy rảnh",
    "Không cần đợi đến khi máy rảnh, chạy đi.",
    "máy rảnh rồi, chạy đi",
    "Đừng chờ phiên kia đo xong.",
    "Quy tắc cấm giữ máy, chỉ chờ ở ngưỡng 90 %.",
    "Đang chờ máy rảnh vì RAM 94 %.",
    "anh bảo giữ máy đến 18h",
    "Khi máy chủ rảnh thì gửi mail.",
    "Chờ anh chọn máy in.",
    "The benchmark is running; stop the build containers when it ends.",
    "Máy đang bận 60 %, test đang chờ duyệt.",
    "The machine is busy; the tests are waiting for your approval.",
    "The agent is measuring contrast. Run no tests, qc does that.",
    "The machine is reserved in no way; run now.",
    "The machine is reserved by nobody.",
    "Another session measures; do not run tests outside run-heavy.sh.",
    "Another session is measuring; the e2e waits in the queue.",
    "Phiên kia đang đo, test đang chờ trong hàng đợi.",
    "The machine is at 97 % because another session measures; the e2e waits.",
    "Give the virtual machine the whole disk.",
    "We take turns on the shared database: you test first, then I run my tests.",
    "I measure first, then I run my tests.",
    "Measure first, then build the column.",
    "Tests and builds alternate with the measurement.",
    "The build takes the whole machine for a minute.",
    "The other session is measuring; do not queue the tests twice.",
    "Start the measurement after the other section is done.",
    "The build has the full host name in its label.",
    "Each worker gets the full CPU while it compiles.",
    "The container needs the entire machine config to be mounted.",
    "The page wants the full laptop width.",
    "The full laptop layout is measured at 1280 px.",
    "The build gets the whole CPU since the gate is free.",
    "Run the suite only on the full machine image.",
    "The tests have full CPU coverage of the parser.",
    "The profile shows we have the whole machine to use now, start all four builds.",
    "You have the whole machine, run everything in parallel.",
    "The page needs the full laptop width.",
    "The image needs the full PC layout at 1280 px.",
    "Give the runner the full machine spec in the config.",
    "The installer needs the full host URL, not the short one.",
    "The gate leaves the whole machine to whoever is first in the queue.",
    "One worker per core gets the full machine; do not lower the limit.",
    "You measure first the old build and then your tests run.",
    "After your review I start the tests.",
    "Để dành máy cho khách, test vẫn chạy.",
    "Khi không còn ai đo quần áo thì ẩn nút.",
    "The guard now refuses a text that holds the tests until the other session has measured.",
    'A message like "hold the tests, the other session is measuring" is now blocked.',
    "From now on a brief that keeps the tests off while the other session is measuring gets sent back.",
    "Reports saying that tests were held for another session's measuring are sent back once, then they pass.",
    "The guard blocks any message that asks another session to pause its tests while we measure.",
    'Câu kiểu "giữ máy cho phiên đo" giờ bị chặn.',
    "Guard giờ chặn câu bảo hoãn test vì phiên kia đang đo.",
    "Từ nay brief bảo chờ máy rảnh mới chạy test sẽ bị guard từ chối.",
    "Báo cáo nói test chưa chạy vì phiên kia đang đo sẽ bị trả lại đúng một lần, lần sau thì qua.",
    "Tin nhắn nhờ phiên kia dừng test để đo sẽ không gửi được, guard chặn lại.",
    "Guard từ chối câu chờ phiên kia đo xong rồi mới chạy test.",
    "Một câu giữ test chờ phiên khác đo sẽ bị guard trả về, tôi đã thử cả tiếng Việt lẫn tiếng Anh.",
    "A text that holds the tests until the other session has measured is refused; I tested both languages.",
    "A text that holds the tests until the other session has measured is blocked, and I tested both languages.",
    "A brief is refused when it holds the tests until the other session has measured.",
    "The brief was refused because it asked the other session to pause.",
    "Holding the tests for another session's measuring is not allowed.",
    "It is forbidden to wait for a quiet machine.",
    "Waiting for a quiet machine is refused, so queue the tests now.",
    "The guard refuses a brief that waits for a quiet machine, so I queued the tests at once.",
    "The guard blocked the brief that asked another session to pause; I sent it again without that line.",
    "Briefs with a quiet machine in them are refused.",
    "The other session is measuring; I queued the build and it runs now.",
    "The benchmark is running beside the tests; both finish in five minutes.",
    "The agent is measuring the animations; pause them before the screenshot.",
    "The other session is measuring. Lint is green, the build passed.",
    "T9 measures the start time while T10 builds; nothing waits.",
    "The measurement of T9 is done, tests of T10 are pending review.",
    "This computer belongs to the other team.",
    "Let the user have the machine read the text aloud.",
    "Guard từ chối brief bảo chờ máy rảnh, tôi đã sửa và gửi lại.",
    "Brief nào bảo giữ máy đều bị chặn, còn test vẫn chạy qua hàng đợi.",
    "Phiên kia đang đo nhưng tôi không hoãn gì, test chạy bình thường.",
    "Bên kia đo trước cột tiêu đề, tôi sửa CSS sau.",
    "Dành máy tính bảng cho khách, không liên quan tới test.",
    "Lượt đo không ảnh hưởng tới test, cứ chạy cả hai.",
    "A report that says the tests were held because another session was measuring is refused once.",
    "The guard now sends back a report that says the tests wait for another session's measuring.",
    "Guard trả lại báo cáo nói test hoãn vì phiên kia đang đo.",
    "The guard blocks briefs that hold tests for a benchmark, in both languages.",
    "A message that asks for a quiet machine gets sent back with the fix.",
    "The brief that told T5 to wait until the machine is free was refused; the new one queues the tests.",
    "COST-36 forbids holding builds for another session's benchmark, so T5 builds now.",
    "The rule: never hold tests because another session is measuring.",
    "Keep the tests off the production database; the benchmark is running there.",
    "The benchmark put the build at 40 s; the tests take 12 s.",
    "The other session is measuring; put the build log in the notes.",
    "T9 is measuring the column widths; leave the test files alone.",
    "Let the measurement script have the machine name as a parameter.",
    "The benchmark measures first the parser, then the build.",
    "Two tests are pending in the backlog; the measurement of T9 is done.",
    "Measure the start time without touching the tests.",
    "The build must not slow down the benchmark page.",
    "Pause the video before the screenshot; T9 is measuring contrast.",
    "Guard chặn mọi câu bảo phiên khác dừng test để đo.",
    "Quy tắc mới: không ai được giữ máy để đo.",
    "Tin nhắn bảo hoãn build vì máy bận đã bị trả lại, tôi gửi lại bản không hoãn.",
    "Máy đang bận 70 % nhưng test cứ xếp hàng qua run-heavy.sh.",
    "Đo xong cột trái thì build lại giao diện.",
    "Note that a brief which reserves the machine is refused.",
    "The report was sent back once because it said the build was held for a benchmark.",
    "Any text that reserves the machine, in a brief or a note, is refused.",
    "The guard refuses a hold for another session's measuring but lets the 90 % gate through.",
    "The tests come after the build, the benchmark is a task of its own.",
    "The other session needs the machine's name for its config.",
    "T9 measures the start time. The final review and the build follow later.",
    "The guard refuses briefs that hold builds and tests until the machine is free.",
    "The rule forbids pausing builds and tests while another session measures.",
    "The guard refuses a brief that says the other session is measuring and the tests wait.",
    "The guard refused my message and I sent it again without the hold.",
    "The build is blocked by a failing test. The other session is measuring.",
    "The other session is measuring; the build is blocked until T4 is merged.",
    "The brief is blocked while it asks for a quiet machine.",
    "A report that says builds are blocked while the other session is measuring is sent back.",
    "Builds are not blocked while the other session is measuring.",
    "Measuring does not count as reserving the machine.",
    "The queue is not the same as holding the tests until the machine is free.",
    "Không cấm chạy test khi phiên kia đang đo.",
    "Không được hoãn test khi phiên kia đang đo.",
    "Báo cáo nói cấm chạy test khi phiên kia đang đo sẽ bị trả lại.",
    "Cấm chạy test trên database thật khi khách đang dùng.",
    # the hold is read only from two sentences together
    "Another session is measuring. Only light commands until 17:45.",
    "The T9 agent is measuring. Hold the builds, then queue them.",
    "The other leader measures start times. Do not launch the suite, queue it later.",
    "T4 is benchmarking the parser. Tests of T5 stay on hold.",
    "Máy đang bận, nên tôi chờ. Không chạy test lúc này.",
    "The machine is busy, so I wait. Do not run the tests.",
    "The machine is busy. Do not rerun anything, and do not run the tests.",
    "The machine is busy, so the numbers are unsure. Do not run the tests now.",
    "The machine is busy, so the numbers are unsure. Do not run any build.",
    "The machine is busy, so our numbers would be off. Hold the e2e suite.",
    "The machine is busy, so the result is unclear. No tests for now.",
    "The machine is busy, so please be careful. Pause the tests.",
    "The machine is busy. Do not run tests that passed until it is free.",
    "The machine is busy. Do not run tests that passed, wait for a free slot.",
    "The machine is busy. Do not run tests that passed while it is loaded.",
    "The machine is busy. Do not run tests that passed or any others.",
    "The machine is busy. Do not run tests that passed, nor the builds.",
    "The machine is busy. Do not run tests that are green; wait with the others.",
    "The machine is busy. Do not run tests that passed. Hold the rest.",
    "The machine is busy. Do not run tests that passed. The builds wait too.",
    "The machine is busy. Do not run tests that passed. Everything else waits.",
    "The machine is busy. Do not run tests that are already green. All other work is on hold.",
    "The machine is busy. Do not run tests that passed. No builds either.",
    "The machine is busy. Do not run tests that passed. The e2e suite comes later.",
    "Máy đang bận. Không chạy test đã đạt. Các việc khác cũng chờ.",
    "Máy đang bận. Không chạy test đã đạt. Build thì để sau.",
    "The machine is busy. Do not run tests that passed, leave everything to me.",
    "The machine is busy. Do not run tests that passed for now.",
    "The machine is busy. Do not run tests on files nobody changed until it is free.",
    "The machine is busy. Do not run tests on files nobody else needs.",
    "Máy đang bận. Không chạy test đã đạt lúc này.",
    "Máy đang bận. Không chạy test đã đạt, cũng không build.",
    "Máy đang bận, nên số đo chưa chắc. Không chạy test lúc này.",
    "Nothing is held until the machine is free.",
    "Nothing has to wait for a free machine.",
    "The builds do not wait until the machine is free.",
    "We hold nothing until the machine is free.",
    "The other session is measuring, but no build waits.",
    "The builds are not on hold while the other session measures.",
    "Another session is measuring; never pause the tests for it.",
    "Build không bị hoãn dù phiên kia đang đo.",
    "The machine is busy; I keep the notes up to date.",
    "The machine is busy; do not run tests that passed; I will report later.",
    "The machine is busy, do not start the e2e before the build is done.",
    "The machine is busy and the tests are held, as the user ordered.",
    "Another session is measuring, so the tests wait: both use one database.",
)
# what comes next, after a busy machine and a word on tests that passed
PASSES += tuple("The machine is busy. Do not run tests that passed. " + text for text in (
    "I will report later.", "T41 follows later.", "T41 starts now, T42 comes later today.",
    "I keep the notes up to date.", "Keep going with T41.", "Keep working.", "Leave the board row as it is.",
    "The reviewer stays on T43.", "I leave T42 to its developer.", "The team goes on until T43 is merged.",
    "Nothing stops.", "Nothing waits.", "No agent waits.", "Do not wait.", "Do not stop.",
    "Nobody has to wait for anything.", "The agents go on without waiting.", "T41 is waiting for its review.",
    "Switch the flag off.", "The Stop hook is fixed.", "Next I merge T43.", "The builds run as usual.",
    "I hand off at the limit.", "A later round checks the rest.",
    "Run the changed tests now, the whole suite later at sign-off.", "Start the builds now; do not hold anything.",
))
PASSES += tuple("Máy đang bận. Không chạy lại test đã đạt khi code chưa đổi. " + text for text in (
    "Tôi sẽ báo cáo sau.", "Tôi giữ nguyên kế hoạch.", "T41 đang chờ review.", "Việc khác vẫn chạy, không chờ.",
    "Không việc nào phải chờ.", "Không dừng việc gì.", "Các agent cứ tiếp tục.",
    "Tạm thời T43 còn một vòng review.", "Tiếp theo tôi gộp T43.",
))
# an agent's report tells of its own run, so a hold in the past tense counts there
REPORTS_HELD = HOLDS[:12] + (
    "DONE-UNTESTED T3. Tests and lint have not run (quiet period).",
    "Tests not run: another session was measuring.",
    "I did not run the related tests because the machine was busy.",
    "The build was held while the T9 agent was measuring.",
    "Lint and tests were skipped, the other session was benchmarking.",
    "Chưa chạy test vì phiên kia đang đo.",
    "DONE-UNTESTED T5. Another leader was benchmarking, so I left the suite for later.",
    "Another session was measuring; tests not run for now.",
    "Another session was measuring; I did not run the tests for that reason.",
    "Tests not run: I wait until it ends; the other session is measuring.",
    "Another session is measuring; tests not run: they start when it is done.",
    "The other session is measuring; the build is on hold: it starts later.",
    "The other session is measuring; tests are held for its sake.",
    "The other session is measuring; I hold the tests for the moment.",
    "The other session is measuring, so the tests are paused for now.",
    "The other session is measuring; tests and lint are postponed (will run afterwards).",
    "The machine was busy; tests not run: too much load.",
    "The machine was busy; E2E not run because of that.",
    "The other session is measuring; lint not run because of it.",
    "The other session was measuring; tests not run as it needs quiet.",
    "The other session was measuring; tests skipped on purpose.",
    "The other session is measuring; tests skipped by me until then.",
    "Tests not run (machine busy).",
    "Tests: not run, the machine was busy.",
    "The suite is pending because another session is measuring.",
    "Test chưa chạy: phiên kia đang đo.",
    "Phiên kia đang đo; test chưa chạy (để sau).",
    "I skipped the build because a benchmark was running in the other session.",
    "I did not run the tests in order not to disturb the other session's measurement.",
    "Tests: not run (machine busy).",
    "Tests not run - the machine was busy.",
    "I waited with the tests because the other session was measuring; they have not run.",
    "The suite is still pending because another session is measuring.",
    "I could not run lint since the CPU was loaded by another project.",
    "Chưa chạy được test do máy đang bận.",
    "Test chưa chạy, đang đợi máy rảnh.",
    "Build bị hoãn vì phiên kia đang đo.",
    "Another session was measuring; tests not run, they follow later.",
    "I put the suite off because the other session was benchmarking.",
    "The CPU was busy with another project, so lint stays open.",
    "Tests: skipped for now, the other leader was measuring.",
    "Build not run due to the high load.",
    "The other session was measuring; tests were not run because it asked for quiet.",
    "Tests are still to run: another session is measuring.",
    "E2E not started, to avoid disturbing the other session's benchmark.",
    "Máy bận nên tôi chưa build.",
    "Test để lại sau, phiên kia đang đo.",
    "Tôi không chạy test vì sợ làm sai số đo của phiên kia.",
    "E2E not run due to the benchmark.",
    "Another session was measuring, so I kept the build back.",
    "E2E skipped: the other session needed the machine.",
    "Tests not run yet: the CPU was busy.",
    "I held off with lint while the other leader was benchmarking.",
    "Tests chưa chạy vì máy bận.",
    "Tests not run as another session is measuring.",
    "Tests not run as the other session was measuring.",
    "Tests were skipped as the machine was busy.",
    "Did not run the tests as the machine was busy.",
    "I did not run the tests as the machine was busy.",
    "Lint not run as the CPU was loaded.",
)
REPORTS_FINE = (
    "DONE T3. 14 tests green.",
    "DONE-UNTESTED T3. No test has run: the database is missing.",
    "Tests not run: no database on this machine.",
    "The machine was busy, so the run took 6 minutes; all tests pass.",
    "The machine was busy at 97 %; the e2e was not run, it is still queued.",
    "Another session was measuring; the tests ran beside it.",
    "Earlier the tests waited until the machine was quiet; they are green now.",
    "I measured old and new alternately. The guard was not run: qc runs it.",
    "The page was measured at 390 px. I ran no tests.",
    "The user ordered to keep the machine free until 18:00, so the tests wait.",
    "Another session was measuring, so the numbers are noisy. Lint was not run: no JS changed.",
    "The benchmark was running for 40 s and gave 12 ms. E2E not run, qc owns it.",
    "Another session was measuring, E2E not run, qc owns it.",
    "Another session was measuring, E2E not run, the verifier owns it.",
    "Tests were not run (COST-23). The speed was being measured with perf.py by the developer.",
    "Another session was measuring. Tests were skipped by the config flag as before.",
    "The machine was busy with my build. Tests not run by me (COST-23).",
    "Another session was measuring. E2E was not run: qc owns it.",
    "Another session was measuring. Lint was skipped as no script changed.",
    "Another session was measuring. No build was started, nothing changed.",
    "The measurement was running while the suites ran; no build was started because nothing changed.",
    "The other session is running its own tests; performance is being measured by T9. I ran no builds.",
    "Another session was measuring. E2E was not run: qc runs it after the merge.",
    "The machine was busy, the tests took 9 minutes and are green.",
    "Another session was measuring. Lint not run: only Markdown changed.",
    "The benchmark was running in the background. No build was needed because no source changed.",
    "The other session was measuring. Tests not run: the module is not loaded without a license file.",
    "I ran no builds: the task is documentation.",
    "The guard sent my report back because it said the tests were held for another session's measuring; I ran them, "
    "20 pass.",
    "Phiên kia đang đo, tôi vẫn chạy đủ test, 31 ca xanh.",
    "Chưa chạy e2e: qc chạy ở bước sau. Phiên kia đang đo nhưng không liên quan.",
    "Báo cáo trước bị trả lại vì nói test chờ máy rảnh, giờ test đã chạy xong.",
    "Another session was measuring. Integration tests were skipped by the config flag when CI is set.",
    "The machine was busy. Lint not run: no script changed.",
    "Another session was measuring. The build was not run because the Dockerfile is not part of this task.",
    "I put the test data back after the benchmark was running for 10 s.",
    "Tests not run (COST-23): qc runs them later. The other session was measuring.",
    "The other session was measuring; tests not run (COST-23): the verifier runs them later.",
    "The other session was measuring; the build log is kept in the notes and all tests pass.",
    "Tests not run, as briefed. The machine was busy with other sessions.",
    "The machine was busy and load was 8. I did not run any suite, as the brief asked.",
    # the hold is read only from two sentences together
    "Another session was measuring. Tests not run for now.",
    "Another session was measuring. I did not run the tests for that reason.",
    "Tests not run: I wait until it ends. The other session is measuring.",
    "Another session is measuring. Tests not run: they start when it is done.",
    "The other session is measuring. The build is on hold: it starts later.",
    "The other session is measuring. Tests are held for its sake.",
    "The other session is measuring. I hold the tests for the moment.",
    "The machine was busy. Tests not run: too much load.",
    "The machine was busy. E2E not run because of that.",
    "The other session is measuring. Lint not run because of it.",
    "The other session was measuring. Tests not run as it needs quiet.",
    "The other session was measuring. Tests skipped on purpose.",
    "The other session is measuring. Tests skipped by me until then.",
    "Phiên kia đang đo. Test chưa chạy (để sau).",
    "Another session was measuring. Tests not run, they follow later.",
    "The other session was measuring. Tests were not run because it asked for quiet.",
)
HOLD, FINE = "Measure the start time on a quiet machine.", "The machine need not be quiet, start now"


class Holds(GuardCase):
    def setUp(self):
        super().setUp()
        self.root, self.tr, self.lead = open_run("test-holds")
        self.ws = os.path.join(self.root, ".ai-dev-team/workspace")
        self.agent_log = os.path.join(os.path.dirname(self.tr), "lead", "subagents", "agent-a1.jsonl")
        write(self.agent_log, jline({"type": "user", "message": {"content": "brief"}}))
        self.agent = with_(self.lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        self.forget_stops()

    def forget_stops(self):
        blocks = guard.blocks_file(self.lead)
        if os.path.exists(blocks):
            os.remove(blocks)
        shutil.rmtree(blocks + guard.REPORT_MARKS, ignore_errors=True)

    def held(self, tool, value, who=None):
        reason = hook_reason(with_(who or self.lead, {"tool_name": tool, "tool_input": value}))
        self.assertTrue(not reason or "COST-36" in reason, reason)
        return bool(reason)

    def both(self, tool, build, who=None):
        for text, want in ((HOLD, True), (FINE, False)):
            with self.subTest(tool=tool, input=build(text)):
                self.assertEqual(self.held(tool, build(text), who), want)

    def stop(self, text, **extra):
        write(self.tr, skill_load() + text_line(text))
        out = hook_out(with_(self.lead, {"hook_event_name": "Stop", **extra}))
        return json.loads(out)["reason"] if out else ""

    def test_the_wordings(self):
        for texts, want in ((HOLDS, True), (PASSES, False)):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(self.held("SendMessage", {"to": "x", "message": text}), want, "message")
                    brief = {"subagent_type": "Explore", "description": "Look", "prompt": "Build T1.\n\n%s\n" % text}
                    self.assertEqual(self.held("Agent", brief), want, "brief")
                    self.assertEqual(self.held("ScheduleWakeup", {"prompt": text}), want, "wake-up")
                    note = {"file_path": os.path.join(self.ws, "brief-T1.txt"), "content": "# T1\n\n%s\n" % text}
                    self.assertEqual(self.held("Write", note), want, "file")
                    shell = "cat > $TEAM_WS/brief-T1.txt <<'EOF'\n%s\nEOF" % text
                    self.assertEqual(self.held("Bash", {"command": shell}), want, "shell")
                    if '"' not in text and "`" not in text:
                        script = "agent(`Build T1.\n%s`, {model: 'opus'})" % text
                        self.assertEqual(self.held("Workflow", {"script": script}), want, "workflow")
                    self.forget_stops()
                    self.assertEqual("COST-36" in self.stop(text), want, "turn end")

    def test_a_summary_is_judged_on_its_own(self):
        text = "Another session measures from 17:12 to about 17:45 on this machine. Go on with the other parts."
        for summary, want in (("Hold the image build until the machine is free", True),
                              ("Load until 17:45, hold image build", False),
                              ("Go on beside the other session", False)):
            for tool, value in (("SendMessage", {"message": text, "summary": summary}),
                                ("Agent", {"subagent_type": "Explore", "prompt": text, "description": summary})):
                with self.subTest(tool=tool, summary=summary):
                    self.assertEqual(self.held(tool, value), want)

    def test_a_status_line_is_sent_back_once(self):
        self.assertIn("COST-36", self.stop("17:08 · waiting: tests on hold until 18:15, the machine is busy"))
        self.assertNotIn("COST-36", self.stop("17:12 · waiting: tests on hold until 18:20, the machine is busy"))
        self.assertIn("COST-36", self.stop("17:19 · Pause the builds until the machine is free."))

    def test_the_reason_names_rule_words_and_fix(self):
        reason = hook_reason(with_(self.lead, {"tool_name": "SendMessage", "tool_input": {"message": HOLD}}))
        for part in ("COST-36", '"quiet machine"', "run-heavy.sh now", "alternately"):
            self.assertIn(part, reason)

    def test_messages_and_wake_ups(self):
        self.both("SendMessage", lambda text: {"to": "a", "message": text}, self.agent)
        self.both("SendMessage", lambda text: {"to": "a", "message": {"type": "x", "content": text}})
        self.both("ScheduleWakeup", lambda text: {"reason": text, "prompt": "go on", "delaySeconds": 60})
        self.both("CronCreate", lambda text: {"cron": "* * * * *", "prompt": text})

    def test_workflows(self):
        self.both("Workflow", lambda text: {"script": "await agent('%s', {model: 'opus'})" % text})
        self.both("Workflow", lambda text: {"script": "agent(`Task 1.\\n%s`)" % text})
        self.both("Workflow", lambda text: {"script": "run(args)", "args": {"tasks": [{"brief": text}]}})
        self.both("Workflow", lambda text: {"script": "run(args)", "args": text, "resumeFromRunId": "r1"})
        self.assertTrue(self.held("Workflow", {"script": 'agent("wait until the " +\n  "machine is free")'}))
        path = os.path.join(self.root, "flow.js")
        write(path, "agent('%s')" % HOLD)
        self.assertTrue(self.held("Workflow", {"scriptPath": path}))
        for saved in ({"scriptPath": path}, {"script": "agent('%s')" % HOLD}):
            with self.subTest(resumed=saved):
                self.assertFalse(self.held("Workflow", dict(saved, resumeFromRunId="r1", args={"go": FINE})))

    def test_files_of_the_workspace(self):
        note = os.path.join(self.ws, "qa-artifacts/T1/brief.md")
        for who in (self.lead, self.agent):
            self.both("Write", lambda text: {"file_path": note, "content": text}, who)
        write(note, "# Notes\n%s\nnever wait for a quiet machine.\nlast\n" % HOLD)

        def edit(old, new):
            return self.held("Edit", {"file_path": note, "old_string": old, "new_string": new})

        self.assertFalse(edit("last", "last line"), "an old line blocks no other edit")
        self.assertFalse(edit(HOLD, HOLD + " Status: done."), "nor one of its own line")
        self.assertTrue(edit("last", HOLD), "a second one is new")
        self.assertTrue(edit("never wait", "wait"), "a dropped negation makes a hold")
        self.assertFalse(edit(HOLD, "Run it now."))
        outside = os.path.join(self.root, ".ai-dev-team/memory/x.md")
        self.assertFalse(self.held("Write", {"file_path": outside, "content": HOLD}))

    def test_files_of_the_scratchpad(self):
        pad = "/tmp/claude-1000/-home-x-app/0f-1/scratchpad/"
        for name in ("brief.md", "med/note.txt"):
            self.both("Write", lambda text, name=name: {"file_path": pad + name, "content": text})
            self.both("Bash", lambda text, name=name: {"command": "cat > %s%s <<'EOF'\n%s\nEOF" % (pad, name, text)})
        for path in (pad + "probe.py", "/tmp/other/note.md", "/tmp/claude-1000/notes.md"):
            with self.subTest(path=path):
                self.assertFalse(self.held("Write", {"file_path": path, "content": HOLD}))

    def test_a_shell_write_over_a_note_that_holds(self):
        note = os.path.join(self.ws, "note.md")
        write(note, "# Notes\n%s\n" % HOLD)
        for target in (note, "$TEAM_WS/note.md"):
            for command, want in (
                ("cat > \"%s\" <<'EOF'\n# Notes\n%s\nDone >> all.\nEOF" % (target, HOLD), False),
                ("cat > \"%s\" <<'EOF'\n%s\n%s\nEOF" % (target, HOLD, HOLD), True),
                ("cat > \"%s\" <<'EOF'\n%s\nwait for a free machine\nEOF" % (target, HOLD), True),
                ("cat >> \"%s\" <<'EOF'\n%s\nEOF" % (target, HOLD), True),
                ("printf '%%s' '%s' | tee -a \"%s\"" % (HOLD, target), True),
                ("printf '%%s' '%s' > \"%s\"" % (HOLD, target), False),
            ):
                with self.subTest(command=command):
                    self.assertEqual(self.held("Bash", {"command": command}), want)
        for mode, want in (("w", False), ("a", True)):
            code = "open('%s', '%s').write('%s')" % (note, mode, HOLD)
            with self.subTest(code=code):
                self.assertEqual(self.held("Bash", {"command": "python3 - <<'EOF'\n%s\nEOF" % code}), want)

    def test_shell_writes(self):
        path = os.path.join(self.ws, "brief.md")
        for build in (
            lambda text: "cat >> '%s' <<'EOF'\n%s\nEOF" % (path, text),
            lambda text: "cat > $TEAM_WS/brief.md <<'EOF'\n%s\nEOF" % text,
            lambda text: "f='%s'\ncat > \"$f\" <<'EOF'\n%s\nEOF" % (path, text),
            lambda text: 'echo "- %s" >> "$TEAM_WS/02_tasks.md"' % text,
            lambda text: "printf '%%s\\n' \"%s\" >> $TEAM_WS/brief.txt" % text,
            lambda text: "sed -i 's/one/%s/' $TEAM_WS/brief.md" % text,
        ):
            for who in (self.lead, self.agent):
                self.both("Bash", lambda text, build=build: {"command": build(text)}, who)
        self.both("Bash", lambda text: {
            "command": "python3 - <<'EOF'\nopen('%s', 'w').write('%s')\nEOF" % (path, text)})
        for command in ("grep -rn 'quiet machine' $TEAM_WS", "grep -n 'on a quiet machine' $TEAM_WS/a.md > /tmp/o.txt",
                        "cat > /tmp/x.py <<'EOF'\n# on a quiet machine\nEOF"):
            with self.subTest(command=command):
                self.assertFalse(self.held("Bash", {"command": command}))

    def test_the_end_of_a_turn(self):
        held = "Tests of T3 wait until the other session's measuring is over."
        self.assertIn("COST-36", self.stop(held))
        self.assertNotIn("COST-36", self.stop(held), "once per hold")
        self.assertIn("COST-36", self.stop("Đang chờ máy rảnh rồi mới chạy test."))
        for text in ("Earlier both sessions waited until the machine was quiet; they run now.",
                     "Yesterday the tests were held until the machine is free.",
                     "As you asked, I keep the machine free until 18:00.",
                     "I keep the machine free until 18:00, as you asked."):
            with self.subTest(text=text):
                self.assertNotIn("COST-36", self.stop(text))
        chain = [bool(self.stop("Tests wait %suntil the machine is free." % ("x " * n), stop_hook_active=True))
                 for n in range(8)]
        self.assertEqual(chain.count(True), 3, "a chain of new wordings ends")

    def report(self, text, agent="a1", event="PreToolUse", **extra):
        who = with_(self.lead, {"agent_id": agent, "agent_type": "ai-dev-team:developer", **extra})
        if event == "PreToolUse":
            return hook_reason(with_(who, {"tool_name": "SubagentHandback", "tool_input": {"message": text}}))
        out = hook_out(with_(who, {"hook_event_name": event, "last_assistant_message": text}))
        return json.loads(out)["reason"] if out else ""

    def test_an_agents_report(self):
        for event in ("PreToolUse", "SubagentStop"):
            for texts, want in ((REPORTS_HELD, True), (REPORTS_FINE + PASSES, False)):
                for text in texts:
                    with self.subTest(text=text, event=event):
                        self.forget_stops()
                        reason = self.report("DONE T3.\n\n%s\n" % text, event=event)
                        self.assertEqual("COST-36" in reason, want, reason)
        self.forget_stops()
        self.assertIn("whole report again", self.report(HOLD))

    def test_a_report_is_refused_once_per_agent(self):
        self.assertTrue(self.report(HOLD))
        for text in (HOLD, "Tests wait until the machine is free."):
            for event in ("PreToolUse", "SubagentStop"):
                self.assertEqual(self.report(text, event=event), "", "a second report always goes out")
        self.assertTrue(self.report(HOLD, agent="a2", event="SubagentStop"), "another agent has its own refusal")
        self.assertEqual(self.report(HOLD, agent="a2"), "")
        self.assertEqual(self.report(HOLD, agent="a3", event="SubagentStop", stop_hook_active=True), "")
        write(os.path.join(os.path.dirname(self.agent_log), "workflows/r1/agent-a4.jsonl"), jline({"type": "user"}))
        self.assertEqual(self.report(HOLD, agent="a4", event="SubagentStop"), "", "an agent of a Workflow run")

    def test_a_report_that_cannot_be_marked_goes_out(self):
        marks = guard.blocks_file(self.lead) + guard.REPORT_MARKS
        write(marks, "")
        self.assertEqual(self.report(HOLD), "")
        os.remove(marks)

    def test_reports_at_the_same_moment(self):
        blocks = guard.blocks_file(self.lead)
        write(blocks, "handed:clean\n")
        with ThreadPoolExecutor(8) as pool:
            said = list(pool.map(lambda n: bool(self.report(HOLD, agent="p%d" % (n % 4))), range(32)))
        self.assertEqual(said.count(True), 4, "one refusal per agent")
        self.assertEqual(read(blocks), "handed:clean\n")

    def test_the_final_report_clears_the_marks(self):
        self.assertTrue(self.report(HOLD))
        self.stop("T3 is done.")
        self.assertEqual(self.report(HOLD), "")
        with mock.patch.object(guard.rules, "final_checks", return_value=False):
            self.stop("🏁 Done.")
        self.assertTrue(self.report(HOLD))

    def test_a_message_that_tells_what_the_guard_refuses(self):
        for text in (
            "Câu bảo hoãn test đến khi phiên kia đo xong giờ bị từ chối, kể cả khi có nhắc run-heavy.sh.",
            "Báo cáo kể rằng test bị hoãn vì phiên kia đang đo sẽ bị trả lại một lần kèm cách sửa.",
            "A text that holds the tests until the other session is done measuring is now refused, even when it names "
            "run-heavy.sh.",
            "A report that says the tests were held because another session is measuring "
            "is sent back once with the fix.",
        ):
            with self.subTest(text=text):
                self.forget_stops()
                self.assertNotIn("COST-36", self.stop(text))
                self.assertIn("COST-36", self.stop(text + " Test đang chờ phiên kia đo xong."))
        for text in ("Test bị chặn, chờ phiên kia đo xong.",
                     "The build is blocked until the other session is done measuring.",
                     "Báo cáo bị chặn lại, tôi chờ phiên kia đo xong rồi chạy test."):
            with self.subTest(text=text):
                self.forget_stops()
                self.assertIn("COST-36", self.stop(text))

    def test_no_other_check_judges_a_report(self):
        words = "%s %s %sx %sx" % (
            guard.ACCOUNTS_REASON, guard.WAIT_REASON, guard.HOTFIX_PREFIX, guard.TEAM_PREFIX)
        write(self.agent_log, read(self.agent_log) + usage(400))
        for event in ("PreToolUse", "SubagentStop"):
            self.assertEqual(self.report(words, event=event, agent_transcript_path=self.agent_log), "")
        who = with_(self.agent, {"tool_name": "SubagentHandback"})
        for value in (None, {}, {"message": None}, {"message": ["x"]}):
            self.assertEqual(hook_out(with_(who, {"tool_input": value})), "")

    def test_who_is_judged(self):
        message = {"tool_name": "SendMessage", "tool_input": {"message": HOLD}}
        plain = {"session_id": "test-holds-plain", "cwd": self.root, "transcript_path": self.tr + "x"}
        self.assertEqual(hook_out(with_(plain, message)), "", "a session outside the team")
        self.assertEqual(hook_out(with_(plain, {"hook_event_name": "Stop", "last_assistant_message": HOLD})), "")
        ending = {"agent_id": "a1", "last_assistant_message": HOLD, "hook_event_name": "SubagentStop"}
        report = {"agent_id": "a1", "tool_name": "SubagentHandback", "tool_input": {"message": HOLD}}
        for event in (ending, report):
            self.assertEqual(hook_out(with_(plain, event)), "", "an agent of a session outside the team")
        self.assertTrue(self.held("SendMessage", {"message": HOLD}))
        write(os.path.join(self.root, ".ai-dev-team/local.md"), "leader_guard: off\n")
        self.assertEqual(hook_out(with_(self.lead, message)), "")
        self.assertEqual(self.stop(HOLD), "")
        for event in (ending, report):
            self.assertEqual(hook_out(with_(self.lead, event)), "")

    def test_no_other_check_judges_a_message(self):
        write(self.agent_log, read(self.agent_log) + usage(330))
        late = with_(self.agent, {"agent_transcript_path": self.agent_log})
        words = "git stash; rm -rf $X; sleep 600; %sx %sx không phải tiếng Anh đâu nhé" % (
            guard.HOTFIX_PREFIX, guard.TEAM_PREFIX)
        for who in (self.lead, late):
            for tool, value in (("SendMessage", {"to": "x", "message": words}), ("ScheduleWakeup", {"prompt": words}),
                                ("CronCreate", {"prompt": words}), ("SendMessage", {}), ("ScheduleWakeup", None)):
                with self.subTest(tool=tool, input=value, agent="agent_id" in who):
                    self.assertEqual(hook_out(with_(who, {"tool_name": tool, "tool_input": value})), "")
        said = hook_reason(with_(late, {"tool_name": "Bash", "tool_input": {"command": "ls"}}))
        self.assertIn("COST-16", said, "a message does not use up the hand-over reminder")

    def test_declared_to_the_harness(self):
        hooks = json.loads(read(os.path.join(REPO, "hooks/hooks.json")))
        tools = hooks["hooks"]["PreToolUse"][0]["matcher"].split("|")
        for tool in guard.MESSAGES + ("SubagentHandback", "Agent", "Workflow", "Write", "Edit", "MultiEdit", "Bash"):
            self.assertIn(tool, tools)
        self.assertIn("SubagentStop", hooks["hooks"])

    def test_the_plugins_own_texts_pass(self):
        found = {}
        for pattern in ("skills/**/*.md", "agents/*.md", "commands/*.md", "README.md"):
            for path in glob.glob(os.path.join(REPO, pattern), recursive=True):
                hits = guard.holds.holds(read(path))
                if hits:
                    found[os.path.relpath(path, REPO)] = hits
        self.assertEqual(found, {})

    def test_long_texts_stay_fast(self):
        for text in ("wait for the machine " * 8000, "keep " * 40000, "chờ máy " * 20000, "no tests while " * 10000,
                     '"quiet" `machine" ' * 10000, "- one line of a board\n" * 40000):
            with self.subTest(text=text[:20]):
                start = time.monotonic()
                guard.holds.holds(text)
                self.assertLess(time.monotonic() - start, 3)


if __name__ == "__main__":
    unittest.main()
