# Custom Help Section Ordering

Add an optional keyword argument `help_section_order: list[str] | None = None`
to Click commands and groups. It must also work via `@click.command()` and
`@click.group()`.

- Recognize the case-insensitive tokens `Usage`, `Docstring`, `Positional arguments`,
  `Options`, `Commands`, and `Epilog`. Accept `Arguments` as an alias for
  `Positional arguments`. Ignore unknown tokens and render each section at most once.
- Render requested sections first and append other sections in baseline order.
  The baseline is usage, docstring, positional arguments, options, commands
  (groups only), then epilog.
- Preserve the exact baseline output when the argument is omitted, `None`,
  or empty. Keep suppressing sections with no content and preserve existing headings.
- Raise `TypeError` for a non-list argument other than `None`, or a list containing
  non-string items.

Work in `/app` and keep unrelated Click behavior unchanged.
