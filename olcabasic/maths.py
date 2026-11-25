"""
openLCA's maths, so a formula means the same in olcaBASIC and in openLCA.

Every function here has the name, the number of values and the result
that openLCA's formula interpreter gives it (olca-formula 2.0.1, the
version openLCA 2.x uses: org.openlca.expressions.functions). A formula
can be copied between a .baslca file and openLCA's parameter tab in
either direction and gives the same number.

Where openLCA is Java, the Java behaviour is copied: (int) cuts towards
zero, Math.round takes halves up, div rounds both sides to whole numbers
first, and mod keeps the sign of the number divided.
"""

import math
import random as _random


def _num(x):
    if isinstance(x, str):
        raise ValueError("it works on numbers, not text")
    return float(x)


def java_int(x) -> float:
    """Java's (int) cast, as openLCA's int, trunc, frac and ipower use
    it: towards zero, NaN is 0, and the result stops at the limits of a
    32-bit whole number."""
    x = _num(x)
    if math.isnan(x):
        return 0.0
    if x >= 2147483647:
        return 2147483647.0
    if x <= -2147483648:
        return -2147483648.0
    return float(math.trunc(x))


def java_round(x) -> float:
    """Java's Math.round: halves go up, so round(2.5) is 3 and
    round(-2.5) is -2."""
    return float(math.floor(_num(x) + 0.5))


def int_divide(a, b) -> float:
    """openLCA's div: both sides rounded to whole numbers, then divided
    with the remainder dropped (towards zero). 7.4 div 2 is 3."""
    a, b = int(java_round(a)), int(java_round(b))
    if b == 0:
        raise ZeroDivisionError("division by zero")
    q = abs(a) // abs(b)
    return float(q if (a < 0) == (b < 0) else -q)


def modulo(a, b) -> float:
    """openLCA's mod (Java's %): the remainder keeps the sign of a, so
    -7 mod 3 is -1, and 7.5 mod 2 is 1.5."""
    a, b = _num(a), _num(b)
    if b == 0:
        raise ZeroDivisionError("division by zero")
    return math.fmod(a, b)


def _many(f):
    def g(*args):
        if not args:
            return 0.0    # openLCA gives 0 for min(), max(), avg(), sum()
        return f([_num(a) for a in args])
    return g


def _round(x, digits=None):
    """openLCA's round takes one value. ROUND(x; n) is olcaBASIC's own,
    for PRINT, and is refused in a formula."""
    if digits is None:
        return java_round(x)
    scale = 10 ** int(_num(digits))
    return math.floor(_num(x) * scale + 0.5) / scale


def _one(f):
    return lambda x: f(_num(x))


# NAME: (name written to openLCA, fewest values, most values (None: no
# limit), how olcaBASIC works it out)
FUNCTIONS = {
    "ABS": ("abs", 1, 1, _one(abs)),
    "SQR": ("sqr", 1, 1, _one(lambda x: x * x)),
    "SQRT": ("sqrt", 1, 1, _one(math.sqrt)),
    "EXP": ("exp", 1, 1, _one(math.exp)),
    "LN": ("ln", 1, 1, _one(math.log)),
    "LOG": ("log", 1, 1, _one(math.log10)),
    "LG": ("lg", 1, 1, _one(math.log10)),
    "INT": ("int", 1, 1, java_int),
    "TRUNC": ("trunc", 1, 1, java_int),
    "FRAC": ("frac", 1, 1, lambda x: _num(x) - java_int(x)),
    "FLOOR": ("floor", 1, 1, _one(lambda x: float(math.floor(x)))),
    "CEIL": ("ceil", 1, 1, _one(lambda x: float(math.ceil(x)))),
    "ROUND": ("round", 1, 2, _round),
    "MIN": ("min", 0, None, _many(min)),
    "MAX": ("max", 0, None, _many(max)),
    "SUM": ("sum", 0, None, _many(sum)),
    "AVG": ("avg", 0, None, _many(lambda v: sum(v) / len(v))),
    "MEAN": ("mean", 0, None, _many(lambda v: sum(v) / len(v))),
    "POWER": ("power", 2, 2, lambda a, b: math.pow(_num(a), _num(b))),
    "POW": ("pow", 2, 2, lambda a, b: math.pow(_num(a), _num(b))),
    "IPOWER": ("ipower", 2, 2, lambda a, b: math.pow(_num(a), java_int(b))),
    "SIN": ("sin", 1, 1, _one(math.sin)),
    "COS": ("cos", 1, 1, _one(math.cos)),
    "TAN": ("tan", 1, 1, _one(math.tan)),
    "COT": ("cot", 1, 1, _one(lambda x: 1 / math.tan(x))),
    "COTAN": ("cotan", 1, 1, _one(lambda x: 1 / math.tan(x))),
    "ASIN": ("asin", 1, 1, _one(math.asin)),
    "ARCSIN": ("arcsin", 1, 1, _one(math.asin)),
    "ACOS": ("acos", 1, 1, _one(math.acos)),
    "ARCCOS": ("arccos", 1, 1, _one(math.acos)),
    "ATAN": ("atan", 1, 1, _one(math.atan)),
    "ARCTAN": ("arctan", 1, 1, _one(math.atan)),
    "SINH": ("sinh", 1, 1, _one(math.sinh)),
    "COSH": ("cosh", 1, 1, _one(math.cosh)),
    "TANH": ("tanh", 1, 1, _one(math.tanh)),
    "PI": ("pi", 0, 0, lambda: math.pi),
    "E": ("e", 0, 0, lambda: math.e),
    "RANDOM": ("random", 0, 0, _random.random),
    "RAND": ("rand", 0, 0, _random.random),
}

# openLCA's if() and its other names
IF_NAMES = {"IF", "IFF", "IIF"}

# functions whose value is true or false: they only go into the condition
# of IF(...), as in openLCA, where a true/false is not a number
CONDITION_FUNCTIONS = {"AND", "OR", "NOT", "TRUE", "FALSE"}

# constants that can be written without brackets: PI is pi(), E is e()
CONSTANTS = {"PI": math.pi, "E": math.e}

# names openLCA reads as operators or constants, so a variable cannot
# have them
RESERVED = {"PI", "E", "MOD", "DIV"}

# functions whose meaning changed in 0.4.1, with what to write instead
CHANGED = {
    "SQR": "SQR(x) is x squared, as in openLCA (before 0.4.1 it was the "
           "square root). For a square root write SQRT(x).",
    "LOG": "LOG(x) is the base-10 logarithm, as in openLCA (before 0.4.1 "
           "it was the natural logarithm). For the natural logarithm "
           "write LN(x).",
    "INT": "INT(x) cuts towards zero, as in openLCA, so INT(-2.5) is -2 "
           "(before 0.4.1 it rounded down, to -3). To round down write "
           "FLOOR(x).",
}

ALL_NAMES = set(FUNCTIONS) | IF_NAMES | CONDITION_FUNCTIONS
