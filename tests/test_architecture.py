from typer.testing import CliRunner

from leadscout.architecture import STAGES, format_architecture
from leadscout.cli import app


def test_architecture_summary_names_each_stage_and_boundary() -> None:
    summary = format_architecture()

    assert len(STAGES) == 5
    for stage in STAGES:
        assert stage.name in summary
        assert stage.boundary in summary


def test_architecture_command_is_offline_and_explainable() -> None:
    result = CliRunner().invoke(app, ["architecture"])

    assert result.exit_code == 0
    assert "LeadScout request lifecycle" in result.stdout
    assert "Nothing sends email automatically" in result.stdout
