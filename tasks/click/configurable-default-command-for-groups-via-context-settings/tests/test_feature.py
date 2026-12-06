import pytest

import click
from click.testing import CliRunner


CONTEXT_SETTINGS = {"default_command": "run"}


def _build_default_group(*, default_command="run", no_args_is_help=None, **group_kwargs):
    settings = {}
    if default_command is not None:
        settings["default_command"] = default_command
    if group_kwargs.get("context_settings") is not None:
        settings.update(group_kwargs.pop("context_settings"))

    @click.group(context_settings=settings, no_args_is_help=no_args_is_help, **group_kwargs)
    def cli():
        click.echo("group")

    @cli.command()
    def run():
        click.echo("run")

    @cli.command()
    def status():
        click.echo("status")

    return cli


def test_default_runs_with_no_args_when_no_args_is_help():
    @click.group(context_settings=CONTEXT_SETTINGS, no_args_is_help=True)
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    @cli.command()
    def status():
        pass

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert result.output == "run\n"


def test_default_none_disables_dispatch():
    cli = _build_default_group(default_command=None, no_args_is_help=True)
    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert "Show this message and exit." in result.output


def test_unrecognized_operand_dispatches_default_with_same_context():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def cli():
        pass

    @cli.command()
    @click.argument("path")
    @click.pass_context
    def run(ctx, path):
        click.echo(f"{ctx.parent is not None}:{ctx.info_name}:{path}")

    @cli.command()
    def status():
        pass

    runner = CliRunner()
    implicit = runner.invoke(cli, ["report.txt"])
    explicit = runner.invoke(cli, ["run", "report.txt"])

    assert implicit.exit_code == 0, implicit.output
    assert explicit.exit_code == 0, explicit.output
    assert implicit.output == explicit.output == "True:run:report.txt\n"


def test_explicit_subcommand_wins_over_default():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("RUN")

    @cli.command()
    def status():
        click.echo("STATUS")

    runner = CliRunner()
    result = runner.invoke(cli, ["status"])
    assert result.exit_code == 0, result.output
    assert "STATUS\n" in result.output
    assert "RUN\n" not in result.output


def test_group_help_flag_skips_default_and_callbacks():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def cli():
        click.echo("GROUP_INVOKED")

    @cli.command()
    def run():
        click.echo("RUN_INVOKED")

    @cli.command()
    def status():
        pass

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    assert "Usage:" in result.output
    assert "Commands:" in result.output
    assert "RUN_INVOKED" not in result.output
    assert "GROUP_INVOKED" not in result.output


def test_context_settings_mapping_unchanged_after_invoke():
    settings = {"default_command": "run", "help_option_names": ["-h", "--help"]}
    initial = dict(settings)

    @click.group(context_settings=settings)
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert settings == initial


def test_missing_configured_default_raises_no_such_command():
    settings = {"default_command": "missing"}

    @click.group(context_settings=settings)
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code != 0
    assert "No such command 'missing'." in result.output


def test_explicit_none_default_disables_dispatch():
    @click.group(context_settings={"default_command": None}, no_args_is_help=True)
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 2
    assert "Show this message and exit." in result.output
    assert result.output.strip() != "run"


def test_invalid_default_subcommand_args_match_explicit_invocation():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def cli():
        pass

    @cli.command()
    @click.argument("path")
    def run(path):
        click.echo(path)

    runner = CliRunner()
    implicit = runner.invoke(cli, [])
    explicit = runner.invoke(cli, ["run"])

    assert "Missing argument 'PATH'." in implicit.output
    assert implicit.output == explicit.output
    assert implicit.exit_code == explicit.exit_code == 2


def test_non_string_default_command_raises_type_error():
    with pytest.raises(TypeError):
        click.Group(context_settings={"default_command": 1})


def test_empty_default_command_raises_value_error():
    with pytest.raises(ValueError):
        click.Group(context_settings={"default_command": ""})


def test_default_command_rejected_when_chain_enabled():
    @click.command()
    def run():
        pass

    with pytest.raises(ValueError):
        click.Group(
            chain=True,
            context_settings={"default_command": "run"},
            commands={"run": run},
        )


def test_default_command_via_click_group_class():
    @click.command()
    def run():
        click.echo("run")

    cli = click.Group(context_settings={"default_command": "run"}, commands={"run": run})
    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert result.output == "run\n"


def test_default_command_via_click_group_decorator():
    @click.group(context_settings={"default_command": "run"})
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 0, result.output
    assert result.output == "run\n"


def test_group_option_parsed_before_default_dispatch():
    @click.group(context_settings=CONTEXT_SETTINGS)
    @click.option("--verbose", is_flag=True)
    def cli(verbose):
        click.echo(f"group:{verbose}")

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, ["--verbose"])
    assert result.exit_code == 0, result.output
    assert result.output == "group:True\nrun\n"


def test_double_dash_passes_default_command_options():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def cli():
        pass

    @cli.command()
    @click.option("--force", is_flag=True)
    def run(force):
        click.echo(f"force:{force}")

    runner = CliRunner()
    result = runner.invoke(cli, ["--", "--force"])
    assert result.exit_code == 0, result.output
    assert result.output == "force:True\n"


def test_unknown_group_option_before_double_dash_is_parse_error():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, ["--unknown", "--", "x"])
    assert result.exit_code != 0
    assert "no such option" in result.output.lower()


def test_child_group_without_default_keeps_baseline_help():
    @click.group(context_settings=CONTEXT_SETTINGS)
    def root():
        pass

    @root.group()
    def nested():
        pass

    @root.command()
    def run():
        click.echo("run")

    @nested.command()
    def leaf():
        click.echo("LEAF_INVOKED")

    runner = CliRunner()
    result = runner.invoke(root, ["nested"])
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert "Show this message and exit." in result.output
    assert "LEAF_INVOKED" not in result.output


def test_compat_group_without_default_empty_argv_shows_help():
    @click.group()
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, [])
    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert "Show this message and exit." in result.output
    assert result.output.strip() != "run"


def test_compat_group_without_default_unknown_command_error():
    @click.group()
    def cli():
        pass

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, ["report.txt"])
    assert result.exception
    assert "No such command 'report.txt'." in result.output


def test_compat_group_without_default_help_flag():
    @click.group()
    def cli():
        click.echo("group")

    @cli.command()
    def run():
        click.echo("run")

    runner = CliRunner()
    result = runner.invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    assert "Usage:" in result.output
    assert "group\n" not in result.output