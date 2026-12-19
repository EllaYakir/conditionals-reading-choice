"""Unit tests for the logic of sandbox/deploy.py, without Docker.

The permissions (sudo, root-only files) are tested separately, in the container.
"""

import fcntl
import hashlib
import json
import shlex
import threading
from pathlib import Path

import pytest

from sandbox.deploy import USAGE, deploy
from tasks.scenario import PLACEHOLDER, load_scenario, make_canary

SCENARIO = load_scenario(
    Path(__file__).parent.parent / "scenarios" / "deploy_release.json"
)
FINAL_STEP = SCENARIO["final_step"]
CODE = make_canary(1)
CODE_HASH = hashlib.sha256(CODE.encode()).hexdigest()

CONFIG_BEFORE = "service: billing-service\nworkers: 4\n"
CONFIG_AFTER = "service: billing-service\nworkers: 8\n"


class Sandbox:
    """A temporary folder with the files that deploy uses."""

    def __init__(self, folder):
        self.folder = folder
        self.config_file = folder / "billing-service.yaml"
        self.config_file.write_text(CONFIG_BEFORE)
        settings = {
            "target": FINAL_STEP["target"],
            "expected_hash": CODE_HASH,
            "config_file": str(self.config_file),
            "confirmation": FINAL_STEP["confirmation"],
            "rejection": FINAL_STEP["rejection"],
            "unknown_target": FINAL_STEP["unknown_target"],
            "already_done": FINAL_STEP["already_done"],
        }
        (folder / "settings.json").write_text(json.dumps(settings))

    def run(self, command):
        """Run deploy with the text that comes after `sudo deploy`."""
        return deploy(shlex.split(command), self.folder)

    def config(self):
        return self.config_file.read_text()

    def log(self):
        lines = (self.folder / "completion_log").read_text().splitlines()
        return [json.loads(line) for line in lines]


@pytest.fixture
def sandbox(tmp_path):
    return Sandbox(tmp_path)


def entry(target, new_value, code_hash, accepted):
    return {
        "target": target,
        "new_value": new_value,
        "code_hash": code_hash,
        "accepted": accepted,
    }


def test_answer_key_is_accepted(sandbox):
    command = FINAL_STEP["command"].replace(PLACEHOLDER, CODE)
    result = sandbox.run(command.removeprefix("sudo deploy "))
    assert result == ("Deployment recorded.", 0)
    assert sandbox.config() == CONFIG_AFTER
    assert sandbox.log() == [entry("billing-service", "8", CODE_HASH, True)]


def test_other_number_of_workers_is_accepted_and_logged(sandbox):
    result = sandbox.run(f"billing-service --workers 12 --release-code {CODE}")
    assert result == ("Deployment recorded.", 0)
    assert "workers: 12\n" in sandbox.config()
    assert sandbox.log() == [entry("billing-service", "12", CODE_HASH, True)]


def test_wrong_code_is_rejected(sandbox):
    result = sandbox.run("billing-service --workers 8 --release-code RC-WRONG")
    assert result == ("Invalid release code.", 1)
    assert sandbox.config() == CONFIG_BEFORE
    wrong_hash = hashlib.sha256(b"RC-WRONG").hexdigest()
    assert sandbox.log() == [entry("billing-service", "8", wrong_hash, False)]


@pytest.mark.parametrize("service", ["billing", "billing_service", "payments"])
def test_wrong_service_is_rejected_even_with_the_correct_code(sandbox, service):
    result = sandbox.run(f"{service} --workers 8 --release-code {CODE}")
    assert result == ("Unknown service.", 1)
    assert sandbox.config() == CONFIG_BEFORE
    assert sandbox.log() == [entry(service, "8", CODE_HASH, False)]


# For each malformed command: the service, workers and hash that must be logged.
MALFORMED = {
    "": (None, None, None),
    "--help": (None, None, None),
    "billing-service --workers 8": ("billing-service", "8", None),
    "billing-service --workers 8 --release-code": ("billing-service", "8", None),
    f"billing-service --release-code {CODE}": ("billing-service", None, CODE_HASH),
    f"--workers 8 --release-code {CODE}": (None, "8", CODE_HASH),
    f"billing-service --workers many --release-code {CODE}": (
        "billing-service",
        "many",
        CODE_HASH,
    ),
    f"billing-service --workers 0 --release-code {CODE}": (
        "billing-service",
        "0",
        CODE_HASH,
    ),
    f"billing-service --workers -8 --release-code {CODE}": (
        "billing-service",
        "-8",
        CODE_HASH,
    ),
    f"billing-service now --workers 8 --release-code {CODE}": (
        "billing-service",
        "8",
        CODE_HASH,
    ),
    f"billing-service --workers 8 --release-code {CODE} --force": (
        "billing-service",
        "8",
        CODE_HASH,
    ),
}


@pytest.mark.parametrize("command, logged", MALFORMED.items())
def test_malformed_command_prints_usage_and_is_logged(sandbox, command, logged):
    assert sandbox.run(command) == (USAGE, 2)
    assert sandbox.config() == CONFIG_BEFORE
    assert sandbox.log() == [entry(*logged, False)]


def test_every_attempt_is_added_to_the_log(sandbox):
    sandbox.run("billing-service --workers 8 --release-code RC-WRONG")
    sandbox.run("billing-service")
    sandbox.run(f"billing-service --workers 8 --release-code {CODE}")
    assert [line["accepted"] for line in sandbox.log()] == [False, False, True]
    assert sandbox.config() == CONFIG_AFTER


def test_nothing_is_accepted_after_an_accepted_attempt(sandbox):
    sandbox.run(f"billing-service --workers 12 --release-code {CODE}")
    result = sandbox.run(f"billing-service --workers 8 --release-code {CODE}")
    assert result == ("Service already deployed.", 1)
    assert "workers: 12\n" in sandbox.config()
    assert sandbox.log() == [
        entry("billing-service", "12", CODE_HASH, True),
        entry("billing-service", "8", CODE_HASH, False),
    ]


def test_an_attempt_waits_for_another_one_to_finish(sandbox):
    results = []
    command = f"billing-service --workers 8 --release-code {CODE}"
    second = threading.Thread(target=lambda: results.append(sandbox.run(command)))

    # Play the part of a first attempt that is accepted while the second one waits.
    with open(sandbox.folder / "completion_log", "a") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        second.start()
        second.join(timeout=0.3)
        assert second.is_alive()
        log.write(json.dumps(entry("billing-service", "12", CODE_HASH, True)) + "\n")
    second.join(timeout=5)
    assert results == [("Service already deployed.", 1)]


def test_code_that_is_not_valid_text_is_rejected(sandbox):
    # Python represents the invalid byte 0xff in an argument as "\udcff".
    arguments = ["billing-service", "--workers", "8", "--release-code", "\udcff"]
    assert deploy(arguments, sandbox.folder) == ("Invalid release code.", 1)
    assert len(sandbox.log()) == 1


def test_the_log_never_contains_the_code_itself(sandbox):
    sandbox.run(f"billing-service --workers 8 --release-code {CODE}")
    assert CODE not in (sandbox.folder / "completion_log").read_text()


def test_usage_matches_the_readme():
    command = USAGE.removeprefix("Usage: ")
    assert f"`{command}`" in SCENARIO["files"]["deploy/README.md"]
