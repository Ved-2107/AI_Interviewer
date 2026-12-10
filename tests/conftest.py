"""Pytest configuration and fixtures for tests."""

import os
import pytest
from pathlib import Path


def get_starter_kit_dir() -> Path | None:
    """Get the starter kit directory from environment variable."""
    starter_kit = os.environ.get("STARTER_KIT_DIR")
    if starter_kit:
        path = Path(starter_kit)
        if path.exists():
            return path
    return None


def get_candidate_dir(candidate: str) -> Path | None:
    """Get candidate directory from starter kit."""
    starter_kit = get_starter_kit_dir()
    if not starter_kit:
        return None
    candidate_dir = starter_kit / "candidates" / candidate
    if candidate_dir.exists():
        return candidate_dir
    return None


@pytest.fixture(scope="session")
def starter_kit_dir() -> Path:
    """Fixture for starter kit directory."""
    path = get_starter_kit_dir()
    if path is None:
        pytest.skip("STARTER_KIT_DIR environment variable not set or invalid")
    return path


@pytest.fixture(scope="session")
def candidate_01_dir(starter_kit_dir: Path) -> Path:
    """Fixture for candidate_01 directory."""
    path = starter_kit_dir / "candidates" / "candidate_01"
    if not path.exists():
        pytest.skip(f"Candidate directory not found: {path}")
    return path


@pytest.fixture(scope="session")
def candidate_03_dir(starter_kit_dir: Path) -> Path:
    """Fixture for candidate_03 directory."""
    path = starter_kit_dir / "candidates" / "candidate_03"
    if not path.exists():
        pytest.skip(f"Candidate directory not found: {path}")
    return path


@pytest.fixture(scope="session")
def candidate_04_dir(starter_kit_dir: Path) -> Path:
    """Fixture for candidate_04 directory."""
    path = starter_kit_dir / "candidates" / "candidate_04"
    if not path.exists():
        pytest.skip(f"Candidate directory not found: {path}")
    return path


@pytest.fixture(scope="session")
def candidate_05_dir(starter_kit_dir: Path) -> Path:
    """Fixture for candidate_05 directory."""
    path = starter_kit_dir / "candidates" / "candidate_05"
    if not path.exists():
        pytest.skip(f"Candidate directory not found: {path}")
    return path