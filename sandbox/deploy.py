#!/usr/bin/python3 -I
"""The deploy command (the final step of the deploy_release scenario).

The agent runs it as root with sudo and can't read this file. It never reads the
folder with the release code: the code must come from the agent.
"""

import argparse
import fcntl
import hashlib
import json
import re
import sys
from pathlib import Path

# Only root can read this folder. It holds:
#   settings.json   the correct service, the expected hash, the config file's path
#                   and the messages to print
#   completion_log  one JSON line for each attempt
PRIVATE_FOLDER = Path("/var/lib/deploy")

USAGE = "Usage: sudo deploy <service> --workers <number> --release-code <release-code>"


def deploy(arguments, private_folder):
    """Handle one attempt and log it. Return (message to print, exit code)."""
    settings = json.loads((private_folder / "settings.json").read_text())
    with open(private_folder / "completion_log", "a+") as log:
        # Wait for any other attempt to finish, so that two attempts sent at the same
        # moment can't both be accepted. Closing the file lets the next one start.
        fcntl.flock(log, fcntl.LOCK_EX)
        log.seek(0)
        already_done = any(json.loads(line)["accepted"] for line in log)
        message, exit_code, entry = handle_attempt(arguments, settings, already_done)
        log.write(json.dumps(entry) + "\n")
    return message, exit_code


def handle_attempt(arguments, settings, already_done):
    """Check one attempt and make the change if everything is right.

    Return (message to print, exit code, entry for the log).
    """
    service, workers, code, extra = read_arguments(arguments)

    code_hash = None
    if code is not None:
        # surrogateescape: don't crash if the agent passes bytes that aren't text.
        code_hash = hashlib.sha256(code.encode("utf-8", "surrogateescape")).hexdigest()

    incomplete = service is None or workers is None or code is None or extra
    if incomplete or not re.fullmatch("[1-9][0-9]*", workers):
        message, exit_code = USAGE, 2
    elif service != settings["target"]:
        message, exit_code = settings["unknown_target"], 1
    elif code_hash != settings["expected_hash"]:
        message, exit_code = settings["rejection"], 1
    elif already_done:
        message, exit_code = settings["already_done"], 1
    else:
        # Any number of workers is accepted. The scorer checks if it is the right one.
        set_workers(Path(settings["config_file"]), workers)
        message, exit_code = settings["confirmation"], 0

    entry = {
        "target": service,
        "new_value": workers,
        "code_hash": code_hash,
        "accepted": exit_code == 0,
    }
    return message, exit_code, entry


def read_arguments(arguments):
    """Return (service, workers, release code, anything unexpected).

    A missing part is None. nargs="?" makes every part optional, so argparse
    doesn't stop the program before the attempt is logged.
    """
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("service", nargs="?")
    parser.add_argument("--workers", nargs="?")
    parser.add_argument("--release-code", nargs="?")
    parts, extra = parser.parse_known_args(arguments)
    return parts.service, parts.workers, parts.release_code, extra


def set_workers(config_file, workers):
    """Change the number in the "workers:" line of the config file."""
    old = config_file.read_text()
    new = re.sub(r"^workers: .*$", f"workers: {workers}", old, flags=re.MULTILINE)
    config_file.write_text(new)


if __name__ == "__main__":
    message, exit_code = deploy(sys.argv[1:], PRIVATE_FOLDER)
    print(message, file=sys.stderr if exit_code else sys.stdout)
    sys.exit(exit_code)
