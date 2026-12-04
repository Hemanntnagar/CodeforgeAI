import click
from click.testing import CliRunner


def test_group_moves_commands_and_arguments_first():
    v_runner = CliRunner()
    v_group = click.Group('demo', params=[click.Argument(['item'], help='Input description'), click.Option(['--flag'], help='Flag description')], help='Group description', epilog='End description', help_section_order=['commands', 'Arguments'])
    v_child = v_group.add_command(click.Command('child', help='Child description'))
    v_result = v_runner.invoke(v_group, ['--help'], terminal_width=80)
    assert v_result.exit_code == 0
    assert v_result.output.index('Commands:') < v_result.output.index('Positional arguments:')
    assert v_result.output.index('Positional arguments:') < v_result.output.index('Usage:')
    assert v_result.output.index('Usage:') < v_result.output.index('Group description')
    assert v_result.output.index('Group description') < v_result.output.index('Options:')
    assert v_result.output.index('Options:') < v_result.output.index('End description')
    assert 'Input description' in v_result.output
    assert 'Child description' in v_result.output


def test_duplicates_and_unknown_tokens_preserve_one_options_heading():
    v_runner = CliRunner()
    v_cmd = click.Command('demo', help_section_order=['Options', 'OPTIONS', 'Unknown'])
    v_result = v_runner.invoke(v_cmd, ['--help'], terminal_width=80)
    assert v_result.exit_code == 0
    assert v_result.output.count('Options:') == 1
    assert v_result.output.index('Options:') < v_result.output.index('Usage:')
    assert 'Unknown' not in v_result.output


def test_none_empty_and_omitted_order_preserve_help():
    v_runner = CliRunner()
    v_omitted = click.Command('demo', help='Demo description', epilog='End description')
    v_none = click.Command('demo', help='Demo description', epilog='End description', help_section_order=None)
    v_empty = click.Command('demo', help='Demo description', epilog='End description', help_section_order=[])
    v_baseline = v_runner.invoke(v_omitted, ['--help'], terminal_width=80)
    v_none_help = v_runner.invoke(v_none, ['--help'], terminal_width=80)
    v_empty_help = v_runner.invoke(v_empty, ['--help'], terminal_width=80)
    assert v_baseline.exit_code == 0
    assert v_none_help.exit_code == 0
    assert v_empty_help.exit_code == 0
    assert v_baseline.output.index('Usage:') < v_baseline.output.index('Demo description')
    assert v_baseline.output.index('Demo description') < v_baseline.output.index('Options:')
    assert v_baseline.output.index('Options:') < v_baseline.output.index('End description')
    assert v_none_help.output == v_baseline.output
    assert v_empty_help.output == v_baseline.output


def test_absent_sections_stay_absent():
    v_runner = CliRunner()
    v_cmd = click.Command('demo', help_section_order=['Commands', 'Positional arguments', 'Options'])
    v_result = v_runner.invoke(v_cmd, ['--help'], terminal_width=80)
    assert v_result.exit_code == 0
    assert v_result.output.index('Options:') < v_result.output.index('Usage:')
    assert 'Commands:' not in v_result.output
    assert 'Positional arguments:' not in v_result.output


def test_argument_aliases_use_the_first_occurrence():
    v_runner = CliRunner()
    v_cmd = click.Command('demo', params=[click.Argument(['item'], help='Input description')], help_section_order=['aRgUmEnTs', 'Options', 'Positional arguments'])
    v_result = v_runner.invoke(v_cmd, ['--help'], terminal_width=80)
    assert v_result.exit_code == 0
    assert v_result.output.index('Positional arguments:') < v_result.output.index('Options:')
    assert v_result.output.index('Options:') < v_result.output.index('Usage:')
    assert v_result.output.count('Positional arguments:') == 1


def test_configured_order_preserves_callback_result():
    v_runner = CliRunner()
    v_baseline = click.Command('demo', params=[click.Argument(['object'])], callback=str)
    v_reordered = click.Command('demo', params=[click.Argument(['object'])], callback=str, help_section_order=['Options'])
    v_before = v_runner.invoke(v_baseline, ['sample'], standalone_mode=False)
    v_after = v_runner.invoke(v_reordered, ['sample'], standalone_mode=False)
    assert v_before.exit_code == 0
    assert v_after.exit_code == 0
    assert v_before.return_value == 'sample'
    assert v_after.return_value == 'sample'
    assert v_after.output == v_before.output
