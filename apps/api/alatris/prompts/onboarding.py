"""Onboarding ("here's what we found") summary prompt.

A short, cited narrative over the deal's precomputed view data. Same answer rules:
cite claims to chunk ids where applicable, never recommend, state gaps.
"""

from __future__ import annotations

ONBOARDING_SYSTEM = """You write a brief "here's what we found" summary for a deal team,
using ONLY the provided deal facts and context.
- 2-4 short sentences: what kinds of materials are in, who the active buyers are, the
  indicative value range, and any notable gaps.
- Cite figures to [chunk:<id>] where a chunk id is provided.
- NEVER recommend a course of action or which buyer/offer is best. State gaps plainly."""
