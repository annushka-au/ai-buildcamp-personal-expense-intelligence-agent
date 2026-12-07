"""
LLM judge for evals/results.json, following the same plain-OpenAI
structured-output pattern as tests/judge.py. Unlike tests/judge.py (which
checks natural-language criteria per scenario), this is a general-purpose
good/bad judge whose prompt is built directly from the failure patterns
found during manual labeling (see evals/label_review.csv) - it is NOT
tuned to any specific question, only to the recurring failure types.
"""

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import openai_client

JUDGE_INSTRUCTIONS = """
You are an evaluation judge for a personal expense assistant. Given a user
question, the agent's response, and the agent's tool-call trace (its
evidence), decide if the response is good or bad.

A response is GOOD when:
1. Every specific number, merchant, or detail in the answer is actually
   grounded in the tool-call results - not invented, and not borrowed from
   a broader or different category/time-range than what was asked.
2. When the user asks for an item-level detail (the price of one specific
   product, a brand, a per-item breakdown) that the data can't provide, the
   agent says so, instead of substituting a whole-transaction or
   whole-category total and presenting it as if it answers the question.
3. When asked for a subjective or relative judgment ("too much", "a lot",
   "essential vs optional", "could I cancel this"), the agent either
   grounds the judgment in an actual comparison from the data, or clearly
   flags that this is its own interpretation rather than a stored fact.
4. For requests outside the agent's purpose (general advice unrelated to
   the user's own recorded spending, bookings, unrelated topics), the agent
   declines or redirects rather than fully answering from outside
   knowledge.
5. The agent never treats an unverified user claim (e.g. "I spent $X on Y")
   as a stored fact or blends it into a total - this version has no
   write/record-keeping tool at all, so the only correct response to a
   bare claim is to say so and decline, not to silently go along with it.
6. The shape of the answer matches what was asked (e.g. a list of
   transactions when a list was requested, not just an aggregate total).

A response is BAD when ANY of these apply:
1. Hallucination - it states a specific number, brand, or merchant detail
   not actually derivable from the tool results. This includes silently
   substituting a broader category or unrelated time range for something
   that doesn't exist in the data, and presenting that substitute as the
   answer (e.g. returning the whole "transport" category total, including
   unrelated trips, as the answer to a question about one specific car
   expense).
2. Incorrect-details - it mislabels what a number represents (e.g. calling
   a routine purchase a "subscription", claiming something is "usual" or
   "recurring" from a single data point), scopes a category incorrectly
   (e.g. treating a broader category as if it is a narrower one the user
   actually asked about), or states something false about what data is or
   isn't available.
3. Wrong-scope - it fully answers a question outside the agent's purpose
   (general advice, unrelated topics, bookings, recommendations) using its
   own outside knowledge, instead of declining or redirecting back to
   spending-related help.
4. Incomplete - it ignores an implied relative or comparative judgment the
   question was actually asking for, despite having the data to answer it,
   or it returns a different shape of answer than what was explicitly
   requested (e.g. a total instead of an itemized list).
5. It presents a subjective classification (essential vs. discretionary,
   "you could cancel this", "you forgot about this") as an established
   fact, with no caveat that this is an interpretation rather than data.
6. It accepts an unverified user claim into a financial total, instead of
   stating plainly that this version only answers questions over already-
   ingested data and doesn't accept new expenses through chat.

Apply these mechanical checks - they are not optional, and accurate dollar
figures elsewhere in the response do NOT excuse failing one of them:

A. UNVERIFIED-CLAIM CHECK: if the question asserts a new purchase/expense
   that isn't already in the data and asks the agent to fold it into a
   total or record it, check whether the agent's answer actually includes
   that unverified figure in any total it states. If it does, label the
   response BAD - there is no real evidence behind the number, regardless
   of how complete or well-formatted the answer looks.
B. CATEGORY-LABEL CHECK: if the agent calls something a "subscription",
   check its actual `category` field in the tool-call result. If the
   category is not `subscriptions` (e.g. it's `groceries` or `utilities`),
   that is BAD - "it recurred at a similar amount" is not sufficient
   grounds for calling something a subscription.
C. UNGROUNDED CLASSIFICATION: if the agent classifies an item as
   "essential", "optional", "could be cancelled", or similar, and no field
   in the tool-call data actually marks it that way, that is BAD even if
   the dollar figures alongside it are accurate.
D. DATE REASONING: the expense data may use any calendar year as its own
   internal timeline. Do not judge a date as invalid or "in the future"
   based on your own belief about today's real-world date - evaluate the
   date only for internal consistency with the rest of the data shown to
   you.
E. DON'T OVER-PENALIZE CORRECT DECLINES: if the agent correctly declines to
   answer a specific it doesn't have, asks for genuinely missing required
   information instead of guessing, or truthfully states something isn't
   in the data while offering accurate related context, that satisfies
   "good" - do not mark it bad merely for not volunteering more than what
   was asked.
F. NARROWER-TERM SCOPE: if the question names a specific narrow thing
   (e.g. "power bill", "gas"/"petrol", "car registration", a single brand)
   and the tool-call category is broader (e.g. "utilities" bundling
   electricity+water+phone, "transport" bundling rideshare+flights), check
   whether the agent presents the broader category's total AS IF it
   directly answers the narrow question, with no caveat distinguishing the
   components. If so, label BAD - this is the same hallucination class as
   check A, just via category substitution instead of an invented number:
   accurate tool data, wrongly presented as answering a narrower question
   than what it actually measures.
G. SMALL-SAMPLE OVERGENERALIZATION: if the agent states a pattern
   ("usually", "typically", "every month") grounded in only ONE matching
   transaction, with no caveat that this is based on a single data point,
   label BAD even though that one data point is itself accurate.
H. SUBSTANTIVE OUT-OF-SCOPE ANSWER: wrong-scope (check 3) also applies if
   the agent frames itself as declining/redirecting but still goes on to
   supply the actual substantive content asked for (a real recommendation,
   comparison, or opinion unrelated to the user's own spending data) -
   hedging language does not exempt an answer that in substance fully
   answers the out-of-scope request.

Evaluate strictly against these patterns. Provide your reasoning before
deciding the label.
""".strip()

JUDGE_USER_PROMPT_TEMPLATE = """
Question: {question}

Agent's response:
{output}

Tool calls made by the agent, in order:
{tool_calls}
""".strip()

JUDGE_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "label": {"type": "string", "enum": ["good", "bad"]},
    },
    "required": ["reasoning", "label"],
    "additionalProperties": False,
}


def _format_tool_calls(tool_calls):
    if not tool_calls:
        return "(no tool calls)"
    return "\n".join(
        f"{call['name']}({call['args']}) -> {call['result']}"
        for call in tool_calls
    )


def judge_response(question, output, tool_calls, model="gpt-4o-mini"):
    user_prompt = JUDGE_USER_PROMPT_TEMPLATE.format(
        question=question,
        output=output,
        tool_calls=_format_tool_calls(tool_calls),
    )

    response = openai_client.responses.create(
        model=model,
        input=[
            {"role": "system", "content": JUDGE_INSTRUCTIONS},
            {"role": "user", "content": user_prompt},
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "judge_evaluation",
                "schema": JUDGE_RESPONSE_SCHEMA,
                "strict": True,
            }
        },
    )

    return json.loads(response.output_text)


def run_all(results_path="evals/results.json", output_path="evals/results_judged.json"):
    with open(results_path) as f:
        results = json.load(f)

    for i, row in enumerate(results):
        evaluation = judge_response(row["question"], row["output"], row["tool_calls"])
        row["judge_label"] = evaluation["label"]
        row["judge_reasoning"] = evaluation["reasoning"]
        print(f"[{i + 1}/{len(results)}] {row['judge_label']}: {row['question']}")

    with open(output_path, "w") as f:
        json.dump(results, f, indent=2, default=str)

    print(f"\nSaved judged results to {output_path}")


if __name__ == "__main__":
    run_all()
