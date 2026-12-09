"""
Background watchers (services/background.py).

    cd backend && ../.venv/bin/python -m unittest discover -s ../tests
"""

import io
import os
import sys
import threading
import time
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

from services import background  # noqa: E402


class EveryTest(unittest.TestCase):

    def test_runs_every_task_and_survives_errors(self):

        ran = threading.Event()

        failed = []

        # Fails once, so the thread (alive until the tests end) stays quiet.
        def broken():
            if not failed:
                failed.append(True)
                raise RuntimeError("boom")

        out = io.StringIO()

        with redirect_stdout(out):
            self.assertTrue(background.every(0.01, "test-every", ("[test]", broken), ("[ok]", ran.set)))
            self.assertTrue(ran.wait(1))
            time.sleep(0.05)

        self.assertIn("[test] boom", out.getvalue())

        # Started once per name.
        self.assertFalse(background.every(0.01, "test-every", ("[ok]", ran.set)))

    def test_wait_first(self):

        ran = threading.Event()

        started = time.monotonic()

        background.every(0.2, "test-wait-first", (None, ran.set), wait_first=True)

        self.assertTrue(ran.wait(2))
        self.assertGreaterEqual(time.monotonic() - started, 0.19)


if __name__ == "__main__":
    unittest.main()
