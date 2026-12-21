"""Weak-model writer (proof of concept).

Code reads the job ad, matches it to the candidate's confirmed facts and story bank, and hands
a small model one tiny slot at a time. Every answer is checked in code; a failed slot falls back
to a deterministic sentence built from the same facts, so nothing is ever invented.
"""
