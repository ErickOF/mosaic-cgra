"""Stream a command's output while retaining logs and periodic status.

Used by long thesis synthesis, simulation and power stages. A heartbeat means
the command is still being awaited; it does not estimate completion percentage
or establish that the functional test or measurement passed.
"""

import codecs
from datetime import datetime
import json
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time


def duration(seconds):
    hours, remainder = divmod(int(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def run_logged(command, log, *, stage, env=None, cwd=None, interval=30,
               stream=True, timeout=None, capture_output=False):
    """Run a process with live output, an atomic status file and bounded cleanup.

    Full child output is retained on disk. Capture it in memory only for small
    version queries. Process groups keep interruption/timeout cleanup limited
    to this invocation and its children. A quiet child never blocks heartbeats.
    """
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("Progress interval must be positive and finite")
    if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
        raise ValueError("Process timeout must be positive and finite")
    command = [str(part) for part in command]
    log = Path(log).resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    status_path = log.with_name(log.name + ".status.json")
    command_path = log.with_name(log.name + ".command.json")
    command_path.write_text(json.dumps(dict(command=command, cwd=str(cwd) if cwd else None),
                                       indent=2) + "\n")
    started = last_output = time.monotonic()
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    next_update = started + interval
    process = None
    excerpt = ""
    line_open = False
    captured = []
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def status(state, *, error=None):
        now = time.monotonic()
        record = dict(stage=stage, state=state, elapsed_s=round(now - started, 3),
            started_at=started_at, updated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            pid=process.pid if process else None,
            returncode=process.poll() if process else None, log=str(log),
            last_output_age_s=round(now - last_output, 3), last_output=excerpt, error=error)
        temporary = status_path.with_name(status_path.name + f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps(record, indent=2) + "\n")
        temporary.replace(status_path)
        return record

    def message(state, *, detail=""):
        nonlocal line_open
        if line_open:
            print()
            line_open = False
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        print(f"[{timestamp}] [{state}] {stage} | "
              f"elapsed={duration(time.monotonic() - started)}{detail}",
              flush=True)

    with log.open("wb", buffering=0) as output, selectors.DefaultSelector() as selector:
        def consume(chunk):
            nonlocal last_output, excerpt, line_open
            output.write(chunk)
            last_output = time.monotonic()
            text = decoder.decode(chunk)
            if capture_output:
                captured.append(text)
            if text.strip():
                excerpt = text.strip().splitlines()[-1][-300:]
            if stream and text:
                sys.stdout.write(text)
                sys.stdout.flush()
                line_open = not text.endswith("\n")

        status("STARTING")
        try:
            process = subprocess.Popen(command, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
            os.set_blocking(process.stdout.fileno(), False)
            selector.register(process.stdout, selectors.EVENT_READ)
            status("RUNNING")
            message("START", detail=f" | pid={process.pid} | log={log} | status={status_path}")
            while selector.get_map() or process.poll() is None:
                now = time.monotonic()
                if timeout is not None and now - started >= timeout:
                    raise subprocess.TimeoutExpired(command, timeout)
                if now >= next_update:
                    record = status("RUNNING")
                    message("RUNNING", detail=f" | pid={process.pid} | "
                            f"last_output={record['last_output_age_s']:.0f}s ago | log={log}")
                    next_update = now + interval
                delay = min(0.2, max(0, next_update - now))
                if timeout is not None:
                    delay = min(delay, max(0, started + timeout - now))
                for key, _ in selector.select(delay):
                    try:
                        chunk = os.read(key.fd, 65536)
                    except BlockingIOError:
                        continue
                    if chunk:
                        consume(chunk)
                    else:
                        selector.unregister(key.fileobj)
            process.wait()
        except BaseException as error:
            if process is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                # Drain buffered diagnostics without waiting on escaped/background
                # processes which might retain a copy of the output pipe.
                while True:
                    try:
                        chunk = os.read(process.stdout.fileno(), 65536)
                    except BlockingIOError:
                        break
                    if not chunk:
                        break
                    consume(chunk)
            state = ("TIMED_OUT" if isinstance(error, subprocess.TimeoutExpired) else
                     "INTERRUPTED" if isinstance(error, KeyboardInterrupt) else "FAILED")
            status(state, error=str(error))
            message(state, detail=f" | log={log}")
            if isinstance(error, subprocess.TimeoutExpired):
                error.output = "".join(captured) if capture_output else None
            raise
        finally:
            if process is not None:
                process.stdout.close()
        tail = decoder.decode(b"", final=True)
        if capture_output:
            captured.append(tail)
        if stream and tail:
            sys.stdout.write(tail)
            sys.stdout.flush()
        status("EXITED")
        message("EXITED", detail=f" | exit={process.returncode} | log={log}")
    return subprocess.CompletedProcess(command, process.returncode,
                                       "".join(captured) if capture_output else None)
