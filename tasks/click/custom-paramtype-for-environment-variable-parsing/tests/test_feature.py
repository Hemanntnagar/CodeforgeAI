import os

import click
from click.testing import CliRunner


class _ColonRepeatedType(click.ParamType):
    name = "colon_repeated"

    def __init__(self) -> None:
        self.env_values: list[str] = []
        self.convert_values: list[object] = []

    def convert(self, value, param, ctx):
        self.convert_values.append(value)
        return str(value)

    def convert_envvar(self, value, param, ctx):
        self.env_values.append(value)
        return tuple(value.split(":"))


def test_param_type_convert_envvar_public_api_matches_convert():
    convert_envvar = getattr(click.ParamType, "convert_envvar", None)
    assert callable(convert_envvar), "click.ParamType.convert_envvar must be callable"

    string_type = click.STRING
    sample = "plain-text"
    assert string_type.convert_envvar(sample, None, None) == string_type.convert(
        sample, None, None
    )


def test_repeated_option_env_receives_unsplit_string_and_returns_tuple():
    option_type = _ColonRepeatedType()

    @click.command()
    @click.option("--parts", multiple=True, type=option_type, envvar="PARTS")
    def cli(parts):
        click.echo("|".join(parts))

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"PARTS": "a:b"})
    assert result.exit_code == 0, result.output
    assert option_type.env_values == ["a:b"]
    assert option_type.convert_values == []
    assert result.output == "a|b\n"


def test_cli_beats_env_and_skips_envvar_hook():
    option_type = _ColonRepeatedType()

    @click.command()
    @click.option("--parts", multiple=True, type=option_type, envvar="PARTS")
    def cli(parts):
        click.echo("|".join(parts))

    runner = CliRunner()
    result = runner.invoke(cli, ["--parts", "argv"], env={"PARTS": "a:b"})
    assert result.exit_code == 0, result.output
    assert option_type.env_values == []
    assert option_type.convert_values == ["argv"]
    assert result.output == "argv\n"


def test_empty_env_uses_converted_default_without_envvar_hook():
    env_calls: list[str] = []
    convert_calls: list[object] = []

    class TaggedType(click.ParamType[str]):
        name = "tagged"

        def convert(self, value, param, ctx):
            convert_calls.append(value)
            return f"c:{value}"

        def convert_envvar(self, value, param, ctx):
            env_calls.append(value)
            return f"e:{value}"

    @click.command()
    @click.option("--name", type=TaggedType(), default="fallback", envvar="NAME")
    def cli(name):
        click.echo(name)

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"NAME": ""})
    assert result.exit_code == 0, result.output
    assert env_calls == []
    assert convert_calls == ["fallback"]
    assert result.output == "c:fallback\n"


def test_envvar_hook_bad_parameter_wins_over_default():
    class RejectEnv(click.ParamType[str]):
        name = "reject_env"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            raise click.BadParameter("invalid environment value")

    @click.command()
    @click.option("--item", type=RejectEnv(), default="safe", envvar="ITEM")
    def cli(item):
        click.echo(item)

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"ITEM": "present"})
    assert result.exit_code == 2
    assert "invalid environment value" in result.output


def test_env_source_reported_for_custom_envvar_conversion():
    class ColonNargsType(click.ParamType):
        name = "colon_nargs"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            return tuple(value.split(":"))

    @click.command()
    @click.option("--pair", nargs=2, type=ColonNargsType(), envvar="PAIR")
    @click.pass_context
    def cli(ctx, pair):
        source = ctx.get_parameter_source("pair")
        click.echo(f"{pair[0]},{pair[1]}:{source.name}")

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"PAIR": "x:y"})
    assert result.exit_code == 0, result.output
    assert result.output == f"x,y:{click.ParameterSource.ENVIRONMENT.name}\n"


def test_explicit_envvar_passes_raw_string_to_hook():
    seen: list[str] = []

    class RawType(click.ParamType[str]):
        name = "raw"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            seen.append(value)
            return (value,)

    @click.command()
    @click.option("--arg", multiple=True, type=RawType(), envvar="MY_ARG")
    def cli(arg):
        click.echo(arg[0] if arg else "")

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"MY_ARG": "only-one"})
    assert result.exit_code == 0, result.output
    assert seen == ["only-one"]


def test_auto_envvar_prefix_passes_raw_string_to_hook():
    seen: list[str] = []

    class RawType(click.ParamType[str]):
        name = "raw"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            seen.append(value)
            return tuple(value.split(":"))

    @click.command()
    @click.option("--foo-bar", multiple=True, type=RawType())
    def cli(foo_bar):
        click.echo("|".join(foo_bar))

    runner = CliRunner()
    result = runner.invoke(
        cli, [], auto_envvar_prefix="TEST", env={"TEST_FOO_BAR": "a:b"}
    )
    assert result.exit_code == 0, result.output
    assert seen == ["a:b"]
    assert result.output == "a|b\n"


def test_custom_envvar_returns_empty_tuple_for_repeated_option():
    class EmptyEnv(click.ParamType):
        name = "empty_env"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            return ()

    @click.command()
    @click.option("--items", multiple=True, type=EmptyEnv(), envvar="ITEMS")
    @click.pass_context
    def cli(ctx, items):
        source = ctx.get_parameter_source("items")
        click.echo(f"{len(items)}:{source.name}")

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"ITEMS": "ignored"})
    assert result.exit_code == 0, result.output
    assert result.output == f"0:{click.ParameterSource.ENVIRONMENT.name}\n"


def test_envvar_hook_called_once_for_multi_value_result():
    calls: list[str] = []

    class SplitOnce(click.ParamType):
        name = "split_once"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            calls.append(value)
            return tuple(value.split(":"))

    @click.command()
    @click.option("--chunks", multiple=True, type=SplitOnce(), envvar="CHUNKS")
    def cli(chunks):
        click.echo("|".join(chunks))

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"CHUNKS": "a:b:c"})
    assert result.exit_code == 0, result.output
    assert calls == ["a:b:c"]
    assert result.output == "a|b|c\n"


def test_envvar_hook_tuple_elements_not_reconverted():
    class PassthroughTuple(click.ParamType):
        name = "passthrough"

        def convert(self, value, param, ctx):
            return f"wrapped-{value}"

        def convert_envvar(self, value, param, ctx):
            return ("inner-a", "inner-b")

    @click.command()
    @click.option("--pair", multiple=True, type=PassthroughTuple(), envvar="PAIR")
    def cli(pair):
        click.echo("|".join(pair))

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"PAIR": "a:b"})
    assert result.exit_code == 0, result.output
    assert result.output == "inner-a|inner-b\n"


def test_fixed_nargs_envvar_hook_returns_exact_arity():
    class ColonPair(click.ParamType):
        name = "colon_pair"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            return tuple(value.split(":"))

    @click.command()
    @click.option("--pair", nargs=2, type=ColonPair(), envvar="PAIR")
    def cli(pair):
        click.echo(f"{pair[0]}|{pair[1]}")

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"PAIR": "left:right"})
    assert result.exit_code == 0, result.output
    assert result.output == "left|right\n"


def test_fixed_nargs_envvar_hook_arity_mismatch_raises():
    class BadArity(click.ParamType):
        name = "bad_arity"

        def convert(self, value, param, ctx):
            return value

        def convert_envvar(self, value, param, ctx):
            return ("only-one",)

    @click.command()
    @click.option("--pair", nargs=2, type=BadArity(), envvar="PAIR")
    def cli(pair):
        click.echo(pair)

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"PAIR": "x:y"})
    assert result.exit_code == 2


def test_convert_only_type_env_multiple_whitespace_split_unchanged():
    received: list[object] = []

    class RecordType(click.ParamType[str]):
        name = "record"

        def convert(self, value, param, ctx):
            received.append(value)
            return value

    @click.command()
    @click.option("--items", multiple=True, type=RecordType(), envvar="ITEMS")
    def cli(items):
        click.echo("|".join(items))

    runner = CliRunner()
    result = runner.invoke(cli, [], env={"ITEMS": "foo bar baz"})
    assert result.exit_code == 0, result.output
    assert received == ["foo", "bar", "baz"]
    assert result.output == "foo|bar|baz\n"


def test_builtin_path_type_keeps_pathsep_envvar_splitting():
    @click.command()
    @click.option("--paths", multiple=True, type=click.Path())
    def cli(paths):
        click.echo("|".join(paths))

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [],
        auto_envvar_prefix="TEST",
        env={"TEST_PATHS": f"one{os.path.pathsep}two"},
    )
    assert result.exit_code == 0, result.output
    assert result.output == "one|two\n"


def test_cli_multiple_passes_each_argv_value_through_convert():
    received: list[object] = []

    class RecordType(click.ParamType[str]):
        name = "record"

        def convert(self, value, param, ctx):
            received.append(value)
            return value

        def convert_envvar(self, value, param, ctx):
            raise AssertionError("convert_envvar must not run for command-line values")

    @click.command()
    @click.option("--items", multiple=True, type=RecordType())
    def cli(items):
        click.echo("|".join(items))

    runner = CliRunner()
    result = runner.invoke(cli, ["--items", "one", "--items", "two"])
    assert result.exit_code == 0, result.output
    assert received == ["one", "two"]
    assert result.output == "one|two\n"


def test_default_map_still_uses_convert_not_envvar_hook():
    env_calls: list[str] = []
    convert_calls: list[object] = []

    class Tracked(click.ParamType[str]):
        name = "tracked"

        def convert(self, value, param, ctx):
            convert_calls.append(value)
            return value.upper()

        def convert_envvar(self, value, param, ctx):
            env_calls.append(value)
            return value.lower()

    @click.command()
    @click.option("--tag", type=Tracked())
    def cli(tag):
        click.echo(tag)

    runner = CliRunner()
    result = runner.invoke(cli, [], default_map={"tag": "from-map"})
    assert result.exit_code == 0, result.output
    assert env_calls == []
    assert convert_calls == ["from-map"]
    assert result.output == "FROM-MAP\n"