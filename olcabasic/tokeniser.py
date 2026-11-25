"""
Tokeniser for olcaBASIC.

Splits a source line into tokens: keywords, strings, numbers,
identifiers, operators, and punctuation. Handles line continuation
with trailing underscore.
"""

import re
from enum import Enum, auto
from typing import List, Optional


def _finite(text: str, line_number: int) -> None:
    """A number written in the program that is too large to hold."""
    if float(text) in (float("inf"), float("-inf")):
        raise TokeniseError(f"The number {text} is too large for a number "
                            f"(the largest is about 1.8e308)", line_number)


class TokeniseError(Exception):
    """Raised for characters or literals the tokeniser cannot accept."""
    def __init__(self, message: str, line: int = 0):
        self.line = line
        super().__init__(f"Line {line}: {message}" if line else message)


class TokenType(Enum):
    # Literals
    STRING = auto()       # "hello"
    NUMBER = auto()       # 42, 3.14, 1e-7
    IDENTIFIER = auto()   # biomass_input, project$

    # Keywords (matched case-insensitively)
    KEYWORD = auto()

    # Operators and punctuation
    EQUALS = auto()       # =
    COMMA = auto()        # ,
    PLUS = auto()         # +
    MINUS = auto()        # -
    STAR = auto()         # *
    SLASH = auto()        # /
    LPAREN = auto()       # (
    RPAREN = auto()       # )
    PERCENT = auto()      # %
    CARET = auto()        # ^ (power)
    LESS = auto()         # <
    GREATER = auto()      # >
    LESS_EQ = auto()      # <=
    GREATER_EQ = auto()   # >=
    NOT_EQ = auto()       # <> (also != , as in openLCA)
    SEMICOLON = auto()    # ; between the values of a function: MIN(a; b)

    # Special
    NEWLINE = auto()
    EOF = auto()
    COMMENT = auto()      # REM or ' ... (rest of line)


class Token:
    __slots__ = ("type", "value", "line", "col")

    def __init__(self, type: TokenType, value: str,
                 line: int = 0, col: int = 0):
        self.type = type
        self.value = value
        self.line = line
        self.col = col

    def __repr__(self):
        return f"Token({self.type.name}, {self.value!r})"

    def keyword_match(self, *keywords: str) -> bool:
        """Check if this token is a keyword matching any of the given strings."""
        if self.type != TokenType.KEYWORD:
            return False
        upper = self.value.upper()
        return upper in keywords

    def upper(self) -> str:
        """Return the value uppercased."""
        return self.value.upper()


# All olcaBASIC keywords. Order matters for multi-word keywords
# which must be checked before single-word ones during parsing.
KEYWORDS = {
    # Core BASIC
    "REM", "LET", "PRINT", "INPUT", "OUTPUT", "IF", "THEN", "ELSE",
    "END", "FOR", "TO", "STEP", "NEXT", "EACH", "IN",
    "WHILE", "WEND", "SUB", "FUNCTION", "AS", "RETURN",
    "AND", "OR", "NOT", "ON", "ERROR",
    "DATA", "READ", "GOTO", "GOSUB",
    # File operations
    "RUN", "SAVE", "LOAD", "INCLUDE", "NEW",
    "HISTORY", "CLEAR", "EXIT", "QUIT", "HELP",
    "CD", "DIR", "CAT", "UP", "BACK", "CDIR", "PWD", "LS", "MKDIR",
    # LCA entities
    "FLOW", "PROCESS", "BRIDGE", "SYSTEM",
    "CALCULATE", "SENSITIVITY", "SCENARIO", "SCENARIOS",
    "CONTRIBUTION", "MONTECARLO", "INVENTORY",
    # LCA modifiers
    "USING", "ALLOCATE", "LOCATION", "FOLDER",
    "PROVIDER", "DESCRIPTION", "PROPERTY",
    "LINKING", "TARGET", "CATEGORIES", "TOP",
    "BY", "FROM", "VARY", "RUNS", "MAX",
    "TIER", "AGAINST", "WITH", "LIMIT",
    # LCA types
    "PRODUCT", "WASTE", "ELEMENTARY",
    # LCA entity operations
    "FIND", "INSPECT", "LIST", "EXTRACT",
    "VALIDATE", "CHECK", "AUDIT", "EDIT",
    "DELETE", "CONFIRM", "ADD", "UPDATE", "REMOVE", "SET",
    "MAKE", "USE", "SHOW", "LINK", "MOVE", "NAVIGATE",
    "TREE", "CATEGORY", "VALUE", "PEDIGREE", "COMMENT", "NOQUALITY",
    # Output
    "EXPORT", "RESULTS", "DATABASE", "METHODS", "SYSTEMS",
    "PROCESSES", "FLOWS", "PARAMS", "DETAILS", "QUALITY",
    "LINKS", "UNITS", "GLOBAL", "CHEMICAL", "FILTER",
    "DQ", "INFO", "FAMILY",
    # Elementary flow directions
    "AIR", "WATER", "SOIL", "NATURE",
    # Allocation
    "ECONOMIC", "PHYSICAL", "CAUSAL", "NONE",
    "AS_DEFINED",
    # Linking
    "PREFER_DEFAULTS", "ONLY_DEFAULTS",
    # IO
    "CSV", "FORMULA",
    # Connection
    "CONNECT", "PORT", "REFRESH",
    # Output format
    "INPUTS",
}

# Two-word keywords that the tokeniser should recognise as single tokens
# when they appear adjacent. The parser handles these at a higher level
# instead, so we just tokenise each word individually.

# Regex patterns
# A doubled quote inside a string stands for one quote, as in BASIC:
# "Bob""s widget" is Bob"s widget.
_STRING_PAT = re.compile(r'"((?:[^"]|"")*)"')
_NUMBER_PAT = re.compile(
    r'(?<![A-Za-z_])((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)'
)
_IDENT_PAT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\$?')
_WHITESPACE_PAT = re.compile(r'[ \t]+')


def tokenise_line(text: str, line_number: int = 0) -> List[Token]:
    """Tokenise a single line of olcaBASIC source."""
    tokens = []
    pos = 0
    length = len(text)

    # Strip trailing newline/whitespace
    text = text.rstrip()
    length = len(text)

    # Check for line continuation (trailing underscore)
    continuation = False
    if text.endswith(" _") or text.endswith("\t_"):
        text = text[:-1].rstrip()
        length = len(text)
        continuation = True

    depth = 0    # how many brackets are open: ; & && | || only work inside

    while pos < length:
        # Skip whitespace
        m = _WHITESPACE_PAT.match(text, pos)
        if m:
            pos = m.end()
            continue

        # Comment: ' (apostrophe) — rest of line
        if text[pos] == "'":
            tokens.append(Token(TokenType.COMMENT, text[pos:],
                                line_number, pos))
            break

        # String literal
        if text[pos] == '"':
            m = _STRING_PAT.match(text, pos)
            if m:
                tokens.append(Token(TokenType.STRING,
                                    m.group(1).replace('""', '"'),
                                    line_number, pos))
                pos = m.end()
                continue
            else:
                raise TokeniseError(
                    "Unterminated string (missing closing quote)",
                    line_number)

        # Two-character operators
        if pos + 1 < length:
            two = text[pos:pos + 2]
            if two == "<=":
                tokens.append(Token(TokenType.LESS_EQ, two,
                                    line_number, pos))
                pos += 2
                continue
            elif two == ">=":
                tokens.append(Token(TokenType.GREATER_EQ, two,
                                    line_number, pos))
                pos += 2
                continue
            elif two in ("<>", "!="):
                tokens.append(Token(TokenType.NOT_EQ, "<>",
                                    line_number, pos))
                pos += 2
                continue
            elif two == "==":
                tokens.append(Token(TokenType.EQUALS, "=",
                                    line_number, pos))
                pos += 2
                continue
            elif two in ("&&", "||") and depth > 0:
                # openLCA's infix AND and OR, inside brackets
                tokens.append(Token(TokenType.KEYWORD,
                                    "AND" if two == "&&" else "OR",
                                    line_number, pos))
                pos += 2
                continue

        # Single-character operators and punctuation
        ch = text[pos]
        if ch == "=":
            tokens.append(Token(TokenType.EQUALS, ch, line_number, pos))
            pos += 1
            continue
        elif ch == ",":
            tokens.append(Token(TokenType.COMMA, ch, line_number, pos))
            pos += 1
            continue
        elif ch == "+":
            tokens.append(Token(TokenType.PLUS, ch, line_number, pos))
            pos += 1
            continue
        elif ch == "-":
            # Could be negative number or minus operator
            # If previous token is a number/identifier/rparen, it is minus
            # Otherwise it might be a negative number
            if (tokens and tokens[-1].type in
                    (TokenType.NUMBER, TokenType.IDENTIFIER,
                     TokenType.RPAREN)):
                tokens.append(Token(TokenType.MINUS, ch,
                                    line_number, pos))
                pos += 1
                continue
            else:
                # Try negative number
                m = _NUMBER_PAT.match(text, pos + 1)
                # -2 ^ 2 is -(2 ^ 2), as -x ^ 2 is: a minus before a power
                # stays an operator
                if (m and m.start() == pos + 1
                        and not text[m.end():].lstrip().startswith("^")):
                    _finite(m.group(1), line_number)
                    tokens.append(Token(TokenType.NUMBER,
                                        "-" + m.group(1),
                                        line_number, pos))
                    pos = m.end()
                    continue
                else:
                    tokens.append(Token(TokenType.MINUS, ch,
                                        line_number, pos))
                    pos += 1
                    continue
        elif ch == "*":
            tokens.append(Token(TokenType.STAR, ch, line_number, pos))
            pos += 1
            continue
        elif ch == "/":
            tokens.append(Token(TokenType.SLASH, ch, line_number, pos))
            pos += 1
            continue
        elif ch == "(":
            depth += 1
            tokens.append(Token(TokenType.LPAREN, ch, line_number, pos))
            pos += 1
            continue
        elif ch == ")":
            depth = max(depth - 1, 0)
            tokens.append(Token(TokenType.RPAREN, ch, line_number, pos))
            pos += 1
            continue
        elif ch == ";" and depth > 0:
            # inside brackets ; separates values, as in openLCA
            tokens.append(Token(TokenType.SEMICOLON, ch, line_number, pos))
            pos += 1
            continue
        elif ch in "&|" and depth > 0:
            tokens.append(Token(TokenType.KEYWORD,
                                "AND" if ch == "&" else "OR",
                                line_number, pos))
            pos += 1
            continue
        elif ch == "^":
            tokens.append(Token(TokenType.CARET, ch, line_number, pos))
            pos += 1
            continue
        elif ch == "%":
            tokens.append(Token(TokenType.PERCENT, ch, line_number, pos))
            pos += 1
            continue
        elif ch == "<":
            tokens.append(Token(TokenType.LESS, ch, line_number, pos))
            pos += 1
            continue
        elif ch == ">":
            tokens.append(Token(TokenType.GREATER, ch, line_number, pos))
            pos += 1
            continue

        # Number literal
        m = _NUMBER_PAT.match(text, pos)
        if m and m.start() == pos:
            _finite(m.group(1), line_number)
            tokens.append(Token(TokenType.NUMBER, m.group(1),
                                line_number, pos))
            pos = m.end()
            continue

        # Identifier or keyword
        m = _IDENT_PAT.match(text, pos)
        if m:
            word = m.group()
            if word.upper() == "REM":
                # REM — rest of line is a comment
                tokens.append(Token(TokenType.COMMENT, text[pos:],
                                    line_number, pos))
                break
            elif word.upper() in KEYWORDS:
                tokens.append(Token(TokenType.KEYWORD, word,
                                    line_number, pos))
            else:
                tokens.append(Token(TokenType.IDENTIFIER, word,
                                    line_number, pos))
            pos = m.end()
            continue

        # .. for CD navigation
        if ch == "." and pos + 1 < length and text[pos + 1] == ".":
            tokens.append(Token(TokenType.IDENTIFIER, "..",
                                line_number, pos))
            pos += 2
            continue

        # Anything else is an error. Silently skipping characters
        # changes meaning (e.g. 2 & 3, a : b), so refuse instead.
        hints = {
            "&": "use + to join strings; inside brackets & is AND",
            "|": "inside brackets | is OR; elsewhere write OR",
            "!": "!= is <>; elsewhere write NOT",
            ":": "put each statement on its own line",
            ";": "use , to separate PRINT items",
        }
        hint = hints.get(ch)
        raise TokeniseError(
            f"Unexpected character '{ch}'" + (f" ({hint})" if hint else ""),
            line_number)

    tokens.append(Token(TokenType.NEWLINE, "\\n", line_number, pos))
    return tokens, continuation


def tokenise(source: str) -> List[Token]:
    """Tokenise a complete olcaBASIC program."""
    # a file saved with a byte order mark (Windows Notepad) starts with it
    # (and a program pasted together from such files has them inside)
    source = source.replace("\ufeff", "")
    all_tokens = []
    lines = source.split("\n")
    accumulated = ""
    start_line = 0

    for i, line in enumerate(lines):
        if accumulated:
            accumulated += " " + line.strip()
        else:
            accumulated = line
            start_line = i + 1  # 1-based line numbers

        tokens, continuation = tokenise_line(accumulated, start_line)

        if continuation:
            # Drop the trailing underscore and keep accumulating
            accumulated = accumulated.rstrip()[:-1].rstrip()
        else:
            all_tokens.extend(tokens)
            accumulated = ""

    # Handle any remaining accumulated text
    if accumulated:
        tokens, _ = tokenise_line(accumulated, start_line)
        all_tokens.extend(tokens)

    all_tokens.append(Token(TokenType.EOF, "", len(lines), 0))
    return all_tokens
