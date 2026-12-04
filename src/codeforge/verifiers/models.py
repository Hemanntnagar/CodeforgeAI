"""Structured input to the independent verifier compiler."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

Category = Literal["positive", "negative", "boundary", "edge_case", "error_handling",
                   "backward_compatibility", "integration"]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,79}$")]
Expression = Annotated[str, StringConstraints(min_length=1, max_length=1500)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Binding(StrictModel):
    name: Identifier
    expression: Expression


class Check(StrictModel):
    actual: Expression
    op: Literal["eq", "ne", "lt", "contains", "not_contains", "raises"]
    expected: Expression


class Case(StrictModel):
    name: Identifier
    categories: list[Category] = Field(min_length=1)
    criteria: list[StrictInt] = Field(max_length=64)
    setup: list[Binding] = Field(max_length=32)
    checks: list[Check] = Field(min_length=1, max_length=32)


class Suite(StrictModel):
    cases: list[Case] = Field(min_length=1, max_length=40)
