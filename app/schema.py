"""A small JSON Schema validator for the subset our tool schemas use.

The same schema dicts are served by GET /tools and checked here, so the
documented contract and the enforced contract cannot drift apart.
Supported: type (object, string), properties, required, additionalProperties: false,
enum, minLength (on the trimmed value), maxLength.
"""

from .errors import INVALID_REQUEST, ToolError


def validate_args(schema: dict, args) -> dict:
    if not isinstance(args, dict):
        raise ToolError(INVALID_REQUEST, "args must be a JSON object.")
    properties = schema.get("properties", {})
    required = schema.get("required", [])

    # Models often send null for an optional argument they mean to leave out.
    cleaned = {k: v for k, v in args.items() if not (v is None and k not in required)}

    unknown = sorted(set(cleaned) - set(properties))
    if unknown and schema.get("additionalProperties") is False:
        raise ToolError(
            INVALID_REQUEST,
            f"Unknown argument(s): {', '.join(unknown)}. Allowed: {', '.join(properties) or 'none'}.",
        )
    for key in required:
        if cleaned.get(key) is None:
            raise ToolError(INVALID_REQUEST, f"Missing required argument: {key}.")

    for key, value in cleaned.items():
        rule = properties[key]
        if rule.get("type") == "string":
            if not isinstance(value, str):
                raise ToolError(INVALID_REQUEST, f"Argument {key} must be a string.")
            if "enum" in rule and value not in rule["enum"]:
                raise ToolError(
                    INVALID_REQUEST,
                    f"Argument {key} must be one of: {', '.join(rule['enum'])}. Got {value!r}.",
                )
            if len(value.strip()) < rule.get("minLength", 0):
                raise ToolError(
                    INVALID_REQUEST,
                    f"Argument {key} is too short (minimum {rule['minLength']} characters).",
                )
            if "maxLength" in rule and len(value) > rule["maxLength"]:
                raise ToolError(
                    INVALID_REQUEST,
                    f"Argument {key} is too long (maximum {rule['maxLength']} characters).",
                )
    return cleaned
