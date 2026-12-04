"""Render the public requirements published in each Harbor package."""


def render_instruction_md(spec):
    blocks = [f"# {spec.title}", spec.problem_statement, "## Background", spec.background]
    for title, values in (
        ("Expected behavior", spec.expected_behavior),
        ("Public API requirements", spec.public_api),
        ("Functional requirements", spec.functional_requirements),
        ("Non-functional requirements", spec.non_functional_requirements),
        ("Acceptance criteria", spec.acceptance_criteria),
        ("Error handling", spec.error_handling),
        ("Edge cases", spec.edge_cases),
        ("Implementation constraints", spec.implementation_constraints),
        ("Out of scope", spec.out_of_scope),
    ):
        if values:
            blocks.extend([f"## {title}", "\n".join(f"- {value}" for value in values)])
    blocks.extend([
        "## Backward compatibility", spec.backward_compatibility,
        "## Working set",
        "Work in `/app`. Expected files: " + ", ".join(f"`{path}`" for path in spec.files_in_scope),
    ])
    return "\n\n".join(blocks) + "\n"
