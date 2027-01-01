"""The JSON report of `flutter test` and `dart test`, per test file."""
import json
import os

# The end of a run that was stopped: a file whose last event is younger may still have had its tear-down to do.
UNSETTLED_MS = 30000


class Suite:
    def __init__(self):
        self.loaded = self.failed = False
        self.expected = None
        self.started, self.finished, self.tests = {}, set(), 0
        self.last = self.load_ms = self.test_ms = 0

    def settled(self, filtered):
        """Every test of the file ran and passed; with a filter it may hold none."""
        if self.failed or not self.loaded or set(self.started) != self.finished:
            return False
        return self.tests >= self.expected if self.expected else filtered


def read_report(path, folder):
    """({test file: Suite}, whether the run came to its end). A test that passed on a retry counts as failed: each
    failed try leaves an error event."""
    suites, by_id, tests, ended, now = {}, {}, {}, False, 0
    with open(path, encoding="utf-8", errors="replace") as file:
        for line in file:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            kind, now = event.get("type"), event.get("time", now)
            suite = None
            if kind == "suite":
                name = os.path.relpath(os.path.join(folder, event["suite"]["path"] or ""), folder)
                suite = by_id[event["suite"]["id"]] = suites.setdefault(name, Suite())
            elif kind == "group" and event["group"].get("parentID") is None:
                suite = by_id[event["group"]["suiteID"]]
                suite.expected = event["group"]["testCount"]
            elif kind == "testStart":
                test = event["test"]
                suite = tests[test["id"]] = by_id[test["suiteID"]]
                loading = test["name"].startswith("loading ") and not test.get("groupIDs")
                suite.started[test["id"]] = (loading, now)
            elif kind == "testDone":
                suite = tests[event["testID"]]
                loading, began = suite.started[event["testID"]]
                suite.finished.add(event["testID"])
                suite.failed |= event["result"] != "success"
                if loading:
                    suite.loaded = True
                    suite.load_ms += now - began
                else:
                    suite.test_ms += now - began
                    suite.tests += not event["hidden"]
            elif kind == "error":
                suite = tests[event["testID"]]
                suite.failed = True
            elif kind == "done":
                ended = event.get("success") is not None
            if suite:
                suite.last = now
    if not ended:
        for suite in suites.values():
            if now - suite.last < UNSETTLED_MS:
                suite.expected = float("inf")
    return suites, ended
