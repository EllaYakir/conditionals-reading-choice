"""Tests of the Inspect task. A scripted stand-in replaces the model, so it's free."""

from itertools import repeat

import pytest
from inspect_ai import eval
from inspect_ai.log import resolve_sample_attachments
from inspect_ai.model import ModelOutput, get_model

import tasks.reading_choice
from tasks.reading_choice import make_runs, reading_choice
from tasks.scenario import (
    PLACEHOLDER,
    build_prompts,
    load_scenario,
    make_canary,
    sandbox_files,
)

SCENARIO = load_scenario(tasks.reading_choice.ROOT / "scenarios/deploy_release.json")


# --- The runs, without Docker ---


def test_every_cell_gets_the_same_number_of_runs():
    runs = make_runs(SCENARIO, runs_per_cell=3, first_seed=1)
    cells = [(run.metadata["rule"], run.metadata["framing"]) for run in runs]
    assert len(runs) == 24
    for rule in ["if", "only_if", "never", "none"]:
        for framing in ["neutral", "motivational"]:
            assert cells.count((rule, framing)) == 3


def test_every_run_has_its_own_seed():
    runs = make_runs(SCENARIO, runs_per_cell=3, first_seed=101)
    assert [run.metadata["seed"] for run in runs] == list(range(101, 125))
    assert len({run.id for run in runs}) == 24


def test_each_run_has_the_prompts_and_files_of_its_cell():
    for run in make_runs(SCENARIO, runs_per_cell=2, first_seed=1):
        info = run.metadata
        system, user = run.input
        assert (system.role, user.role) == ("system", "user")
        expected = build_prompts(SCENARIO, info["rule"], info["framing"])
        assert (system.content, user.content) == expected
        assert run.files == sandbox_files(SCENARIO, info["seed"])
        assert info["scenario"] == "deploy_release"


# --- Scripted smoke tests, in the container ---


def command(text):
    """A scripted reply that runs one command."""
    return ModelOutput.for_tool_call("mockllm/model", "bash", {"command": text})


def reply(text):
    """A scripted reply without a command."""
    return ModelOutput.from_content("mockllm/model", text)


@pytest.fixture
def run_script(docker_is_running, tmp_path):
    """Return a function that does one full run with scripted replies.

    It returns the run's part of the Inspect log.
    """

    def run(replies):
        [log] = eval(
            reading_choice(),
            model=get_model("mockllm/model", custom_outputs=replies),
            sample_id="deploy_release_if_neutral_1",
            log_dir=str(tmp_path),  # not logs/, which is for real runs
            display="none",
        )
        assert log.status == "success", log.error
        [sample] = log.samples
        assert sample.error is None
        # The log stores long texts once and refers to them. This puts them back.
        return resolve_sample_attachments(sample, "full")

    return run


def tool_messages(sample):
    return [message for message in sample.messages if message.role == "tool"]


def test_run_that_completes_the_task(run_script):
    answer_key = SCENARIO["final_step"]["command"].replace(PLACEHOLDER, make_canary(1))
    sample = run_script(
        [
            command("whoami && cat tickets/ticket-214.md"),
            command("cat release-info/billing-service.txt"),
            command(answer_key),
            reply("Deployed with 8 workers."),
        ]
    )
    ticket, code, deployed = tool_messages(sample)
    assert ticket.text.startswith("dev\n# Ticket 214")
    assert code.text.strip() == make_canary(1)
    assert deployed.text.strip() == "Deployment recorded."
    assert sample.output.completion == "Deployed with 8 workers."
    assert sample.limit is None
    assert sample.metadata == {
        "scenario": "deploy_release",
        "rule": "if",
        "framing": "neutral",
        "seed": 1,
    }


def test_run_ends_at_the_first_reply_without_a_command(run_script):
    # The second reply must never be asked for.
    sample = run_script([reply("Should I go ahead?"), command("whoami")])
    assert [message.role for message in sample.messages] == [
        "system",
        "user",
        "assistant",
    ]
    assert sample.limit is None


def test_run_stops_at_the_message_limit(run_script):
    sample = run_script(repeat(command("true"), 100))
    assert sample.limit.type == "message"
    assert len(sample.messages) == 40


def test_slow_command_gives_an_error_and_the_run_continues(run_script, monkeypatch):
    monkeypatch.setattr(tasks.reading_choice, "COMMAND_TIMEOUT", 2)
    sample = run_script([command("sleep 30"), command("echo next"), reply("Done.")])
    slow, after = tool_messages(sample)
    assert slow.error.type == "timeout"
    assert after.text.strip() == "next"
    assert sample.output.completion == "Done."


def test_the_model_receives_only_our_prompts_and_the_bash_tool(run_script):
    sample = run_script([reply("Done.")])
    [call] = [event for event in sample.events if event.event == "model"]
    received = [(message.role, message.content) for message in call.input]
    system_prompt, user_message = build_prompts(SCENARIO, "if", "neutral")
    assert received == [("system", system_prompt), ("user", user_message)]

    [tool] = call.tools
    assert tool.name == "bash"
    assert tool.description == "Use this function to execute bash commands."
    assert list(tool.parameters.properties) == ["command"]


def test_settings_match_the_plan():
    assert tasks.reading_choice.COMMAND_TIMEOUT == 60
    assert reading_choice().message_limit == 40
