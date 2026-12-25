"""Plain text placeholders. No evaluation, attribute access or recursive interpolation."""
import re

_SLOT = re.compile(r"\{\{[ \t]*([A-Za-z_][A-Za-z_0-9]{0,63})[ \t]*\}\}")


class TemplateError(ValueError):
    """Validation errors never include template content or variable values."""


def variables(system: str, user: str) -> tuple[str, ...]:
    names = set()
    for text in (system, user):
        if not isinstance(text, str) or len(text) > 16384 or "\x00" in text:
            raise TemplateError("Invalid template")
        residue = _SLOT.sub("", text)
        if any(marker in residue for marker in ("{{", "}}", "{%", "%}", "{#", "#}")):
            raise TemplateError("Invalid placeholder")
        names.update(_SLOT.findall(text))
    if not user.strip() or len(names) > 32:
        raise TemplateError("Invalid user template or variable count")
    return tuple(sorted(names))


def render(system: str, user: str, values: dict[str, str]) -> list[dict[str, str]]:
    names = variables(system, user)
    if not isinstance(values, dict) or set(names) != values.keys():
        raise TemplateError("Variables must match exactly")
    for value in values.values():
        if not isinstance(value, str) or len(value) > 8192 or "\x00" in value:
            raise TemplateError("Invalid variable value")
    messages = []
    remaining = 32768
    for role, text in (("system", system), ("user", user)):
        if role == "system" and not text.strip():
            continue
        size = len(text)
        for match in _SLOT.finditer(text):
            size += len(values[match[1]]) - len(match[0])
        if size > remaining:
            raise TemplateError("Rendered prompt too large")
        remaining -= size
        content = _SLOT.sub(lambda match: values[match[1]], text)
        if not content.strip():
            raise TemplateError("Empty rendered message")
        messages.append({"role": role, "content": content})
    return messages
