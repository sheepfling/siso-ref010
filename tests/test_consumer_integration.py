"""Checks for the small public-API consumer example."""

import pytest

from examples import api_usage
from examples.entity_type_consumer import main
from siso_ref010 import SisoRef010API


def test_api_tour_shows_the_match_and_the_unspecified_field(capsys: pytest.CaptureFixture[str]) -> None:
    api_usage.main()
    output = capsys.readouterr().out
    assert "1.2.225.1.3.3.4: F-16C Block 50/52 (exact)" in output
    assert "4: F-16C Block 50/52" in output
    assert "F803 Tromp / Unspecified extra (6/7 fields matched)" in output
    assert "From bytes: F-16C Block 50/52" in output


def test_default_example_reports_edition_resolution_and_bytes(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    output = capsys.readouterr().out
    assert f"Edition: {SisoRef010API().info().data_version}" in output
    assert "Resolution: Exact match (exact)" in output
    assert "Entity Type bytes:" in output
    assert "not a complete PDU" in output


def test_unknown_code_keeps_unresolved_field_visible(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--standard-version", "37", "--entity-type", "1.2.225.1.3.255.0"]) == 0
    output = capsys.readouterr().out
    assert "Unknown supplied component (unknown)" in output
    assert "Unresolved fields: specific" in output


def test_invalid_code_is_reported_as_command_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--entity-type", "1.2.225"])
    assert error.value.code == 2
    assert "Expected seven unsigned decimal fields" in capsys.readouterr().err


def test_example_can_pin_a_known_edition(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--standard-version", "37"]) == 0
    assert "Edition: SISO-REF-010-v37" in capsys.readouterr().out
