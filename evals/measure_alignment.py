# Run from the project root: uv run python evals/measure_alignment.py
#
# Compares the judge's labels (results_judged.json) against the human
# labels (label_review.csv) and reports TP/FP/FN/TN plus
# accuracy/precision/recall, treating "bad" as the positive class.

import csv
import json

with open("evals/results_judged.json") as f:
    judged = json.load(f)

with open("evals/label_review.csv") as f:
    human = {row["question"]: row for row in csv.DictReader(f)}

tp = fp = fn = tn = 0
mismatches = []

for row in judged:
    question = row["question"]
    judge_label = row["judge_label"]
    human_label = human[question]["label"].lower()

    if judge_label == "bad" and human_label == "bad":
        tp += 1
    elif judge_label == "bad" and human_label == "good":
        fp += 1
        mismatches.append(row)
    elif judge_label == "good" and human_label == "bad":
        fn += 1
        mismatches.append(row)
    else:
        tn += 1

total = tp + fp + fn + tn
accuracy = (tp + tn) / total
precision = tp / (tp + fp) if (tp + fp) else float("nan")
recall = tp / (tp + fn) if (tp + fn) else float("nan")

print(f"TP={tp}  FP={fp}  FN={fn}  TN={tn}  (total={total})")
print(f"accuracy  = {accuracy:.3f}")
print(f"precision = {precision:.3f}")
print(f"recall    = {recall:.3f}")

print()
print(f"Disagreements ({len(mismatches)}):")
for row in mismatches:
    h = human[row["question"]]
    print(f"- \"{row['question']}\"")
    print(f"    human={h['label']} ({h['reasoning']})")
    print(f"    judge={row['judge_label']} ({row['judge_reasoning']})")
    print()
