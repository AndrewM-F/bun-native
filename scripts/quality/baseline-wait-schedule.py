"""CPython 3.12 scheduling probe for the historical Linux cancellation test.

Loaded as sitecustomize only in the isolated comparison job. Leave the original
parent's SIGTERM delivery, Popen, wait lock and child readiness protocol intact.
"""

import faulthandler
import inspect
import os
import subprocess
import sys
import time


def observe(frame, event, _arg):
    if event == "call" and frame.f_code is subprocess.Popen._wait.__code__:
        return delay
    return None


def delay(frame, event, _arg):
    if event == "line" and frame.f_lineno == boundary:
        sys.settrace(None)
        lock = frame.f_locals["self"]._waitpid_lock
        print(
            f"wait line {boundary}, lock held: {lock.locked()}", file=trace, flush=True
        )
        faulthandler.dump_traceback_later(2, file=trace)
        time.sleep(0.25)
    return delay


if (
    __name__ == "sitecustomize"
    and len(sys.argv) == 3
    and sys.argv[0] == "-c"
    and sys.argv[2].endswith("/trial.log")
):
    lines, first = inspect.getsourcelines(subprocess.Popen._wait)
    index = next(
        i
        for i, line in enumerate(lines)
        if "if self._waitpid_lock.acquire(False)" in line
    )
    if lines[index + 1].strip() != "try:":
        raise RuntimeError("CPython wait lock guard changed")
    boundary = first + index + 1
    trace = open(os.environ["SCHEDULE_TRACE"], "x")  # noqa: SIM115 - retained for faulthandler
    sys.settrace(observe)
