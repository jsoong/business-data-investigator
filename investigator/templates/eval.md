{% set question_of = asked %}
{% set without_rules = runs and "<!-- metric rules -->" not in runs[0].exchanges[0].request.system %}
# {{ "Experiment, not a fix" if without_rules else "Repeated runs" }}: {{ tag }}

Written by `python -m investigator eval --tag {{ tag }}` from the saved answers in `runs/eval-{{ tag }}/`. Don’t edit it by hand.

This is a demonstration, not proof of reliability. Three runs can’t separate a small improvement from luck: a question that passes two times in three still goes 3 of 3 about 30% of the time.

{% if without_rules %}
In this set, the four metric rules were left out of the system prompt, to see what they do.

{% endif %}
Each question is asked {{ repeats }} times, live, on the extended data. Question 2 follows question 1. Code scores the model’s own report, not the lines that code adds.

- Model: {{ runs|map(attribute="model.id")|unique|join(", ") or "none yet" }}, {{ runs|map(attribute="model.effort")|unique|join(", ") }} effort
- Code version: {{ runs|map(attribute="code_version")|unique|join(", ") }}

## What code scored

| Question | Passed | Why any failed |
| --- | --- | --- |
{% for row in questions %}
| {{ row.id }}. {{ question_of[row.id].question }} | {{ row.passed ~ " of " ~ row.saved if row.saved else "not asked" }} | {{ row.reasons|join("<br>")|replace("|", "\\|")|replace("\n", " ") or ("–" if not row.saved else "None failed") }} |
{% endfor %}

## Wording of questions 3 and 4

Code can’t score these rules. The build model’s verdicts are provisional.

{% for number in wording|map("first")|unique %}
Question {{ number }} passes when the answer:
{% for rule in question_of[number|int].rules if rule.startswith("Wording:") %}
- {{ rule[9:] }}
{% endfor %}

{% endfor %}
| Answer | Build model (provisional) | A person |
| --- | --- | --- |
{% for name in wording %}
| [{{ name }}](../runs/eval-{{ tag }}/{{ name }}.json) | {% for judge in ("build model", "person") %}{% set verdict = verdicts[name, judge] %}{{ verdict.verdict|capitalize ~ ". " ~ verdict.reason|replace("|", "\\|")|replace("\n", " ") if verdict else ("No person has judged this yet" if judge == "person" else "Not judged yet") }}{{ " | " if not loop.last }}{% endfor %} |
{% endfor %}

## API errors

{% for run in errors %}
- `{{ run.id }}`: {{ run.status }}. {{ run.reason }} This isn’t the model’s failure, so the question was asked again and this doesn’t count above.
{% else %}
None.
{% endfor %}
