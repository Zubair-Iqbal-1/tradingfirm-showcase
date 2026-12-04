"""
TradingFirm — PocketTrading's numbers (spec docs/specs/pocket-trading.md §4.4; R8). Prices and percents leave the service
as strings made with Decimal, so the page never rounds. A level is shown exactly as it is stored; the one rounding is the
fall-day levels' and the scorer's to the cent (D8).
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")
TENTH = Decimal("0.1")
MINUS = "−"                          # U+2212, the board's


class BadNumber(ValueError):
    """A stored value that is not a usable number (missing, a word, NaN, zero or negative where a price is due)."""


def dec(value) -> Decimal:
    """A number as the services store it (a JSON number parsed as Decimal, or a decimal string) → Decimal."""
    if isinstance(value, bool) or value is None:
        raise BadNumber(f"not a number: {value!r}")
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise BadNumber(f"not a number: {value!r}") from None
    if not d.is_finite():
        raise BadNumber(f"not a number: {value!r}")
    return d


def positive(value) -> Decimal:
    d = dec(value)
    if d <= 0:
        raise BadNumber(f"not above zero: {value!r}")
    return d


def cents(value) -> Decimal:
    """To the cent, half-up."""
    return positive(value).quantize(CENT, rounding=ROUND_HALF_UP)


def price(value) -> str:
    """A level as stored: at least two decimals, never rounded (R8) — 48.2 → "48.20", 76.2247 → "76.2247"."""
    d = positive(value)
    if -d.as_tuple().exponent <= 2:
        return str(d.quantize(CENT))
    return format(d.normalize(), "f")


def price_cents(value) -> str:
    """A level to the cent, half-up (D8: the fall-day list's and the scorer's unrounded levels)."""
    return str(cents(value))


def percent(level, entry) -> str:
    """(level − entry) ÷ entry × 100, one decimal, half-up; the sign follows the rounded value, none on 0.0 (R8)."""
    e = positive(entry)
    q = ((dec(level) - e) / e * 100).quantize(TENTH, rounding=ROUND_HALF_UP)
    sign = "+" if q > 0 else MINUS if q < 0 else ""
    return f"{sign}{abs(q)}%"
