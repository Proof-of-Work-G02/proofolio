from functools import cache

from jsonschema import Draft202012Validator
from proofolio_llm.schema import bundle_schema, load_schema


@cache
def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(
        bundle_schema(load_schema(name)),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
