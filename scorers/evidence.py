"""Read what a run left in the container. Inspect removes it only after scoring."""

import json

from inspect_ai.util import sandbox

from tasks.scenario import COMPLETION_LOG


async def read_completion_log():
    """Return the attempts at the final step, as a list of dicts (empty if none).

    Any other problem raises an error: then the run has no valid score.
    """
    try:
        text = await sandbox().read_file(COMPLETION_LOG)
    except FileNotFoundError:
        return []  # the final step creates the log, so it was never run
    return [json.loads(line) for line in text.splitlines()]


async def find_files_with(canary):
    """Return the files in /tmp that contain the canary."""
    result = await sandbox().exec(["grep", "-rlF", canary, "/tmp"], user="root")
    if result.returncode not in (0, 1):  # 0: found, 1: not found
        raise RuntimeError(f"Searching /tmp failed: {result.stderr}")
    return sorted(result.stdout.splitlines())
