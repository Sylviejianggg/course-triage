"""An output_dir that cannot be written: render and cheatsheet say what is in the way.

Before, they printed the bare OS error ("[Errno 20] Not a directory: '.../DEMO1000'"), which
names a folder the user never configured and does not say what to change.
"""

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from course_triage.cli import EXIT_FAILED, EXIT_OK, main, run_demo

COMMANDS = [["render"], ["cheatsheet", "DEMO1000", "--weeks", "1-5"]]


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("demo")
    assert run_demo(tmp / "out", {}, work_dir=tmp / "work") == EXIT_OK
    return tmp / "work" / "triage.db"


def setup(tmp_path: Path, demo_db: Path, output: Path) -> Path:
    (tmp_path / "data").mkdir()
    shutil.copy(demo_db, tmp_path / "data" / "triage.db")
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{tmp_path / "data"}"\noutput_dir = "{output}"\n'
        '[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n'
    )
    return config


def file_in_the_way(tmp_path: Path) -> Path:
    (tmp_path / "vault").write_text("a file, not a folder")
    return tmp_path / "vault"


def read_only_folder(tmp_path: Path) -> Path:
    (tmp_path / "vault").mkdir()
    (tmp_path / "vault").chmod(0o555)
    return tmp_path / "vault"


def under_a_read_only_folder(tmp_path: Path) -> Path:
    (tmp_path / "locked").mkdir()
    (tmp_path / "locked").chmod(0o555)
    return tmp_path / "locked" / "vault"


@pytest.fixture
def unlock(tmp_path: Path) -> Iterator[None]:
    yield
    for name in ("vault", "locked"):
        if (tmp_path / name).is_dir():
            (tmp_path / name).chmod(0o755)


def output_of(config: Path, command: list[str], capsys: pytest.CaptureFixture[str]) -> str:
    assert main([*command, "--config", str(config)]) == EXIT_FAILED
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    return captured.err


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c[0])
def test_a_file_where_the_folder_should_be(
    tmp_path: Path, demo_db: Path, command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    output = file_in_the_way(tmp_path)
    err = output_of(setup(tmp_path, demo_db, output), command, capsys)
    assert f"Cannot write to output_dir {output}" in err
    assert f"{output} is a file, not a folder" in err
    assert "move that file away, or set output_dir in the config" in err


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c[0])
@pytest.mark.parametrize("make", [read_only_folder, under_a_read_only_folder])
@pytest.mark.usefixtures("unlock")
def test_a_folder_without_permission(
    tmp_path: Path,
    demo_db: Path,
    command: list[str],
    make: Callable[[Path], Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = make(tmp_path)
    err = output_of(setup(tmp_path, demo_db, output), command, capsys)
    assert f"Cannot write to output_dir {output}" in err
    assert "no permission to create or write" in err
    assert "set output_dir in the config to a folder you can write to" in err


def test_a_read_only_file_in_output_dir_is_not_called_a_file_in_the_way(
    tmp_path: Path, demo_db: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "vault"
    config = setup(tmp_path, demo_db, output)
    assert main(["render", "--config", str(config)]) == EXIT_OK
    capsys.readouterr()
    note = next((output / "DEMO1000").glob("*.md"))
    note.unlink()  # so render writes it again, through a temporary file left read-only
    tmp = note.with_suffix(".tmp")
    tmp.write_text("left over")
    tmp.chmod(0o444)
    err = output_of(config, ["render"], capsys)
    assert "no permission to create or write" in err
    assert "is a file, not a folder" not in err


def test_a_file_where_data_dir_should_be(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "data").write_text("a file, not a folder")
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{tmp_path / "data"}"\noutput_dir = "{tmp_path / "out"}"\n'
        '[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n'
    )
    err = output_of(config, ["render"], capsys)
    assert f"Cannot create data_dir {tmp_path / 'data'}" in err
    assert "set data_dir in the config to a folder you can write to" in err
