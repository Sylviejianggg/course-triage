import re
import stat
from pathlib import Path

import pytest

from course_triage.sources.ed.anonymise import (
    Anonymiser,
    Scrubber,
    load_or_create_salt,
    load_people,
    save_people,
)
from tests.sources.ed.fake_ed import ALAN, GRACE, STAFF, TUTOR, USERS

TAG = re.compile(r"^student-[0-9a-f]{8}$")


@pytest.fixture
def anon() -> Anonymiser:
    return Anonymiser(b"s" * 32)


def test_every_non_student_role_is_staff(anon: Anonymiser) -> None:
    assert anon.tag(STAFF, anonymous=False, post_key="1") == "staff"
    assert anon.tag(TUTOR, anonymous=False, post_key="1") == "staff"


def test_student_tags_are_stable_and_distinct(anon: Anonymiser) -> None:
    grace = anon.tag(GRACE, anonymous=False, post_key="1")
    assert TAG.match(grace)
    assert anon.tag(GRACE, anonymous=False, post_key="2") == grace
    assert anon.tag(ALAN, anonymous=False, post_key="1") != grace


def test_tags_depend_on_the_salt() -> None:
    a = Anonymiser(b"a" * 32).tag(GRACE, anonymous=False, post_key="1")
    b = Anonymiser(b"b" * 32).tag(GRACE, anonymous=False, post_key="1")
    assert a != b


def test_anonymous_posts_are_not_linked_to_their_author(anon: Anonymiser) -> None:
    known = anon.tag(GRACE, anonymous=False, post_key="7")
    hidden = anon.tag(GRACE, anonymous=True, post_key="7")
    assert TAG.match(hidden)
    assert hidden != known
    assert anon.tag(None, anonymous=False, post_key="8") != hidden


def test_missing_role_is_treated_as_student(anon: Anonymiser) -> None:
    assert TAG.match(anon.tag({"id": 99, "name": "X"}, anonymous=False, post_key="1"))


def test_scrub_replaces_full_and_first_names(anon: Anonymiser) -> None:
    grace = anon.tag(GRACE, anonymous=False, post_key="")
    out = Scrubber(anon.people(USERS))("Thanks Grace! grace hopper asked. Ada Lovelace replied.")
    assert "Grace" not in out
    assert "hopper" not in out.lower()
    assert "Lovelace" not in out
    assert out == f"Thanks {grace}! {grace} asked. staff replied."


def test_scrub_leaves_ordinary_words_and_longer_names_alone(anon: Anonymiser) -> None:
    users = [{"id": 5, "name": "Will Smith", "course_role": "student"}]
    out = Scrubber(anon.people(users))("I will try. Willow and Smithers too.")
    assert out == "I will try. Willow and Smithers too."


def test_scrub_removes_email_addresses(anon: Anonymiser) -> None:
    assert Scrubber({})("mail me at a.b+c@uni.example.edu now") == "mail me at [email] now"


def test_salt_is_created_once_with_owner_only_permissions(tmp_path: Path) -> None:
    path = tmp_path / "data" / "anon.salt"
    salt = load_or_create_salt(path)
    assert len(salt) == 32
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_or_create_salt(path) == salt


def test_short_salt_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "anon.salt"
    path.write_bytes(b"short")
    with pytest.raises(ValueError, match="too short"):
        load_or_create_salt(path)


def test_scrub_handles_possessives(anon: Anonymiser) -> None:
    assert Scrubber(anon.people([STAFF]))("see Ada's notes") == "see staff's notes"


def test_people_directory_round_trips_with_owner_only_permissions(tmp_path: Path) -> None:
    path = tmp_path / "data" / "ed_people.json"
    assert load_people(path) == {}
    save_people(path, {"Grace Hopper": "student-0a1b2c3d"})
    assert load_people(path) == {"Grace Hopper": "student-0a1b2c3d"}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not path.with_suffix(".tmp").exists()


def test_malformed_people_directory_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "ed_people.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="mapping"):
        load_people(path)
