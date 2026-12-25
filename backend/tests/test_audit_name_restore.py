"""Putting people's names back into the weekly summary cannot mix them up."""

from ccr.ai.services.guidance import put_names_back
from ccr.models.user import PLATFORM_NAME


def test_each_alias_becomes_its_own_name_even_if_a_name_looks_like_an_alias():
    # PERSON_A's real name happens to be the token used for PERSON_B.
    text = "PERSON_A approved a plan. PERSON_B archived a record."
    people = {"PERSON_A": "PERSON_B", "PERSON_B": "Dana"}
    assert put_names_back(text, people, "en") == (
        "PERSON_B approved a plan. Dana archived a record."
    )


def test_the_platform_administrator_is_shown_in_arabic():
    out = put_names_back("PERSON_A added a user.", {"PERSON_A": PLATFORM_NAME}, "ar")
    assert "مسؤول منصة CCR" in out and "PERSON_A" not in out
