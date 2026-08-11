"""Shared fixtures. The synthetic dataset is generated once per test session."""
import pytest

from marlow.synthetic import generate_dataset


@pytest.fixture(scope="session")
def dataset():
    """Two linked vintages (CY2022 + CY2023) with the full planted roster."""
    return generate_dataset()


@pytest.fixture(scope="session")
def world(dataset):
    """The scoring vintage (CY2023)."""
    return dataset.v2023


@pytest.fixture(scope="session")
def planted(world):
    """Planted cases keyed by pattern slug."""
    return {p.pattern: p for p in world.planted}
