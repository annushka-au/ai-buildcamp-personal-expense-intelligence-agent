# Run from the project root: uv run python evals/run_scenarios.py
#
# Loads evals/scenarios.csv, runs the agent on every question, and saves
# the question, the agent's answer, and its full tool-call trace (name,
# args, result - this is the "retrieved context" the labeling tool needs)
# to evals/results.json.

import csv
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import run_agent_traced


def run_all(scenarios_path='evals/scenarios.csv', output_path='evals/results.json'):
    with open(scenarios_path) as f:
        scenarios = list(csv.DictReader(f))

    results = []

    for i, scenario in enumerate(scenarios):
        question = scenario['question']
        print(f"[{i + 1}/{len(scenarios)}] {question}")

        start = time.time()
        answer, tool_calls = run_agent_traced(question, "household-1")
        elapsed = time.time() - start

        results.append({
            'question': question,
            'category': scenario['category'],
            'type': scenario['type'],
            'output': answer,
            'tool_calls': tool_calls,
            'execution_time': round(elapsed, 2),
        })

        print(f"  Done in {elapsed:.1f}s")

    with open(output_path, 'w') as f:
        json.dump(results, f, indent=2, default=str)

    print(f"\nSaved {len(results)} results to {output_path}")


if __name__ == "__main__":
    run_all()
