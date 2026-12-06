import asyncio
import warnings

import pytest

import click
from click.testing import CliRunner


def test_async_command_completes_after_suspension_and_exits_zero():
    @click.command()
    async def cli():
        await asyncio.sleep(0)
        click.echo("done")

    runner = CliRunner()
    result = runner.invoke(cli)
    assert result.exit_code == 0, result.output
    assert result.output == "done\n"


def test_async_command_return_value_non_standalone():
    @click.command()
    async def cli():
        return 42

    runner = CliRunner()
    result = runner.invoke(cli, standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 42


def test_async_group_parent_output_before_sync_child():
    @click.group()
    async def cli():
        await asyncio.sleep(0)
        click.echo("parent")

    @cli.command()
    def child():
        click.echo("child")

    runner = CliRunner()
    result = runner.invoke(cli, ["child"])
    assert result.exit_code == 0, result.output
    assert result.output == "parent\nchild\n"


def test_sync_group_parent_output_before_async_child():
    @click.group()
    def cli():
        click.echo("parent")

    @cli.command()
    async def child():
        await asyncio.sleep(0)
        click.echo("child")

    runner = CliRunner()
    result = runner.invoke(cli, ["child"])
    assert result.exit_code == 0, result.output
    assert result.output == "parent\nchild\n"


def test_async_command_abort_after_suspension_exits_one():
    @click.command()
    async def cli():
        await asyncio.sleep(0)
        raise click.Abort()

    runner = CliRunner()
    result = runner.invoke(cli)
    assert result.exit_code == 1, result.output


def test_async_invoke_on_running_loop_raises_before_body():
    marker: list[int] = []

    @click.command()
    async def cli():
        marker.append(1)

    async def trigger() -> None:
        ctx = click.Context(cli)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with pytest.raises(RuntimeError):
                cli.invoke(ctx)
        assert marker == []
        coro_warnings = [
            w
            for w in caught
            if issubclass(w.category, RuntimeWarning)
            and "coroutine" in str(w.message).lower()
            and "never awaited" in str(w.message).lower()
        ]
        assert coro_warnings == []

    asyncio.run(trigger())


def test_async_click_exception_standalone_mode():
    @click.command()
    async def cli():
        await asyncio.sleep(0)
        raise click.ClickException("async error")

    runner = CliRunner()
    result = runner.invoke(cli)
    assert result.exit_code == 1, result.output
    assert "async error" in result.output


def test_async_click_exception_propagates_non_standalone():
    @click.command()
    async def cli():
        await asyncio.sleep(0)
        raise click.ClickException("async error")

    runner = CliRunner()
    result = runner.invoke(cli, standalone_mode=False, catch_exceptions=False)
    assert isinstance(result.exception, click.ClickException)
    assert str(result.exception) == "async error"


def test_async_plain_exception_propagates_same_object():
    class TaggedError(RuntimeError):
        pass

    @click.command()
    async def cli():
        await asyncio.sleep(0)
        raise TaggedError("tagged")

    runner = CliRunner()
    result = runner.invoke(cli, standalone_mode=False, catch_exceptions=False)
    assert type(result.exception) is TaggedError
    assert str(result.exception) == "tagged"


def test_async_callback_receives_parsed_arguments_after_suspension():
    @click.command()
    @click.option("--name", default="world")
    async def cli(name):
        await asyncio.sleep(0)
        click.echo(f"hello {name}")

    runner = CliRunner()
    result = runner.invoke(cli, ["--name", "click"])
    assert result.exit_code == 0, result.output
    assert result.output == "hello click\n"


def test_async_callback_keeps_active_context_after_suspension():
    @click.command()
    @click.pass_context
    async def cli(ctx):
        await asyncio.sleep(0)
        click.echo(ctx.info_name or "")

    runner = CliRunner()
    result = runner.invoke(cli, prog_name="mytool")
    assert result.exit_code == 0, result.output
    assert result.output == "cli\n"


def test_async_command_body_runs_once():
    runs = 0

    @click.command()
    async def cli():
        nonlocal runs
        runs += 1
        await asyncio.sleep(0)

    runner = CliRunner()
    result = runner.invoke(cli)
    assert result.exit_code == 0, result.output
    assert runs == 1


def test_async_command_context_cleanup_runs_once():
    cleanup_count = 0

    @click.command()
    @click.pass_context
    async def cli(ctx):
        def cleanup() -> None:
            nonlocal cleanup_count
            cleanup_count += 1

        ctx.call_on_close(cleanup)
        await asyncio.sleep(0)

    runner = CliRunner()
    result = runner.invoke(cli)
    assert result.exit_code == 0, result.output
    assert cleanup_count == 1


def test_chained_group_awaits_async_subcommands_for_result_callback():
    @click.group(chain=True)
    async def cli():
        pass

    @cli.command()
    async def first():
        await asyncio.sleep(0)
        return 1

    @cli.command()
    async def second():
        return 2

    @cli.result_callback()
    def aggregate(values):
        click.echo(",".join(str(v) for v in values))

    runner = CliRunner()
    result = runner.invoke(cli, ["first", "second"])
    assert result.exit_code == 0, result.output
    assert result.output == "1,2\n"


def test_async_group_result_callback_receives_subcommand_result():
    received: list[object] = []

    @click.group()
    async def cli():
        await asyncio.sleep(0)
        click.echo("group")

    @cli.command()
    def sub():
        click.echo("sub")
        return "payload"

    @cli.result_callback()
    def process_result(value):
        received.append(value)
        click.echo(f"rc:{value}")

    runner = CliRunner()
    result = runner.invoke(cli, ["sub"])
    assert result.exit_code == 0, result.output
    assert received == ["payload"]
    assert result.output == "group\nsub\nrc:payload\n"


def test_command_invoke_accepts_async_callback():
    @click.command()
    @click.argument("value")
    async def cmd(value):
        await asyncio.sleep(0)
        return value.upper()

    runner = CliRunner()
    result = runner.invoke(cmd, ["hello"], standalone_mode=False)
    assert result.exception is None
    assert result.return_value == "HELLO"


def test_compat_sync_nested_group_ordering():
    @click.group
    def grp():
        click.echo("grp1")

    @grp.command
    def cmd1():
        click.echo("cmd1")

    runner = CliRunner()
    result = runner.invoke(grp, ["cmd1"])
    assert result.exception is None
    assert result.output == "grp1\ncmd1\n"


def test_compat_sync_command_return_value_non_standalone():
    @click.command()
    def cli():
        return 99

    runner = CliRunner()
    result = runner.invoke(cli, standalone_mode=False)
    assert result.exception is None
    assert result.return_value == 99


def test_compat_sync_command_exit_code_and_exception():
    @click.command()
    def cli():
        raise click.ClickException("sync error")

    runner = CliRunner()
    standalone = runner.invoke(cli)
    assert standalone.exit_code == 1
    assert "sync error" in standalone.output

    non_standalone = runner.invoke(cli, standalone_mode=False)
    assert isinstance(non_standalone.exception, click.ClickException)
    assert str(non_standalone.exception) == "sync error"