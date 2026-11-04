"""RepoMind's Control & Policy layer (Assignment 5).

    autonomy.yaml   the policy: three columns of action classes, and what decides each circumstance
    hook.py         the pre-call hook the registry runs before every tool call
    boundary.py     a boundary a user states through the inbox, as a rule (rules.jsonl)
    logs.py         one way to append a line to logs/

None of it is shown to the model, and none of it reads what the model says about itself.
"""
