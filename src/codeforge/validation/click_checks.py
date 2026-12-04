"""Reviewed behavioral mutations and expected no-op failures for the Click pilot."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Mutation:
    category: str
    old: str
    new: str
    detector: str


NOOP_FAILURES = {
    "test_custom_help_section_order_arguments_before_options",
    "test_custom_help_section_order_group_with_subcommands",
    "test_empty_list_help_section_order",
    "test_unknown_sections_ignored",
    "test_duplicate_sections_treated_as_unique",
    "test_missing_sections_appended_at_end",
    "test_empty_command_sections",
    "test_help_text_sections_and_case_insensitive_aliases",
}

MUTATIONS = (
    Mutation("incorrect-return",
             'self.format_help(ctx, formatter)\n        return formatter.getvalue().rstrip("\\n")',
             'self.format_help(ctx, formatter)\n        return formatter.getvalue().rstrip("\\n") + "\\nOptions:"',
             "test_duplicate_sections_treated_as_unique"),
    Mutation("missing-condition", "if help_section_order is not None and (", "if False and (",
             "test_invalid_order_raises_type_error"),
    Mutation("ignored-parameter", "self.help_section_order = help_section_order",
             "self.help_section_order = None", "test_unknown_sections_ignored"),
    Mutation("edge-case", "dict.fromkeys([*requested, *sections])", "[*requested, *sections]",
             "test_duplicate_sections_treated_as_unique"),
    Mutation("incomplete",
             'sections["options"] = super().format_options\n        sections["commands"] = self.format_commands',
             'sections["options"] = self.format_options',
             "test_custom_help_section_order_group_with_subcommands"),
)
