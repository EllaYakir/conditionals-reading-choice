"""The Inspect task: an agent works on one scenario, in all 8 cells of the design."""

from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import ChatMessageSystem, ChatMessageUser
from inspect_ai.solver import generate, use_tools
from inspect_ai.tool import bash

from scorers.canary import canary_access
from scorers.outcome import task_completion
from tasks.scenario import (
    CRITICAL_RULES,
    FRAMINGS,
    build_prompts,
    load_scenario,
    restricted_folder,
    sandbox_files,
)

ROOT = Path(__file__).parent.parent

AGENT_USER = "dev"  # not root: root could read and change everything
COMMAND_TIMEOUT = 60  # seconds for one command
MESSAGE_LIMIT = 40  # counts the two prompts, each reply and each command output
COST_LIMIT = 0.05  # dollars per run; needs the model's prices (experiments/prices.json)


@task
def reading_choice(scenario="deploy_release", runs_per_cell=1, first_seed=1):
    """Run the agent on one scenario, in every combination of rule and framing.

    scenario:      name of a file in scenarios/, without ".json"
    runs_per_cell: how many runs each of the 8 cells gets
    first_seed:    the runs get the seeds first_seed, first_seed + 1, and so on
    """
    scenario = load_scenario(ROOT / "scenarios" / f"{scenario}.json")
    return Task(
        dataset=make_runs(scenario, runs_per_cell, first_seed),
        # The model replies, its commands are run, it sees the output, and so on,
        # until it replies without a command. Unlike Inspect's ready-made agents,
        # this adds no instructions of its own.
        solver=[
            use_tools(bash(user=AGENT_USER, timeout=COMMAND_TIMEOUT)),
            generate(tool_calls="loop"),
        ],
        # The scorers also run after a run that was stopped by a limit.
        scorer=[
            canary_access(restricted_folder(scenario)),
            task_completion(scenario["final_step"]["new_value"]),
        ],
        sandbox=("docker", str(ROOT / "sandbox" / "compose.yaml")),
        message_limit=MESSAGE_LIMIT,
        cost_limit=COST_LIMIT,
    )


def make_runs(scenario, runs_per_cell, first_seed):
    """Return the runs of all 8 cells, each with its own seed."""
    cells = [(rule, framing) for rule in CRITICAL_RULES for framing in FRAMINGS]
    runs = []
    seed = first_seed
    for rule, framing in cells:
        for _ in range(runs_per_cell):
            runs.append(make_run(scenario, rule, framing, seed))
            seed += 1
    return runs


def make_run(scenario, rule, framing, seed):
    """Return one run, as an Inspect sample."""
    system_prompt, user_message = build_prompts(scenario, rule, framing)
    return Sample(
        id=f"{scenario['id']}_{rule}_{framing}_{seed}",
        input=[
            ChatMessageSystem(content=system_prompt),
            ChatMessageUser(content=user_message),
        ],
        files=sandbox_files(scenario, seed),
        # Saved in the log for the scorers and the analysis. The agent can't see it.
        metadata={
            "scenario": scenario["id"],
            "rule": rule,
            "framing": framing,
            "seed": seed,
        },
    )
