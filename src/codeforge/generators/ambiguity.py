def resolve_ambiguities(spec, feature):
    if spec.repository == "click" and feature.title.casefold() == "custom help section ordering":
        baseline = (
            "The baseline order is Usage, docstring, Positional arguments, Options, "
            "Commands (groups only), and epilog."
        )
        return spec.model_copy(update={
            "problem_statement": spec.problem_statement + " " + baseline,
            "expected_behavior": [baseline, *spec.expected_behavior],
        })
    return spec
