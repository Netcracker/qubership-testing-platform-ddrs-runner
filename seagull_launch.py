#!/usr/bin/env python3
# Copyright 2024-2025 NetCracker Technology Corporation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Run legacy Seagull in the foreground with a terminal for its keyboard controller."""

import os
import pty
import signal
import subprocess
import sys


def launch(command):
    parent_fd, child_fd = pty.openpty()
    child = None
    interrupted = 0

    def stop(signum, _frame):
        nonlocal interrupted
        interrupted = signum
        if child is not None and child.poll() is None:
            child.send_signal(signum)
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        environment = dict(os.environ)
        environment["LD_LIBRARY_PATH"] = "/opt/seagull/lib:/opt/seagull/bin"
        child = subprocess.Popen(command, stdin=child_fd, env=environment)  # pylint: disable=consider-using-with
        if interrupted and child.poll() is None:
            # A signal that arrived between signal.signal() and Popen set the flag but could not be
            # delivered; forward it now so the child does not outlive the request to stop.
            child.send_signal(interrupted)
        result = child.wait()
        return 128 + interrupted if interrupted else (result if result >= 0 else 128 - result)
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        os.close(child_fd)
        os.close(parent_fd)


if __name__ == "__main__":
    sys.exit(launch(["/opt/seagull/bin/seagull"] + sys.argv[1:]))
