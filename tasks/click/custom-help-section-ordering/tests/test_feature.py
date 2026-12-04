import click
from click.testing import CliRunner


def test_default_help_section_order():
    @click.command()
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    usage_idx = output.index("Usage:")
    args_idx = output.index("Positional arguments:")
    options_idx = output.index("Options:")

    assert usage_idx < args_idx < options_idx


def test_custom_help_section_order_arguments_before_options():
    @click.command(help_section_order=["Usage", "Positional arguments", "Options"])
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        """Command help."""
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    usage_idx = output.index("Usage:")
    args_idx = output.index("Positional arguments:")
    options_idx = output.index("Options:")

    assert usage_idx < args_idx < options_idx


def test_custom_help_section_order_group_with_subcommands():
    @click.group(help_section_order=["Commands", "Options", "Positional arguments", "Usage"])
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        pass

    @cli.command()
    def sub():
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    commands_idx = output.index("Commands:")
    options_idx = output.index("Options:")
    args_idx = output.index("Positional arguments:")
    usage_idx = output.index("Usage:")

    # Custom order specified: Commands, Options, Positional arguments, Usage
    assert commands_idx < options_idx < args_idx < usage_idx


def test_empty_list_help_section_order():
    @click.command(help_section_order=[])
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    usage_idx = output.index("Usage:")
    options_idx = output.index("Options:")
    args_idx = output.index("Positional arguments:")

    # Should revert to default order
    assert usage_idx < args_idx < options_idx


def test_unknown_sections_ignored():
    @click.command(help_section_order=["UnknownSection", "Options", "Positional arguments"])
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    assert "UnknownSection" not in output
    options_idx = output.index("Options:")
    args_idx = output.index("Positional arguments:")
    assert options_idx < args_idx


def test_duplicate_sections_treated_as_unique():
    @click.command(help_section_order=["Options", "Options", "Positional arguments"])
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    options_idx = output.index("Options:")
    args_idx = output.index("Positional arguments:")
    assert options_idx < args_idx
    # Ensure Options only appears once
    assert output.count("Options:") == 1


def test_missing_sections_appended_at_end():
    @click.command(help_section_order=["Positional arguments"])
    @click.option("--opt", help="An option")
    @click.argument("arg", help="an arg")
    def cli(opt, arg):
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0

    output = result.output
    args_idx = output.index("Positional arguments:")
    options_idx = output.index("Options:")
    usage_idx = output.index("Usage:")

    # Positional arguments first, others appended in default relative order (Usage, Options)
    assert args_idx < usage_idx
    assert args_idx < options_idx


def test_empty_command_sections():
    @click.command(help_section_order=["Positional arguments", "Options", "Commands"])
    def cli():
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Positional arguments:" not in result.output
    assert "Commands:" not in result.output
    assert "Options:" in result.output


def test_help_text_sections_and_case_insensitive_aliases():
    @click.command(
        help_section_order=["ePiLoG", "OPTIONS", "ARGUMENTS", "Positional arguments"],
        epilog="Closing marker",
    )
    @click.argument("arg", help="An argument")
    def cli(arg):
        """Opening marker."""

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    markers = ["Closing marker", "Options:", "Positional arguments:", "Usage:", "Opening marker"]
    assert [result.output.index(marker) for marker in markers] == sorted(
        result.output.index(marker) for marker in markers
    )
    assert result.output.count("Positional arguments:") == 1


def test_invalid_order_raises_type_error():
    import pytest

    for invalid in ("Usage", [1]):
        with pytest.raises(TypeError):
            click.Command("cli", help_section_order=invalid)
