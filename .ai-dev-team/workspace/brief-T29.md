# T29: shorten the plugin's Markdown

User's request (translated): "The Markdown files must be condensed to their main ideas, not long-winded, so they do not bloat the plugin's context."

Agents read these files as instructions, so every byte costs tokens on each read. Aim at 35 to 45 % fewer bytes per file; a file already terse may give less. Never reach a number by dropping a rule.

Keep: every rule ID and its number; every must / never, threshold, limit, command, path, flag, format, table header, status word, file name, heading or `§` that another file, a script or a test refers to; every exception that changes what an agent does; every security, data-loss, money and evidence rule in full strength.
Cut: reasons that do not change what the reader does (keep a reason of a few words where the rule would else be misapplied), stories of what happened, second examples, text repeated from another file (leave a pointer by ID), hedges, restated context, sentences that say what the next sentence says.
Write: one short sentence or bullet per rule, trigger first, plain words, full sentences where a fragment could be misread. No new rules, no changed meaning, no private abbreviations.

How: work file by file. Before a file, copy it to $TEAM_WS/qa-artifacts/<task>/before/. Rewrite it whole rather than sentence by sentence. After it, compare: rule IDs, numbers, `code` spans, headings and links before and after (a small script over all files); every one that is gone is either put back or listed in the notes with its reason. Grep the other files, scripts and tests for the headings you changed.
Limits: only the files of your row; .claude/CLAUDE.md conventions; no commit, push or bump. Notices of third-party material stay.
End: `python3 tools/check_plugin` ok (a failure in another task's file is reported, not fixed).
Notes 04_dev_<task>.md: a table file | bytes before | after, the list of removed items that carried a number, code span or ID with why, check output, `## Rule compliance`, `## Self-review`. End with DONE <task> and at most 10 lines.
