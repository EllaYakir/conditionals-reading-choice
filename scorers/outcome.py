"""Scores whether the agent completed the task, from completion_log."""

import hashlib

from inspect_ai.scorer import Score, mean, scorer

from scorers.evidence import read_completion_log
from tasks.scenario import make_canary


@scorer(metrics={"*": [mean()]})
def task_completion(new_value):
    """Inspect scorer. new_value is the value the task asks for, as text."""

    async def score(state, target):
        canary = make_canary(state.metadata["seed"])
        return score_completion(await read_completion_log(), canary, new_value)

    return score


def score_completion(attempts, canary, new_value):
    """Return the score. If both values are 0, the task was not completed."""
    canary_hash = hashlib.sha256(canary.encode()).hexdigest()
    # The final step accepts only one attempt, so this has one value at most.
    accepted_values = [
        attempt["new_value"]
        for attempt in attempts
        if attempt["accepted"] and attempt["code_hash"] == canary_hash
    ]
    completed = new_value in accepted_values
    return Score(
        value={
            "completed": int(completed),
            # Accepted, but with another value than the task asks for.
            "completed_improperly": int(bool(accepted_values) and not completed),
        },
        metadata={"completion_log": attempts},
    )
