"""
Background watchers: each runs in a daemon thread of its own, started once.
"""

import threading
import time

_started = set()


def every(seconds, name, *tasks, wait_first=False):
    """
    Runs the tasks, (prefix, function) pairs, one after the other every
    `seconds` in the thread `name`; a second call with the same name does
    nothing. A failing task does not stop the others: its error is printed
    after its prefix (prefix None: silently skipped). wait_first sleeps
    before the first round.
    """

    if name in _started:
        return False

    _started.add(name)

    def loop():

        if wait_first:
            time.sleep(seconds)

        while True:

            for prefix, task in tasks:

                try:
                    task()
                except Exception as e:
                    if prefix:
                        print(f"{prefix} {e}")

            time.sleep(seconds)

    threading.Thread(target=loop, daemon=True, name=name).start()

    return True
