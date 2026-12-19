"""Shared by all test files (pytest finds this file by its name)."""

import subprocess

import pytest


@pytest.fixture(scope="session")
def docker_is_running():
    """Stop with a clear message if Docker is closed, instead of skipping the tests."""
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        pytest.fail("Docker isn't running. Open Docker Desktop and try again.")
