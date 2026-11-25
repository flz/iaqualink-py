from __future__ import annotations


def parse_temperature(value: object) -> float | None:
    """Coerce a wire temperature to float; None for missing/empty/invalid.

    Systems report temperatures as numbers or numeric strings, and use ""
    (or omit the field) when a probe has no reading.
    """
    if not isinstance(value, (int, float, str)) or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):  # fmt: skip
        return None
