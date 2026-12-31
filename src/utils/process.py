#!/usr/bin/env python3
#
# Copyright (c) 2025 YunoHost Contributors
#
# This file is part of YunoHost (see https://yunohost.org)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as
# published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.
#

import array
import fcntl
import logging
import os
import subprocess
import termios

# FIXME: wtf ? what was that x_x
# Prevent to import subprocess only for common classes
# CalledProcessError = subprocess.CalledProcessError

logger = logging.getLogger("yunohost.utils.process")


def check_output(args, stderr=subprocess.STDOUT, shell=True, **kwargs) -> str:
    """Run command with arguments and return its output as a byte string

    Overwrite some of the arguments to capture standard error in the result
    and use shell by default before calling subprocess.check_output.

    """
    return (
        subprocess.check_output(args, stderr=stderr, shell=shell, **kwargs)
        .decode("utf-8", errors="replace")
        .strip()
    )


def call_async_output(args, callback, **kwargs) -> int | None:
    """Run command and provide its output asynchronously

    Run command with arguments and wait for it to complete to return the
    returncode attribute. The `callback` can be a method or a 2-tuple of
    methods - for stdout and stderr respectively - which must take one
    byte string argument. It will be called each time the command produces
    some output.

    The stdout and stderr additional arguments for the Popen constructor
    are not allowed as they are used internally.

    Keyword arguments:
        - args -- String or sequence of program arguments
        - callback -- Method or object to call with output as argument
        - kwargs -- Additional arguments for the Popen constructor

    Returns:
        Exit status of the command

    """
    from queue import Empty, Queue

    for a in ["stdout", "stderr"]:
        if a in kwargs:
            raise ValueError("%s argument not allowed, it will be overridden." % a)

    log_queue: Queue = Queue()

    kwargs["stdout"] = LogPipe(callback[0], log_queue)
    kwargs["stderr"] = LogPipe(callback[1], log_queue)
    stdinfo = LogPipe(callback[2], log_queue) if len(callback) >= 3 else None
    if stdinfo:
        kwargs["pass_fds"] = [stdinfo.fdWrite]
        if "env" not in kwargs:
            kwargs["env"] = os.environ
        kwargs["env"]["YNH_STDINFO"] = str(stdinfo.fdWrite)

    if "env" in kwargs and not all(isinstance(v, str) for v in kwargs["env"].values()):
        logger.warning(
            "While trying to call call_async_output: env contained non-string values, probably gonna cause issue in Popen(...)"
        )

    try:
        p = subprocess.Popen(args, **kwargs)

        # NB: this is also the time we may uselessly wait after the end of the command, which
        # matters because we run a lot of small scripts (eg 30+ hooks during a regen-conf)
        polling_period = 0.02
        pipes = [pipe for pipe in (kwargs["stdout"], kwargs["stderr"], stdinfo) if pipe]
        while True:
            is_running = p.poll() is None
            try:
                while True:
                    callback, message = log_queue.get(True, polling_period)
                    callback(message)
            except Empty:
                pass

            # Once the command is over, make sure that we did read everything it wrote
            if not is_running and not any(pipe.has_unread_data() for pipe in pipes):
                break
    finally:
        kwargs["stdout"].close()
        kwargs["stderr"].close()
        if stdinfo:
            stdinfo.close()

    return p.poll()


# cf https://stackoverflow.com/questions/9192539
# The API uses monkey.patch_all() and we have to switch to a proper greenlet
# thread for the LogPipe stuff to work properly (maybe we should also enable
# gevent on the CLI, idk...)
from gevent import monkey

if monkey.is_module_patched("threading"):
    from gevent import Greenlet
    from gevent.fileobject import FileObjectThread

    Thread = Greenlet
else:
    from threading import Thread  # type: ignore[assignment]

    FileObjectThread = os.fdopen  # type: ignore[assignment,misc]


class LogPipe(Thread):  # type: ignore[valid-type,misc] # Don't know why mypy doesnt like this
    # Adapted from https://codereview.stackexchange.com/a/17959
    def __init__(self, log_callback, queue):
        """Setup the object with a logger and a loglevel
        and start the thread
        """
        Thread.__init__(self)
        self.daemon = False
        self.log_callback = log_callback

        self.fdRead, self.fdWrite = os.pipe()
        self.pipeReader = FileObjectThread(self.fdRead, "rb")

        self.queue = queue

        self.start()

    def fileno(self):
        """Return the write file descriptor of the pipe"""
        return self.fdWrite

    def run(self):
        """Run the thread, logging everything."""
        for line in iter(self.pipeReader.readline, b""):
            self.queue.put(
                (self.log_callback, line.decode("utf-8", errors="replace").strip("\n"))
            )

        self.pipeReader.close()

    def has_unread_data(self) -> bool:
        """Check if there's something in the pipe that wasn't read by the thread yet"""
        size = array.array("i", [0])
        try:
            fcntl.ioctl(self.fdRead, termios.FIONREAD, size)
        except OSError:
            return False
        return size[0] > 0

    def close(self):
        """Close the write end of the pipe."""
        os.close(self.fdWrite)
