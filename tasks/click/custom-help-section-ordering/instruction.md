# Custom Help Section Ordering

CLI tools often have specific needs for how their help messages are structured. Currently, click renders sections in a fixed order ('Usage', 'Options', 'Arguments', 'Commands'). Implement support for customizing the section order in generated help messages by allowing users to define a custom order via a new parameter on `click.Command` and `click.Group`.

## Background

Click generates help texts for commands and groups by formatting different sections such as Usage, Options, Arguments, and Subcommands. Developers require flexibility in ordering these sections to prioritize the most relevant information for complex commands or groups.

## Public API

- click.Command.__init__(..., help_section_order: list[str] | None = None)
- click.Group.__init__(..., help_section_order: list[str] | None = None)
- click.command(..., help_section_order: list[str] | None = None)
- click.group(..., help_section_order: list[str] | None = None)

## Acceptance criteria

- A new `help_section_order` parameter (type: list[str]) is added to `click.Command` and `click.Group` initializers and decorators.
- When `help_section_order` is provided, sections are rendered in the specified order.
- If `help_section_order` is not provided or is an empty list, the default section order ('Usage', 'Options', 'Arguments', 'Commands') is maintained.
- Sections not explicitly listed in `help_section_order` still appear, appended to the end in their default relative order.
- A test case demonstrates a command with options, arguments, and subcommands, verifying that the help output reflects a custom section order (e.g., Arguments before Options).

## Constraints

- Preserve all existing help formatting functionality and default behavior when `help_section_order` is absent or empty.
- Maintain compatibility with existing command and group subclasses.

Fully backward compatible. Existing commands and groups without `help_section_order` will continue to use the default section ordering.

## Edge cases

- An empty list is provided for `help_section_order` (should revert to default order).
- The list contains unknown section names (should be ignored, and other valid sections processed).
- The list contains duplicate section names (should be treated as unique, first occurrence dictates order).
- A command or group has no parameters or subcommands, so some sections are naturally empty (should not cause errors).

## Scope

Modify the existing project in `/app`. Files expected to change include: src/click/core.py, src/click/formatting.py.

Do not add unrelated features. Existing public behavior must keep working.

## Non-goals

- Adding support for custom section names or completely arbitrary user-defined sections outside of the standard click command sections.
- Changing the internal help formatting layout or styling rules beyond section ordering.
