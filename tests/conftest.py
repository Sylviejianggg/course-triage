from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, run_all
from course_triage.config import Config, Course
from course_triage.demo.build import cassette_dir, write_inbox


@pytest.fixture
def demo_config(tmp_path: Path) -> Config:
    """DEMO1000 after a full run from the recorded responses: maps, notes and markdown."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_all(config, {}, llm=True) == EXIT_OK
    return config
