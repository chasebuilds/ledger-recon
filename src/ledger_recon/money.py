"""Money helpers. Every amount is a Decimal quantized to cents; floats are rejected."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
_STRIP = str.maketrans("", "", "$€£,  ")


def parse_amount(raw: str | int | Decimal) -> Decimal:
    """Parse '1,234.56', '$-12.00', '(45.10)', '12.00-' into Decimal. Floats raise TypeError."""
    if isinstance(raw, bool) or not isinstance(raw, (str, int, Decimal)):
        raise TypeError(f"amounts must be str, int or Decimal, not {type(raw).__name__}")
    if isinstance(raw, Decimal):
        return raw.quantize(CENT, rounding=ROUND_HALF_UP)
    if isinstance(raw, int):
        return Decimal(raw).quantize(CENT)
    s = raw.strip().upper().removesuffix("USD").strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.endswith("-"):
        neg, s = not neg, s[:-1]
    s = s.translate(_STRIP)
    if not s:
        raise ValueError(f"empty amount: {raw!r}")
    try:
        d = Decimal(s)
    except InvalidOperation as e:
        raise ValueError(f"bad amount: {raw!r}") from e
    return (-d if neg else d).quantize(CENT, rounding=ROUND_HALF_UP)


def to_cents(d: Decimal) -> int:
    return int((d * 100).to_integral_value(rounding=ROUND_HALF_UP))


def from_cents(c: int) -> Decimal:
    return (Decimal(c) / 100).quantize(CENT)


def fmt(d: Decimal, parens: bool = False) -> str:
    if parens and d < 0:
        return f"({-d:,.2f})"
    return f"{d:,.2f}"


def total(items) -> Decimal:
    return sum((t.amount for t in items), ZERO)
