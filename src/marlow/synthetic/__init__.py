"""Synthetic-data harness.

Fabricated NPIs with *planted* fraud patterns. This is the higher-leverage
starting point (spec §11): it lets the detection logic be built and unit-tested
now, in parallel with slow real-data downloads, and doubles as the regression
suite. Every planted case carries the exact detection behaviour it must produce.
"""
from marlow.synthetic.generators import (
    Dataset,
    PlantedCase,
    World,
    generate_dataset,
    generate_world,
)

__all__ = [
    "Dataset",
    "PlantedCase",
    "World",
    "generate_dataset",
    "generate_world",
]
