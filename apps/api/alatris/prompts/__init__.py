"""System prompts for each model route.

One module per route; each exposes a ``*_SYSTEM`` constant (and, where useful,
notes on the JSON shape the caller expects). Kept separate from code so prompt
edits are reviewable on their own.
"""
