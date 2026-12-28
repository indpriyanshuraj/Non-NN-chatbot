"""SymPy maths, unit conversion, word-problem grammar, and local date arithmetic (§12).

Never uses Python `eval()`; parses expressions safely via SymPy's `parse_expr`
with an explicit allowed symbol/function whitelist, catches division by zero
(never emitting inf/zoo/nan), and performs mandatory independent recomputation.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

_X = sp.Symbol("x")
_Y = sp.Symbol("y")
_Z = sp.Symbol("z")
_ALLOWED_LOCALS: dict[str, Any] = {
    "x": _X,
    "y": _Y,
    "z": _Z,
    "sqrt": sp.sqrt,
    "abs": sp.Abs,
    "factorial": sp.factorial,
    "pi": sp.pi,
    "e": sp.E,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "log": sp.log,
}
_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)

# Unit conversion table (all linear factors to base unit per category, plus temp special-case).
_LINEAR_UNITS: dict[str, tuple[str, sp.Rational]] = {
    "km": ("length", sp.Rational(1000)),
    "kilometre": ("length", sp.Rational(1000)),
    "kilometres": ("length", sp.Rational(1000)),
    "kilometer": ("length", sp.Rational(1000)),
    "kilometers": ("length", sp.Rational(1000)),
    "meter": ("length", sp.Rational(1)),
    "meters": ("length", sp.Rational(1)),
    "metre": ("length", sp.Rational(1)),
    "metres": ("length", sp.Rational(1)),
    "cm": ("length", sp.Rational(1, 100)),
    "mm": ("length", sp.Rational(1, 1000)),
    "mi": ("length", sp.Rational(1609344, 1000)),
    "mile": ("length", sp.Rational(1609344, 1000)),
    "miles": ("length", sp.Rational(1609344, 1000)),
    "ft": ("length", sp.Rational(3048, 10000)),
    "foot": ("length", sp.Rational(3048, 10000)),
    "feet": ("length", sp.Rational(3048, 10000)),
    "kg": ("mass", sp.Rational(1000)),
    "kilogram": ("mass", sp.Rational(1000)),
    "kilograms": ("mass", sp.Rational(1000)),
    "g": ("mass", sp.Rational(1)),
    "gram": ("mass", sp.Rational(1)),
    "grams": ("mass", sp.Rational(1)),
    "lb": ("mass", sp.Rational(45359237, 100000)),
    "lbs": ("mass", sp.Rational(45359237, 100000)),
    "pound": ("mass", sp.Rational(45359237, 100000)),
    "pounds": ("mass", sp.Rational(45359237, 100000)),
    "oz": ("mass", sp.Rational(28349523125, 1000000000)),
    "second": ("time", sp.Rational(1)),
    "seconds": ("time", sp.Rational(1)),
    "sec": ("time", sp.Rational(1)),
    "secs": ("time", sp.Rational(1)),
    "minute": ("time", sp.Rational(60)),
    "minutes": ("time", sp.Rational(60)),
    "min": ("time", sp.Rational(60)),
    "mins": ("time", sp.Rational(60)),
    "hour": ("time", sp.Rational(3600)),
    "hours": ("time", sp.Rational(3600)),
    "hr": ("time", sp.Rational(3600)),
    "hrs": ("time", sp.Rational(3600)),
    "day": ("time", sp.Rational(86400)),
    "days": ("time", sp.Rational(86400)),
    "week": ("time", sp.Rational(604800)),
    "weeks": ("time", sp.Rational(604800)),
}

_TEMP_ALIASES = {
    "c": "c", "°c": "c", "celsius": "c",
    "f": "f", "°f": "f", "fahrenheit": "f",
    "k": "k", "°k": "k", "kelvin": "k",
}

_AMBIGUOUS_UNIT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s+(m)\b(?!\s+(?:to|in)\b)")


@dataclass(frozen=True)
class ToolOutput:
    ok: bool
    kind: str
    value: Any
    formatted: str
    recomputed_ok: bool
    expression: str = ""
    error: str = ""


def _format_num(val: sp.Basic) -> str:
    # Plain numbers do not need sp.simplify(); that call is the slowest step and
    # was running on every numeric answer.
    if val.is_Integer:
        return str(int(val))
    if val.is_Float:
        # str() keeps the precision the Float was built with; float() would
        # expose binary noise (3.14 -> 3.14013671875).
        text = str(val)
        return text if len(text) <= 12 else f"{float(val):.4f}".rstrip("0").rstrip(".")
    if val.is_Rational:
        if val.q == 1:
            return str(int(val))
        f = float(val.evalf())
    elif val.is_number:
        f = float(val.evalf())
    else:
        simplified = sp.simplify(val)
        if simplified.is_integer:
            return str(int(simplified))
        if simplified.is_number:
            f = float(simplified.evalf())
        else:
            return str(simplified)
    if abs(f - round(f)) < 1e-9:
        return str(int(round(f)))
    return f"{f:.4f}".rstrip("0").rstrip(".")


def _is_non_finite(val: sp.Basic) -> bool:
    return val in (sp.oo, -sp.oo, sp.zoo, sp.nan) or val.has(sp.oo, -sp.oo, sp.zoo, sp.nan)


_WORD_OPERATORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsquare root of\b"), "sqrt"),
    (re.compile(r"\bsqrt of\b"), "sqrt"),
    (re.compile(r"\bto the power of\b"), "^"),
    (re.compile(r"\bmultiplied by\b"), "*"),
    (re.compile(r"\btimes\b"), "*"),
    (re.compile(r"\bdivided by\b"), "/"),
    (re.compile(r"\bplus\b"), "+"),
    (re.compile(r"\bminus\b"), "-"),
    (re.compile(r"\bsquared\b"), "^2"),
    (re.compile(r"\bcubed\b"), "^3"),
)

# Only these names may appear in an expression; anything else is refused rather
# than turned into a product of single-letter symbols (the old "12 times 4"
# became 48*E*i*m*s*t bug).
_ALLOWED_WORDS = frozenset({"x", "y", "z", "sqrt", "abs", "factorial", "pi", "e", "sin", "cos", "tan", "log"})
_MAX_EXPONENT = 1000


def _normalise_expression(expr: str) -> str:
    out = expr.casefold().strip()
    for pattern, replacement in _WORD_OPERATORS:
        out = pattern.sub(replacement, out)
    out = re.sub(r"\bsqrt\s+(\d+(?:\.\d+)?)", r"sqrt(\1)", out)
    return out.strip()


def _exponent_is_safe(cleaned: str) -> bool:
    powers = re.findall(r"\^\s*([0-9]+(?:\.[0-9]+)?)", cleaned)
    if len(powers) > 1:
        return False
    for power in powers:
        if float(power) > _MAX_EXPONENT:
            return False
    return True


@lru_cache(maxsize=256)
def _safe_parse(expr_str: str) -> sp.Basic:
    cleaned = expr_str.replace(",", "").replace("×", "*").replace("÷", "/").replace("−", "-")
    cleaned = _normalise_expression(cleaned)
    if not re.fullmatch(r"[0-9a-zA-Z\s+\-*/().^]+", cleaned):
        raise ValueError("Unsupported characters in math expression")
    if "__" in cleaned or len(cleaned) > 120:
        raise ValueError("Disallowed expression")
    for token in re.findall(r"[a-zA-Z]+", cleaned):
        if token not in _ALLOWED_WORDS:
            raise ValueError(f"Unknown word in expression: {token}")
    if not _exponent_is_safe(cleaned):
        raise ValueError("Exponent too large or chained powers are not allowed")
    parsed = parse_expr(cleaned, local_dict=_ALLOWED_LOCALS, transformations=_TRANSFORMS, evaluate=True)
    if len(str(parsed)) > 400:
        raise ValueError("Expression grew too large to evaluate safely")
    return parsed


def _convert_temp(val: sp.Rational, src: str, dst: str) -> sp.Rational:
    # Convert to Celsius first, then target scale (exact SymPy Rational arithmetic).
    if src == "c":
        c = val
    elif src == "f":
        c = (val - 32) * sp.Rational(5, 9)
    else:
        c = val - sp.Rational(27315, 100)
    if dst == "c":
        return c
    if dst == "f":
        return c * sp.Rational(9, 5) + 32
    return c + sp.Rational(27315, 100)


def try_date_arithmetic(text: str, *, today: dt.date | None = None) -> ToolOutput | None:
    ref = today or dt.date.today()
    low = text.casefold().strip()

    # "days between YYYY-MM-DD and YYYY-MM-DD"
    m_between = re.search(
        r"\bdays?\s+between\s+(\d{4}-\d{2}-\d{2})\s+and\s+(\d{4}-\d{2}-\d{2})\b", low
    )
    if m_between:
        d1 = dt.date.fromisoformat(m_between.group(1))
        d2 = dt.date.fromisoformat(m_between.group(2))
        diff = abs((d2 - d1).days)
        return ToolOutput(
            ok=True,
            kind="date_arithmetic",
            value={"days": diff, "start": d1.isoformat(), "end": d2.isoformat()},
            formatted=f"There are **{diff} days** between `{d1.isoformat()}` and `{d2.isoformat()}`.",
            recomputed_ok=abs((d1 - d2).days) == diff,
            expression=f"|{d2} - {d1}|",
        )

    # "days until YYYY-MM-DD" / "how many days left until ..."
    m_until = re.search(r"\bdays?\s+(?:left\s+)?until\s+(\d{4}-\d{2}-\d{2})\b", low)
    if m_until:
        target = dt.date.fromisoformat(m_until.group(1))
        diff = (target - ref).days
        when = "from now" if diff >= 0 else "ago"
        return ToolOutput(
            ok=True,
            kind="date_arithmetic",
            value={"days": diff, "target": target.isoformat(), "today": ref.isoformat()},
            formatted=f"**{abs(diff)} days** {when} ({target.strftime('%A, %d %B %Y')}).",
            recomputed_ok=(ref + dt.timedelta(days=diff)) == target,
            expression=f"{target.isoformat()} - {ref.isoformat()}",
        )

    # "how old is someone born in 2000" / "age if born on 2000-05-01"
    m_age = re.search(
        r"\bhow old\b.*?\bborn\s+(?:in\s+|on\s+)?(\d{4})(?:-(\d{2})-(\d{2}))?", low
    )
    if m_age:
        year = int(m_age.group(1))
        month = int(m_age.group(2) or 1)
        day = int(m_age.group(3) or 1)
        try:
            born = dt.date(year, month, day)
        except ValueError:
            return None
        age = ref.year - born.year - ((ref.month, ref.day) < (born.month, born.day))
        return ToolOutput(
            ok=True,
            kind="date_arithmetic",
            value={"age": age, "born": born.isoformat(), "today": ref.isoformat()},
            formatted=f"Born on `{born.isoformat()}`, that is **{age} years** old on `{ref.isoformat()}`.",
            recomputed_ok=(born.year + age) == ref.year or (born.year + age + 1) == ref.year,
            expression=f"{ref.isoformat()} - {born.isoformat()}",
        )

    # "10 days from today / ago"
    m_rel = re.search(r"\b(\d+)\s+days?\s+(from today|from now|after today|ago)\b", low)
    if m_rel:
        n = int(m_rel.group(1))
        direction = -1 if m_rel.group(2) == "ago" else 1
        target = ref + dt.timedelta(days=direction * n)
        verify_days = (target - ref).days
        return ToolOutput(
            ok=True,
            kind="date_arithmetic",
            value={"date": target.isoformat(), "delta_days": direction * n},
            formatted=f"{n} days {'ago' if direction < 0 else 'from today'} is **{target.strftime('%A, %d %B %Y')}** (`{target.isoformat()}`).",
            recomputed_ok=verify_days == direction * n,
            expression=f"{ref.isoformat()} {'-' if direction < 0 else '+'} {n}d",
        )
    return None


def try_currency_parse(text: str) -> tuple[float, str, str] | None:
    """Parse 'convert 100 USD to INR' / '50 eur in usd' for Frankfurter."""
    m = re.search(
        r"\b(?:convert\s+)?([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*([A-Za-z]{3})\s+(?:to|in|into)\s+([A-Za-z]{3})\b",
        text.strip(),
        re.IGNORECASE,
    )
    if not m:
        return None
    known = {"USD", "INR", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "CNY", "SGD", "NZD", "AED"}
    src, dst = m.group(2).upper(), m.group(3).upper()
    if src in known and dst in known and src != dst:
        return float(m.group(1).replace(",", "")), src, dst
    return None


def solve_maths(text: str) -> ToolOutput:
    """Solve arithmetic, percentages, ratios, equations, units, and simple word problems."""
    raw = text.strip()
    low = raw.casefold()

    # Date arithmetic never calls an API.
    date_out = try_date_arithmetic(raw)
    if date_out is not None:
        return date_out

    # Ambiguous unit notice (build-plan §14: "5 m" could be metres vs miles/minutes)
    if _AMBIGUOUS_UNIT_RE.search(raw) and not re.search(r"\b(?:to|in|into)\b", low):
        num = _AMBIGUOUS_UNIT_RE.search(raw).group(1)  # type: ignore[union-attr]
        return ToolOutput(
            ok=True,
            kind="ambiguous_unit",
            value={"number": num, "unit": "m"},
            formatted=f"`{num} m` is ambiguous (normally **metres**, sometimes shorthand for **miles** or **minutes**). Please specify the full unit and target unit.",
            recomputed_ok=True,
        )

    # 1. Percentage: "18% of 2,400"
    m_pct = re.search(
        r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|percent)\s+of\s+([+-]?\d+(?:,\d{3})*(?:\.\d+)?)",
        low,
    )
    if m_pct:
        p = sp.Rational(m_pct.group(1).replace(",", ""))
        base = sp.Rational(m_pct.group(2).replace(",", ""))
        res = (p / 100) * base
        recheck = (base * p) / 100
        return ToolOutput(
            ok=True,
            kind="maths",
            value={"result": _format_num(res)},
            formatted=f"**{_format_num(p)}% of {_format_num(base)} = {_format_num(res)}**.",
            recomputed_ok=sp.simplify(res - recheck) == 0,
            expression=f"({p}/100)*{base}",
        )

    # 1b. Percentage change: "percentage increase from 50 to 75"
    m_change = re.search(
        r"(?:percentage\s+)?(increase|decrease)\s+(?:from\s+)?([+-]?\d+(?:[.,]\d+)?)\s+to\s+([+-]?\d+(?:[.,]\d+)?)",
        low,
    )
    if m_change:
        direction, a, b = m_change.group(1), sp.Rational(m_change.group(2).replace(",", "")), sp.Rational(m_change.group(3).replace(",", ""))
        if a == 0:
            return ToolOutput(
                ok=False, kind="division_by_zero", value=None,
                formatted="Cannot compute a percentage change from **zero** (division by zero).",
                recomputed_ok=False, error="division_by_zero",
            )
        pct = ((b - a) / a) * 100
        recheck = (b - a) * 100 / a
        word = "increase" if pct >= 0 else "decrease"
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(pct)},
            formatted=f"That is a **{_format_num(abs(pct))}% {word}** (from {_format_num(a)} to {_format_num(b)}).",
            recomputed_ok=sp.simplify(pct - recheck) == 0,
            expression=f"(({b}-{a})/{a})*100",
        )

    # 1c. Discount: "25% off 1499"
    m_off = re.search(
        r"([+-]?\d+(?:[.,]\d+)?)\s*(?:%|percent)\s+off\s+([+-]?\d+(?:,\d{3})*(?:\.\d+)?)", low
    )
    if m_off:
        pct = sp.Rational(m_off.group(1).replace(",", ""))
        price = sp.Rational(m_off.group(2).replace(",", ""))
        final = price * (1 - pct / 100)
        saved = price - final
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(final), "saved": _format_num(saved)},
            formatted=f"**{_format_num(pct)}% off {_format_num(price)} = {_format_num(final)}** (you save {_format_num(saved)}).",
            recomputed_ok=sp.simplify((final + saved) - price) == 0,
            expression=f"{price}*(1-{pct}/100)",
        )

    # 1d. "20 is what percent of 80"
    m_is_pct = re.search(
        r"([+-]?\d+(?:[.,]\d+)?)\s+is\s+what\s+(?:%|percent)\s+of\s+([+-]?\d+(?:[.,]\d+)?)", low
    )
    if m_is_pct:
        part = sp.Rational(m_is_pct.group(1).replace(",", ""))
        whole = sp.Rational(m_is_pct.group(2).replace(",", ""))
        if whole == 0:
            return ToolOutput(
                ok=False, kind="division_by_zero", value=None,
                formatted="Cannot take a percentage of **zero** (division by zero).",
                recomputed_ok=False, error="division_by_zero",
            )
        pct = (part / whole) * 100
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(pct)},
            formatted=f"**{_format_num(part)} is {_format_num(pct)}% of {_format_num(whole)}**.",
            recomputed_ok=sp.simplify((whole * pct) / 100 - part) == 0,
            expression=f"({part}/{whole})*100",
        )

    # 1e. "increase 200 by 10%"
    m_inc_by = re.search(
        r"(increase|decrease)\s+([+-]?\d+(?:[.,]\d+)?)\s+by\s+(\d+(?:[.,]\d+)?)\s*(?:%|percent)", low
    )
    if m_inc_by:
        direction = m_inc_by.group(1)
        base = sp.Rational(m_inc_by.group(2).replace(",", ""))
        pct = sp.Rational(m_inc_by.group(3).replace(",", ""))
        delta = base * pct / 100
        res = base + delta if direction == "increase" else base - delta
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"{direction.title()} {_format_num(base)} by {_format_num(pct)}% = **{_format_num(res)}**.",
            recomputed_ok=sp.simplify(res - (base + (delta if direction == "increase" else -delta))) == 0,
            expression=f"{base}{'+' if direction == 'increase' else '-'}{base}*{pct}/100",
        )

    # 1f. Geometry: circle, triangle, cube
    m_circle = re.search(r"area of (?:a )?circle with radius\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_circle:
        r = sp.Rational(m_circle.group(1))
        res = sp.pi * r ** 2
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Area of circle (radius {_format_num(r)}) = **{_format_num(res)}** (πr²).",
            recomputed_ok=sp.simplify(res - sp.pi * r * r) == 0,
            expression=f"pi*{r}^2",
        )
    m_circ = re.search(r"(?:circumference|perimeter) of (?:a )?circle with radius\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_circ:
        r = sp.Rational(m_circ.group(1))
        res = 2 * sp.pi * r
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Circumference of circle (radius {_format_num(r)}) = **{_format_num(res)}** (2πr).",
            recomputed_ok=sp.simplify(res - 2 * sp.pi * r) == 0,
            expression=f"2*pi*{r}",
        )
    m_tri = re.search(
        r"area of (?:a )?triangle with base\s+([+-]?\d+(?:\.\d+)?)\s+and height\s+([+-]?\d+(?:\.\d+)?)", low
    )
    if m_tri:
        b, h = sp.Rational(m_tri.group(1)), sp.Rational(m_tri.group(2))
        res = b * h / 2
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Area of triangle (base {_format_num(b)}, height {_format_num(h)}) = **{_format_num(res)}** (½bh).",
            recomputed_ok=sp.simplify(res * 2 - b * h) == 0,
            expression=f"({b}*{h})/2",
        )
    m_cube = re.search(r"volume of (?:a )?cube with side\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_cube:
        a = sp.Rational(m_cube.group(1))
        res = a ** 3
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Volume of cube (side {_format_num(a)}) = **{_format_num(res)}** (a³).",
            recomputed_ok=sp.simplify(res - a * a * a) == 0,
            expression=f"{a}^3",
        )

    # 1g. Number theory: gcd, lcm, primality, rounding, combinations
    m_gcd = re.search(r"\b(?:gcd|hcf|greatest common divisor)\s+of\s+(\d+)\s+and\s+(\d+)", low)
    if m_gcd:
        a, b = int(m_gcd.group(1)), int(m_gcd.group(2))
        res = sp.gcd(a, b)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"GCD of {a} and {b} = **{res}**.",
            recomputed_ok=a % int(res) == 0 and b % int(res) == 0,
            expression=f"gcd({a},{b})",
        )
    m_lcm = re.search(r"\blcm\s+of\s+(\d+)\s+and\s+(\d+)", low)
    if m_lcm:
        a, b = int(m_lcm.group(1)), int(m_lcm.group(2))
        res = sp.lcm(a, b)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"LCM of {a} and {b} = **{res}**.",
            recomputed_ok=int(res) % a == 0 and int(res) % b == 0,
            expression=f"lcm({a},{b})",
        )
    m_prime = re.search(r"\bis\s+(\d+)\s+(?:a\s+)?prime\b", low)
    if m_prime:
        n = int(m_prime.group(1))
        res = sp.isprime(n)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"**{n} is {'prime' if res else 'not prime'}**.",
            recomputed_ok=True,
            expression=f"isprime({n})",
        )
    m_round = re.search(r"\bround\s+([+-]?\d+(?:\.\d+)?)\s+to\s+(\d+)\s+decimal", low)
    if m_round:
        places = int(m_round.group(2))
        quantised = Decimal(m_round.group(1)).quantize(
            Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
        )
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(quantised)},
            formatted=f"{m_round.group(1)} rounded to {places} decimal places = **{quantised}**.",
            recomputed_ok=True,
            expression=f"round({m_round.group(1)},{places})",
        )
    m_choose = re.search(r"\b(\d+)\s+choose\s+(\d+)\b", low)
    if m_choose:
        n, k = int(m_choose.group(1)), int(m_choose.group(2))
        if k > n:
            return ToolOutput(
                ok=False, kind="maths_error", value=None,
                formatted=f"Cannot choose {k} from {n} — k must not exceed n.",
                recomputed_ok=False, error="choose_range",
            )
        res = sp.binomial(n, k)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"**{n} choose {k} = {res}**.",
            recomputed_ok=int(res) == int(sp.factorial(n) / (sp.factorial(k) * sp.factorial(n - k))),
            expression=f"binomial({n},{k})",
        )

    # 2. Unit conversion: "convert 100 km to miles", "0°C to °F", "how many minutes in 3 hours"
    m_how_many = re.search(r"how many\s+([a-z]+)\s+(?:are\s+)?in\s+(\d+(?:\.\d+)?)\s+([a-z]+)", low)
    if m_how_many:
        target, value_s, source = m_how_many.group(1), m_how_many.group(2), m_how_many.group(3)
        if source in _LINEAR_UNITS and target in _LINEAR_UNITS and _LINEAR_UNITS[source][0] == _LINEAR_UNITS[target][0]:
            val = sp.Rational(value_s)
            f1, f2 = _LINEAR_UNITS[source][1], _LINEAR_UNITS[target][1]
            res = val * f1 / f2
            return ToolOutput(
                ok=True, kind="unit_conversion", value={"result": _format_num(res), "from": source, "to": target},
                formatted=f"**{_format_num(val)} {source} = {_format_num(res)} {target}**.",
                recomputed_ok=sp.simplify(res * f2 / f1 - val) == 0,
                expression=f"{val} * ({f1}/{f2})",
            )
    m_conv = re.search(
        r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(°?[a-z]+)\s+(?:to|in|into)\s+(°?[a-z]+)",
        low,
    )
    if m_conv:
        val = sp.Rational(m_conv.group(1).replace(",", ""))
        u1, u2 = m_conv.group(2), m_conv.group(3)
        if u1 in _TEMP_ALIASES and u2 in _TEMP_ALIASES:
            t1, t2 = _TEMP_ALIASES[u1], _TEMP_ALIASES[u2]
            res = _convert_temp(val, t1, t2)
            back = _convert_temp(res, t2, t1)
            return ToolOutput(
                ok=True,
                kind="unit_conversion",
                value={"result": _format_num(res), "from": u1, "to": u2},
                formatted=f"**{_format_num(val)}{u1.upper()} = {_format_num(res)}{u2.upper()}**.",
                recomputed_ok=sp.simplify(back - val) == 0,
                expression=f"temp({val}, {t1}->{t2})",
            )
        if u1 in _LINEAR_UNITS and u2 in _LINEAR_UNITS:
            cat1, f1 = _LINEAR_UNITS[u1]
            cat2, f2 = _LINEAR_UNITS[u2]
            if cat1 != cat2:
                return ToolOutput(
                    ok=False,
                    kind="maths_error",
                    value=None,
                    formatted=f"Cannot convert `{u1}` ({cat1}) to `{u2}` ({cat2}) — incompatible dimensions.",
                    recomputed_ok=False,
                    error="incompatible_units",
                )
            res = (val * f1) / f2
            back = (res * f2) / f1
            return ToolOutput(
                ok=True,
                kind="unit_conversion",
                value={"result": _format_num(res), "from": u1, "to": u2},
                formatted=f"**{_format_num(val)} {u1} = {_format_num(res)} {u2}**.",
                recomputed_ok=sp.simplify(back - val) == 0,
                expression=f"{val} * ({f1}/{f2})",
            )

    # 3. Factorial word problem: "6 factorial" or "6!"
    m_fact = re.search(r"\b(\d+)\s*(?:factorial|!)", low)
    if m_fact:
        n = int(m_fact.group(1))
        if n > 200:
            return ToolOutput(
                ok=False, kind="maths_error", value=None,
                formatted="Refusing factorial above 200 to keep computation bounded.",
                recomputed_ok=False, error="factorial_bound",
            )
        res = sp.factorial(n)
        recheck = 1
        for k in range(2, n + 1):
            recheck *= k
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"**{n}! = {res}**.", recomputed_ok=int(res) == recheck,
            expression=f"factorial({n})",
        )

    # 4. Word-problem grammar: average, ratio, perimeter of square, area of rectangle
    m_avg = re.search(r"\baverage\s+of\s+([0-9,.\s]+(?:and\s+[0-9,.]+)?)", low)
    if m_avg:
        nums = [sp.Rational(n.replace(",", "")) for n in re.findall(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?", m_avg.group(1))]
        if nums:
            res = sum(nums, sp.Integer(0)) / len(nums)
            recheck = sp.Rational(sum(float(n) for n in nums)) / len(nums)
            return ToolOutput(
                ok=True, kind="maths", value={"result": _format_num(res)},
                formatted=f"Average = **{_format_num(res)}**.",
                recomputed_ok=abs(float(res) - float(recheck)) < 1e-6,
                expression=f"sum({nums})/{len(nums)}",
            )

    m_ratio = re.search(r"\bratio\s+(?:of\s+)?([+-]?\d+(?:\.\d+)?)\s+to\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_ratio:
        a, b = sp.Rational(m_ratio.group(1)), sp.Rational(m_ratio.group(2))
        if b == 0:
            return ToolOutput(
                ok=False, kind="division_by_zero", value=None,
                formatted="Cannot compute a ratio to **zero** (division by zero is undefined).",
                recomputed_ok=False, error="division_by_zero",
            )
        res = a / b
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Ratio of {_format_num(a)} to {_format_num(b)} = **{_format_num(res)}** ({_format_num(res)}:1).",
            recomputed_ok=sp.simplify(res * b - a) == 0,
            expression=f"{a}/{b}",
        )

    m_sq = re.search(r"\bperimeter of (?:a )?square with side\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_sq:
        s = sp.Rational(m_sq.group(1))
        res = 4 * s
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Perimeter of square (side {_format_num(s)}) = **{_format_num(res)}**.",
            recomputed_ok=sp.simplify(res - (s + s + s + s)) == 0,
            expression=f"4*{s}",
        )

    m_rect = re.search(r"\barea of (?:a )?rectangle\s+([+-]?\d+(?:\.\d+)?)\s+(?:by|x|\*)\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_rect:
        w, h = sp.Rational(m_rect.group(1)), sp.Rational(m_rect.group(2))
        res = w * h
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Area of rectangle ({_format_num(w)} × {_format_num(h)}) = **{_format_num(res)}**.",
            recomputed_ok=sp.simplify(res / h - w) == 0 if h != 0 else True,
            expression=f"{w}*{h}",
        )

    # 5. Equation solving: "solve 2x + 6 = 14"
    eq_source = re.sub(r"^(?:solve|calculate|compute|find)\s+", "", raw, flags=re.IGNORECASE).strip(" ?.!")
    m_eq = re.search(r"([0-9a-zA-Z\s+\-*/().^]+=[0-9a-zA-Z\s+\-*/().^]+)", eq_source)
    if m_eq:
        lhs_s, rhs_s = m_eq.group(1).split("=", 1)
        try:
            lhs = _safe_parse(lhs_s)
            rhs = _safe_parse(rhs_s)
            free = sorted((lhs - rhs).free_symbols, key=lambda s: s.name)
            if not free:
                ok_eq = sp.simplify(lhs - rhs) == 0
                return ToolOutput(
                    ok=True, kind="maths", value={"result": str(ok_eq)},
                    formatted=f"That statement is **{ok_eq}**.", recomputed_ok=True,
                )
            var = free[0]
            sols = sp.solve(sp.Eq(lhs, rhs), var)
            if not sols:
                return ToolOutput(
                    ok=True, kind="maths", value={"solutions": []},
                    formatted="No solution found for that equation.", recomputed_ok=True,
                )
            # Mandatory recomputation: substitute every solution back into lhs - rhs == 0.
            verified = all(sp.simplify((lhs - rhs).subs(var, s)) == 0 for s in sols)
            sol_str = ", ".join(_format_num(s) for s in sols)
            return ToolOutput(
                ok=verified,
                kind="maths",
                value={"variable": var.name, "solutions": [_format_num(s) for s in sols]},
                formatted=f"Solving for `{var.name}`: **{var.name} = {sol_str}**.",
                recomputed_ok=verified,
                expression=f"solve({lhs_s} = {rhs_s}, {var.name})",
            )
        except Exception as exc:
            return ToolOutput(
                ok=False, kind="maths_error", value=None,
                formatted=f"I could not parse that equation safely ({exc}).",
                recomputed_ok=False, error=str(exc),
            )

    # 6. Plain arithmetic / symbolic expression
    expr_candidate = re.sub(r"^(?:calculate|compute|evaluate|what is)\s+", "", low).strip(" ?.!=")
    try:
        expr = _safe_parse(expr_candidate)
        if _is_non_finite(expr):
            return ToolOutput(
                ok=False,
                kind="division_by_zero",
                value=None,
                formatted="Division by zero is undefined — please use a non-zero divisor.",
                recomputed_ok=False,
                expression=expr_candidate,
                error="division_by_zero",
            )
        simplified = sp.simplify(expr)
        if _is_non_finite(simplified):
            return ToolOutput(
                ok=False,
                kind="division_by_zero",
                value=None,
                formatted="Division by zero is undefined — please use a non-zero divisor.",
                recomputed_ok=False,
                expression=expr_candidate,
                error="division_by_zero",
            )
        # Recompute numerically to cross-check exact simplification.
        rechecked = True
        if not simplified.free_symbols:
            rechecked = abs(complex(simplified.evalf()) - complex(expr.evalf())) < 1e-6
        formatted_val = _format_num(simplified)
        shown = _normalise_expression(expr_candidate)
        if shown == expr_candidate:
            shown = expr_candidate
        return ToolOutput(
            ok=rechecked,
            kind="maths",
            value={"result": formatted_val},
            formatted=f"`{shown}` = **{formatted_val}**.",
            recomputed_ok=rechecked,
            expression=shown,
        )
    except ZeroDivisionError:
        return ToolOutput(
            ok=False, kind="division_by_zero", value=None,
            formatted="Division by zero is undefined — please use a non-zero divisor.",
            recomputed_ok=False, expression=expr_candidate, error="division_by_zero",
        )
    except Exception as exc:
        return ToolOutput(
            ok=False, kind="maths_error", value=None,
            formatted="I could not safely evaluate that maths expression, so I am refusing rather than guessing.",
            recomputed_ok=False, expression=expr_candidate, error=str(exc),
        )
