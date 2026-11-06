"""
Does a number appear in a page's OCR text? Used by rule R11.

A vision model can misread a digit (dev run 34/10-7: gas gravity 0.747 for
a printed 0.767) and no physics rule notices a small change like that. The
page's OCR text is an independent reading of the same print, so a number
that is nowhere in it deserves a second look.

Numbers are compared by their *digit signature*: the significant digits
with the decimal point, sign, leading and trailing zeros removed.

    0.767 -> "767"    .7670 -> "767"    1,450 -> "145"    1450 -> "145"
    1.95e-4 -> "195"  (printed "1.95 x 10-4")             237 -> "237"

That absorbs the formatting differences between a printed number and the
float the extractor returns: trailing zeros, a dropped leading zero,
decimal commas, thousands separators and a "x 10-4" multiplier. It is
deliberately lenient (a dropped decimal point still matches), because R11
should fire only when the digits themselves differ.

The OCR text goes through the same normalization as retrieval
(retrieval.tokenize: lower case, look-alike letters l/i/o -> 1/0 inside
number-like tokens). Three repairs come first, for OCR quirks seen on the
dev pages (34/10-7 pp.10, 12, 20) that retrieval doesn't need:

  - more look-alikes inside a number: S -> 5, Q -> 0, B -> 8
    ("S.72E-03", "Q.0210", ".BI6");
  - a mangled exponent marker: "1.33E&-02", "7.49F-03", "1.84€-04",
    "1.74E~04", and "1.346-04" where the E itself became a 6;
  - a number ending a line with a stray "-" ("1.361-"), which retrieval's
    de-hyphenation would glue to the next line's number.

Then two neighbouring number tokens are also tried joined, because
Tesseract often splits a number at the decimal point ("7. 49") or inserts
a space in a long number. A genuine OCR digit error ("135.8" for a
printed 155.8) is not repaired: R11 then warns about a correct value,
which is why it is a warning and why rule R11 skips pages whose OCR
misses most values (see rules.r11_ocr_cross_check).
"""

from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache

from pvt_agent.retrieval import tokenize

_HAS_DIGIT = re.compile(r"[0-9]")
_EXPONENT = re.compile(r"e[-+]?[0-9]+$")
# A word made of digits, decimal marks and look-alike letters, with at least
# one real digit. Only such words get the extra look-alike mapping, so
# ordinary words ("BUBBLE", "SEPARATOR") are untouched.
_NUMBERISH = re.compile(r"(?<![A-Za-z])[0-9OoIlSQB.,]*[0-9][0-9OoIlSQB.,]*(?![A-Za-z])")
_MORE_LOOKALIKES = str.maketrans({"S": "5", "Q": "0", "B": "8"})
# mantissa, garbled marker (E, &, F, €, ~, or a 6 for the E), sign, 2 digits
_BAD_EXPONENT = re.compile(r"([0-9])\s?(?:[EeF&€]{1,2}|6)\s?[-~]\s?([0-9Oo]{2})(?![0-9])")
_LINE_END_DASH = re.compile(r"([0-9])[-~]\s*\n")


def repair(text: str) -> str:
    """The R11-specific OCR repairs listed in the module docstring."""
    text = _LINE_END_DASH.sub(r"\1\n", text)
    text = _BAD_EXPONENT.sub(r"\1e-\2", text)
    # A letter right before a decimal point, like Q in "Q.0210", stands for
    # a digit; _NUMBERISH needs a real digit, which ".0210" provides.
    return _NUMBERISH.sub(lambda m: m.group(0).translate(_MORE_LOOKALIKES), text)


def signature(digits: str) -> str:
    """Significant digits of a digit string: no leading or trailing zeros.
    Zero itself is "0"."""
    sig = digits.strip("0")
    return sig or ("0" if digits else "")


def value_signature(x: float) -> str:
    """Digit signature of a number, e.g. 0.000195 -> "195", 1450.0 -> "145"."""
    # Decimal(repr(x)) keeps the shortest exact decimal form of the float,
    # so 0.1 is "0.1", not 0.1000000000000000055...
    text = format(Decimal(repr(abs(x))), "f")
    return signature(re.sub(r"[^0-9]", "", text))


def token_signature(token: str) -> str:
    """Digit signature of one OCR number token ("4.9797e-03" -> "49797")."""
    token = _EXPONENT.sub("", token)
    return signature(re.sub(r"[^0-9]", "", token))


@lru_cache(maxsize=256)
def page_signatures(text: str) -> frozenset[str]:
    """Digit signatures of every number token on a page, and of each pair of
    neighbouring number tokens joined (OCR splits numbers at spaces)."""
    numbers = [t for t in tokenize(repair(text)) if _HAS_DIGIT.search(t)]
    numbers = [t for t in numbers if re.fullmatch(r"[0-9.,e+-]+", t)]
    sigs = {token_signature(t) for t in numbers}
    sigs |= {token_signature(a + b) for a, b in zip(numbers, numbers[1:])}
    sigs.discard("")
    return frozenset(sigs)


def appears_in(x: float, text: str) -> bool:
    """True if the number x is printed somewhere in the OCR text (see module
    docstring for what counts as the same number)."""
    return value_signature(x) in page_signatures(text)
