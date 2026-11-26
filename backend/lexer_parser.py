"""Lexer and recursive-descent parser for the LogoCut intuitive video editing DSL."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple


class SyntaxParseError(Exception):
    """Raised when LogoCut source contains invalid syntax."""

    def __init__(self, message: str, line: int = 1, col: int = 1):
        super().__init__(f"第 {line} 行第 {col} 列: {message}")
        self.message = message
        self.line = line
        self.col = col


@dataclass(frozen=True)
class Token:
    kind: str
    value: Any
    line: int
    col: int
    end_col: int = 0


COMMAND_KEYWORDS = {
    # Project & media setup
    "PROJECT", "BPM", "FOLDER", "MEDIA", "IMPORT", "STYLE", "PRESET", "SEQ",
    # Timeline primary spine & cuts
    "CLIP", "HOLD", "GAP", "OMIT", "TRIM", "CUT_RANGE", "DELETE", "DISCARD", "KEEP",
    # Markers & time cursor navigation
    "MARK", "GOTO", "BACK", "FWD", "SAVE", "RESET",
    # Transitions & J/L-Cuts
    "FADE", "TRANSITION", "DIP_BLACK", "DIP_WHITE", "WIPE", "SLIDE", "ZOOM_IN", "JCUT", "LCUT",
    # Tracks, layers & B-Roll
    "TRACK", "TRACK_AUDIO", "TRACK_VIDEO", "TRACK_SUB", "ADJUST",
    "FROM", "TO", "BROLL", "VIDEO", "PIC", "AUDIO", "SFX", "BGM",
    # Subtitles & titles
    "SUB", "TEXT",
    # Audio & volume
    "VOL", "VOL_CURVE", "MUTE", "SOLO", "NORMALIZE", "DUCK", "DUCK_BY", "DENOISE", "EQ", "REVERB", "PAN",
    # PR-grade effects & escape hatches
    "COLOR", "LUT", "CHROMAKEY", "LUMAKEY", "MASK", "EFFECT", "LETTERBOX", "BLEND",
    "SPEED", "FIT", "REVERSE", "KENBURNS", "MOSAIC", "BG_BLUR", "USE_PRESET", "FFMPEG_VF", "FFMPEG_AF",
    # Control flow
    "VAR", "LET", "REPEAT", "IF", "ELIF", "ELSE", "FUNC", "RETURN", "END", "DONE",
}

BLOCK_END_KEYWORDS = {"DONE", "END"}

# Commands that always open a block ({ ... } or ... END/DONE)
STRICT_BLOCK_COMMANDS = {"SAVE", "SEQ", "STYLE", "PRESET", "TRACK", "ADJUST", "FROM"}

# Commands that optionally accept a trailing { ... } block on the same/next line
OPTIONAL_BRACE_BLOCK_COMMANDS = {
    "CLIP", "HOLD", "GAP", "AUDIO", "VIDEO", "BROLL", "PIC", "SFX", "BGM", "DELETE", "DISCARD", "KEEP",
}

_RES_RE = re.compile(r"(\d+)[xX](\d+)(?![A-Za-z0-9_])")
_TIMECODE_RE = re.compile(r"(\d+):(\d{2})(?::(\d{2}))?(?:\.(\d+))?(?![A-Za-z0-9_:])")
_RATIO_RE = re.compile(r"(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)(?![A-Za-z0-9_:])")
_UNIT_SUFFIX_RE = re.compile(r"(bar|lufs|fps|ms|db|px|s|b|f|x|%)", re.IGNORECASE)


def _parse_timecode_seconds(m: re.Match[str]) -> Tuple[float, str]:
    g1, g2, g3, frac = m.groups()
    frac_val = float(f"0.{frac}") if frac else 0.0
    if g3 is not None:
        sec = int(g1) * 3600 + int(g2) * 60 + int(g3) + frac_val
    else:
        sec = int(g1) * 60 + int(g2) + frac_val
    return sec, m.group(0)


def tokenize(source: str) -> List[Token]:
    tokens: List[Token] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    while i < n:
        ch = source[i]

        if ch in (" ", "\t", "\r"):
            i += 1
            col += 1
            continue

        if ch == "\n":
            if not tokens or tokens[-1].kind != "NEWLINE":
                tokens.append(Token("NEWLINE", "\n", line, col, col + 1))
            i += 1
            line += 1
            col = 1
            continue

        # Line comments: //, #, ;
        if ch == "#" or ch == ";" or (ch == "/" and i + 1 < n and source[i + 1] == "/"):
            while i < n and source[i] != "\n":
                i += 1
            continue

        # Block comments: /* ... */
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            i += 2
            col += 2
            closed = False
            while i < n:
                if source[i] == "\n":
                    line += 1
                    col = 1
                    i += 1
                elif source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    i += 2
                    col += 2
                    closed = True
                    break
                else:
                    i += 1
                    col += 1
            if not closed:
                raise SyntaxParseError("块注释 /* ... */ 未闭合", start_line, start_col)
            continue

        # String literal
        if ch in ('"', "'"):
            quote = ch
            start_col = col
            i += 1
            col += 1
            buf: List[str] = []
            closed = False
            while i < n:
                c = source[i]
                if c == "\n":
                    raise SyntaxParseError("字符串字面量未闭合", line, start_col)
                if c == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    esc = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}.get(nxt, nxt)
                    buf.append(esc)
                    i += 2
                    col += 2
                    continue
                if c == quote:
                    i += 1
                    col += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
                col += 1
            if not closed:
                raise SyntaxParseError("字符串字面量未闭合", line, start_col)
            tokens.append(Token("STRING", "".join(buf), line, start_col, col))
            continue

        # Numbers, Resolutions (1920x1080), Timecodes (0:05.2), Ratios (16:9 / 2.35:1), Units (3.5s / 2b / -6dB)
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            m_res = _RES_RE.match(source, i)
            if m_res:
                w, h = int(m_res.group(1)), int(m_res.group(2))
                ln = m_res.end() - i
                tokens.append(Token("RES", (w, h, m_res.group(0)), line, col, col + ln))
                i += ln
                col += ln
                continue

            m_tc = _TIMECODE_RE.match(source, i)
            if m_tc:
                sec, raw = _parse_timecode_seconds(m_tc)
                ln = m_tc.end() - i
                tokens.append(Token("TIMECODE", (sec, raw), line, col, col + ln))
                i += ln
                col += ln
                continue

            m_rat = _RATIO_RE.match(source, i)
            if m_rat:
                rw, rh = float(m_rat.group(1)), float(m_rat.group(2))
                ln = m_rat.end() - i
                tokens.append(Token("RATIO", (rw, rh, m_rat.group(0)), line, col, col + ln))
                i += ln
                col += ln
                continue

            start = i
            start_col = col
            has_dot = ch == "."
            i += 1
            col += 1
            while i < n:
                cur_c = source[i]
                if cur_c.isdigit():
                    i += 1
                    col += 1
                elif cur_c == "." and not has_dot and not (i + 1 < n and source[i + 1] == "."):
                    has_dot = True
                    i += 1
                    col += 1
                else:
                    break
            if i < n and source[i] in ("e", "E"):
                j = i + 1
                if j < n and source[j] in ("+", "-"):
                    j += 1
                if j < n and source[j].isdigit():
                    i = j
                    while i < n and source[i].isdigit():
                        i += 1
                    col = start_col + (i - start)

            num_str = source[start:i]
            val: float | int = float(num_str) if ("." in num_str or "e" in num_str.lower()) else int(num_str)

            m_unit = _UNIT_SUFFIX_RE.match(source, i)
            if m_unit:
                u = m_unit.group(1).lower()
                end_pos = m_unit.end()
                boundary_ok = u == "%" or end_pos >= n or not (source[end_pos].isalnum() or source[end_pos] == "_")
                if boundary_ok:
                    ulen = end_pos - i
                    i = end_pos
                    col += ulen
                    tokens.append(Token("UNIT", (float(val), u), line, start_col, col))
                    continue

            tokens.append(Token("NUMBER", val, line, start_col, col))
            continue

        # Identifiers & keywords (ASCII + Unicode variable/anchor names)
        if ch.isalpha() or ch == "_":
            start = i
            start_col = col
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
                col += 1
            word = source[start:i]
            upper = word.upper()
            if upper in ("AND", "OR", "NOT"):
                tokens.append(Token("OP", upper, line, start_col, col))
            elif upper == "TRUE":
                tokens.append(Token("NUMBER", 1, line, start_col, col))
            elif upper == "FALSE":
                tokens.append(Token("NUMBER", 0, line, start_col, col))
            else:
                tokens.append(Token("IDENT", word, line, start_col, col))
            continue

        # Multi-char operators: .., ->, ==, !=, <=, >=, &&, ||, **
        two = source[i:i + 2]
        if two == "..":
            tokens.append(Token("DOTDOT", "..", line, col, col + 2))
            i += 2
            col += 2
            continue
        if two == "->":
            tokens.append(Token("ARROW", "->", line, col, col + 2))
            i += 2
            col += 2
            continue
        if two in ("==", "!=", "<=", ">=", "&&", "||", "**"):
            op_val = "AND" if two == "&&" else ("OR" if two == "||" else two)
            tokens.append(Token("OP", op_val, line, col, col + 2))
            i += 2
            col += 2
            continue

        if ch == ".":
            tokens.append(Token("DOT", ".", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "=":
            tokens.append(Token("EQ", "=", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch in "+-*/%^<>!":
            op_val = "NOT" if ch == "!" else ch
            tokens.append(Token("OP", op_val, line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "(":
            tokens.append(Token("LPAREN", "(", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == ")":
            tokens.append(Token("RPAREN", ")", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "{":
            tokens.append(Token("LBRACE", "{", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "}":
            tokens.append(Token("RBRACE", "}", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "[":
            tokens.append(Token("LBRACKET", "[", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "]":
            tokens.append(Token("RBRACKET", "]", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == ",":
            tokens.append(Token("COMMA", ",", line, col, col + 1))
            i += 1
            col += 1
            continue

        raise SyntaxParseError(f"无法识别的字符 '{ch}'", line, col)

    tokens.append(Token("EOF", None, line, col, col))
    return tokens


# ---------------- AST Nodes ----------------

@dataclass
class Expr:
    line: int


@dataclass
class LiteralExpr(Expr):
    value: Any


@dataclass
class UnitExpr(Expr):
    value: float
    unit: str


@dataclass
class TimecodeExpr(Expr):
    seconds: float
    raw: str


@dataclass
class RatioExpr(Expr):
    w: float
    h: float
    raw: str


@dataclass
class ResExpr(Expr):
    w: int
    h: int
    raw: str


@dataclass
class VarExpr(Expr):
    name: str


@dataclass
class UnaryExpr(Expr):
    op: str
    operand: Expr


@dataclass
class BinaryExpr(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass
class SpanPlusExpr(Expr):
    start: Expr
    dur: Expr


@dataclass
class RangeExpr(Expr):
    start: Optional[Expr]
    end: Optional[Expr]


@dataclass
class TweenExpr(Expr):
    points: List[Expr]


@dataclass
class CallExpr(Expr):
    name: str
    args: List[Expr]
    kwargs: List[Tuple[str, Expr]] = field(default_factory=list)


@dataclass
class IndexExpr(Expr):
    target: Expr
    index: Expr


@dataclass
class MemberExpr(Expr):
    target: Expr
    member: str


@dataclass
class ListExpr(Expr):
    items: List[Expr]


@dataclass
class Stmt:
    line: int


@dataclass
class VarDeclStmt(Stmt):
    name: str
    expr: Expr
    is_declaration: bool = True


@dataclass
class RepeatStmt(Stmt):
    target: Expr
    body: List[Stmt]
    index_var: Optional[str] = None
    extra_index_var: Optional[str] = None
    end_line: int = 0


@dataclass
class IfStmt(Stmt):
    branches: List[Tuple[Optional[Expr], List[Stmt]]]
    end_line: int = 0


@dataclass
class FuncDefStmt(Stmt):
    name: str
    params: List[Tuple[str, Optional[Expr]]]
    body: List[Stmt]
    end_line: int = 0


@dataclass
class ReturnStmt(Stmt):
    expr: Optional[Expr]


@dataclass
class BlockCmdStmt(Stmt):
    name: str
    args: List[Any]
    kwargs: List[Tuple[str, Any]]
    body: List[Stmt]
    end_line: int = 0


@dataclass
class CmdStmt(Stmt):
    name: str
    args: List[Any]
    kwargs: List[Tuple[str, Any]]


@dataclass
class SymbolicArg:
    """Symbolic keyword/modifier argument such as ALL, START, END, SILENCE, MUTE."""
    symbol: str
    line: int


_RANGE_STOP_WORDS = COMMAND_KEYWORDS | BLOCK_END_KEYWORDS | {
    "AT", "FIT", "TRIM", "SPEED", "MUTE", "SOLO", "DUCK", "NORMALIZE",
    "DENOISE", "REVERSE", "KENBURNS", "LOOP", "SILENCE", "TO", "AS",
}

_INLINE_CLAUSE_FLAGS = {
    "ALL", "MUTE", "SOLO", "DUCK", "NORMALIZE", "DENOISE", "REVERSE",
    "KENBURNS", "LOOP", "SILENCE", "START", "MID", "END", "CENTER",
}


class Parser:
    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0

    def cur(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return self.tokens[-1]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def skip_newlines(self) -> None:
        while self.cur().kind == "NEWLINE":
            self.advance()

    def expect(self, kind: str, msg: str) -> Token:
        tok = self.cur()
        if tok.kind != kind:
            raise SyntaxParseError(f"{msg}（当前遇到 '{tok.value}'）", tok.line, tok.col)
        return self.advance()

    def parse_program(self) -> List[Stmt]:
        stmts = self._parse_block_until(stop_keywords=set(), stop_brace=False)
        self.skip_newlines()
        if self.cur().kind != "EOF":
            tok = self.cur()
            raise SyntaxParseError(f"意外的结束标记 '{tok.value}'", tok.line, tok.col)
        return stmts

    def _parse_block_until(self, stop_keywords: set[str], stop_brace: bool) -> List[Stmt]:
        stmts: List[Stmt] = []
        while True:
            self.skip_newlines()
            tok = self.cur()
            if tok.kind == "EOF":
                if stop_keywords or stop_brace:
                    expected = "}" if stop_brace else "/".join(sorted(stop_keywords))
                    raise SyntaxParseError(f"代码块缺少结束标记 '{expected}'", tok.line, tok.col)
                break
            if stop_brace and tok.kind == "RBRACE":
                break
            if tok.kind == "IDENT" and tok.value.upper() in stop_keywords:
                break
            stmts.append(self.parse_stmt())
        return stmts

    def parse_stmt(self) -> Stmt:
        self.skip_newlines()
        tok = self.cur()

        if tok.kind != "IDENT":
            raise SyntaxParseError(f"期望剪辑指令或语句，实际遇到 '{tok.value}'", tok.line, tok.col)

        upper = tok.value.upper()

        if upper in ("VAR", "LET"):
            return self._parse_var_decl()
        if upper == "REPEAT":
            return self._parse_repeat()
        if upper == "IF":
            return self._parse_if()
        if upper == "FUNC":
            return self._parse_func_def()
        if upper == "RETURN":
            line = tok.line
            self.advance()
            expr = None
            if self.cur().kind not in ("NEWLINE", "EOF", "RBRACE") and not (
                self.cur().kind == "IDENT" and self.cur().value.upper() in BLOCK_END_KEYWORDS
            ):
                expr = self.parse_expr()
            return ReturnStmt(line=line, expr=expr)

        # Standalone assignment: name = expr
        if self.peek().kind == "EQ":
            name_tok = self.advance()
            self.advance()
            expr = self.parse_expr()
            return VarDeclStmt(line=name_tok.line, name=name_tok.value, expr=expr, is_declaration=False)

        if upper in STRICT_BLOCK_COMMANDS:
            return self._parse_strict_block_cmd()

        if upper in OPTIONAL_BRACE_BLOCK_COMMANDS:
            return self._parse_optional_block_cmd()

        return self._parse_command_or_call()

    def _parse_var_decl(self) -> VarDeclStmt:
        kw = self.advance()
        name_tok = self.expect("IDENT", "变量声明缺少变量名")
        self.expect("EQ", f"变量 '{name_tok.value}' 赋值缺少 '='")
        expr = self.parse_expr()
        return VarDeclStmt(line=kw.line, name=name_tok.value, expr=expr, is_declaration=True)

    def _parse_block_header_and_body(self, stop_keywords: set[str]) -> Tuple[List[Stmt], int]:
        if self.cur().kind == "LBRACE":
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", "缺少闭合 '}'")
            return body, end_tok.line
        self.skip_newlines()
        if self.cur().kind == "LBRACE":
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", "缺少闭合 '}'")
            return body, end_tok.line
        body = self._parse_block_until(stop_keywords, stop_brace=False)
        end_tok = self.cur()
        if end_tok.kind != "IDENT" or end_tok.value.upper() not in stop_keywords:
            raise SyntaxParseError(
                f"缺少闭合关键字 {'/'.join(sorted(stop_keywords))}",
                end_tok.line,
                end_tok.col,
            )
        self.advance()
        return body, end_tok.line

    def _parse_repeat(self) -> RepeatStmt:
        kw = self.advance()
        target_expr = self.parse_expr(space_sep=True)
        index_var: Optional[str] = None
        extra_index_var: Optional[str] = None
        if self.cur().kind == "IDENT" and self.cur().value.upper() == "AS":
            self.advance()
            idx_tok = self.expect("IDENT", "REPEAT ... AS 后缺少循环变量名")
            index_var = idx_tok.value
            if self.cur().kind == "COMMA":
                self.advance()
                idx2_tok = self.expect("IDENT", "REPEAT ... AS x, i 缺少第二个索引变量名")
                extra_index_var = idx2_tok.value
        body, end_line = self._parse_block_header_and_body({"END", "DONE"})
        return RepeatStmt(
            line=kw.line,
            target=target_expr,
            body=body,
            index_var=index_var,
            extra_index_var=extra_index_var,
            end_line=end_line,
        )

    def _parse_if(self) -> IfStmt:
        kw = self.advance()
        branches: List[Tuple[Optional[Expr], List[Stmt]]] = []
        cond = self.parse_expr()
        stop_kws = {"ELIF", "ELSE", "END", "DONE"}
        use_brace = self.cur().kind == "LBRACE"
        if use_brace:
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", "IF 代码块缺少 '}'")
            end_line = end_tok.line
        else:
            self.skip_newlines()
            body = self._parse_block_until(stop_kws, stop_brace=False)
            end_line = kw.line
        branches.append((cond, body))

        while True:
            self.skip_newlines()
            tok = self.cur()
            if tok.kind == "IDENT" and tok.value.upper() == "ELIF":
                self.advance()
                elif_cond = self.parse_expr()
                if self.cur().kind == "LBRACE":
                    self.advance()
                    elif_body = self._parse_block_until(set(), stop_brace=True)
                    end_tok = self.expect("RBRACE", "ELIF 代码块缺少 '}'")
                    end_line = end_tok.line
                else:
                    self.skip_newlines()
                    elif_body = self._parse_block_until(stop_kws, stop_brace=False)
                branches.append((elif_cond, elif_body))
                continue
            if tok.kind == "IDENT" and tok.value.upper() == "ELSE":
                self.advance()
                if self.cur().kind == "LBRACE":
                    self.advance()
                    else_body = self._parse_block_until(set(), stop_brace=True)
                    end_tok = self.expect("RBRACE", "ELSE 代码块缺少 '}'")
                    end_line = end_tok.line
                else:
                    self.skip_newlines()
                    else_body = self._parse_block_until({"END", "DONE"}, stop_brace=False)
                branches.append((None, else_body))
                if not use_brace:
                    end_tok = self.cur()
                    if end_tok.kind == "IDENT" and end_tok.value.upper() in ("END", "DONE"):
                        end_line = end_tok.line
                        self.advance()
                    else:
                        raise SyntaxParseError("IF 语句缺少 END", end_tok.line, end_tok.col)
                break
            if not use_brace:
                if tok.kind == "IDENT" and tok.value.upper() in ("END", "DONE"):
                    end_line = tok.line
                    self.advance()
                else:
                    raise SyntaxParseError("IF 语句缺少 END", tok.line, tok.col)
            break

        return IfStmt(line=kw.line, branches=branches, end_line=end_line)

    def _parse_func_def(self) -> FuncDefStmt:
        kw = self.advance()
        name_tok = self.expect("IDENT", "FUNC 定义缺少函数名")
        params: List[Tuple[str, Optional[Expr]]] = []
        if self.cur().kind == "LPAREN":
            self.advance()
            while self.cur().kind != "RPAREN":
                p = self.expect("IDENT", "FUNC 参数列表必须为变量名")
                default_expr: Optional[Expr] = None
                if self.cur().kind == "EQ":
                    self.advance()
                    default_expr = self.parse_expr()
                params.append((p.value, default_expr))
                if self.cur().kind == "COMMA":
                    self.advance()
                else:
                    break
            self.expect("RPAREN", "FUNC 参数列表缺少 ')'")
        else:
            while self.cur().kind == "IDENT" and self.cur().value.upper() not in ("END", "DONE"):
                if self.cur().line != kw.line:
                    break
                p = self.advance()
                default_expr = None
                if self.cur().kind == "EQ":
                    self.advance()
                    default_expr = self.parse_expr(space_sep=True)
                params.append((p.value, default_expr))
        body, end_line = self._parse_block_header_and_body({"END", "DONE"})
        return FuncDefStmt(line=kw.line, name=name_tok.value, params=params, body=body, end_line=end_line)

    def _parse_from_to_header(self, cmd_upper: str, max_line: int) -> Tuple[List[Any], List[Tuple[str, Any]]]:
        args: List[Any] = []
        kwargs: List[Tuple[str, Any]] = []
        start_expr = self.parse_expr(space_sep=True)
        args.append(start_expr)
        if self.cur().kind == "IDENT" and self.cur().value.upper() == "TO":
            self.advance()
            end_expr = self.parse_expr(space_sep=True)
            args.append(end_expr)
        more_args, more_kwargs = self._parse_cmd_args(cmd_upper, max_line=max_line, cmd_end_col=-1)
        args.extend(more_args)
        kwargs.extend(more_kwargs)
        return args, kwargs

    def _parse_strict_block_cmd(self) -> BlockCmdStmt:
        kw = self.advance()
        upper = kw.value.upper()
        if upper == "FROM":
            args, kwargs = self._parse_from_to_header(upper, kw.line)
        elif upper == "ADJUST" and self.cur().kind == "IDENT" and self.cur().value.upper() == "FROM":
            self.advance()
            args, kwargs = self._parse_from_to_header(upper, kw.line)
        else:
            args, kwargs = self._parse_cmd_args(upper, max_line=kw.line, cmd_end_col=kw.end_col)

        body, end_line = self._parse_block_header_and_body({"END", "DONE"})
        return BlockCmdStmt(line=kw.line, name=upper, args=args, kwargs=kwargs, body=body, end_line=end_line)

    def _parse_optional_block_cmd(self) -> Stmt:
        kw = self.advance()
        upper = kw.value.upper()
        if upper in ("DELETE", "DISCARD", "KEEP"):
            if self.cur().kind == "IDENT" and self.cur().value.upper() == "FROM":
                self.advance()
            args, kwargs = self._parse_from_to_header(upper, kw.line)
        else:
            args, kwargs = self._parse_cmd_args(upper, max_line=kw.line, cmd_end_col=kw.end_col)

        # Look for optional { ... } block on same line or immediately after newlines
        if self.cur().kind == "LBRACE":
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", f"{upper} 代码块缺少 '}}'")
            return BlockCmdStmt(line=kw.line, name=upper, args=args, kwargs=kwargs, body=body, end_line=end_tok.line)

        # Peek across newlines to support Allman-style brace `{`
        save_pos = self.pos
        self.skip_newlines()
        if self.cur().kind == "LBRACE":
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", f"{upper} 代码块缺少 '}}'")
            return BlockCmdStmt(line=kw.line, name=upper, args=args, kwargs=kwargs, body=body, end_line=end_tok.line)
        self.pos = save_pos

        return CmdStmt(line=kw.line, name=upper, args=args, kwargs=kwargs)

    def _parse_command_or_call(self) -> CmdStmt:
        cmd_tok = self.advance()
        upper = cmd_tok.value.upper()
        cmd_name = upper if upper in COMMAND_KEYWORDS else cmd_tok.value
        args, kwargs = self._parse_cmd_args(upper, max_line=cmd_tok.line, cmd_end_col=cmd_tok.end_col)
        return CmdStmt(line=cmd_tok.line, name=cmd_name, args=args, kwargs=kwargs)

    def _parse_at_clause(self, max_line: int) -> List[Any]:
        """Parse `AT +3s -0.2s`, `AT 0s..4s`, `AT START +0.5s`, or `AT END -0.5s`."""
        items: List[Any] = []
        while True:
            tok = self.cur()
            if tok.kind in ("NEWLINE", "EOF", "LBRACE", "RBRACE", "COMMA"):
                break
            if tok.line != max_line:
                break
            if tok.kind == "IDENT":
                u = tok.value.upper()
                if self.peek().kind == "EQ":
                    break
                if u in ("START", "MID", "END"):
                    self.advance()
                    items.append(SymbolicArg(u, tok.line))
                    continue
                if u in _RANGE_STOP_WORDS:
                    break
            items.append(self.parse_expr(space_sep=True))
        return items

    def _parse_cmd_args(
        self, cmd_upper: str, max_line: int, cmd_end_col: int = -1
    ) -> Tuple[List[Any], List[Tuple[str, Any]]]:
        args: List[Any] = []
        kwargs: List[Tuple[str, Any]] = []

        # Parenthesized call style ONLY when '(' attaches directly to command/function name
        if self.cur().kind == "LPAREN" and self.cur().col == cmd_end_col:
            self.advance()
            while self.cur().kind != "RPAREN":
                if self.cur().kind == "EOF":
                    raise SyntaxParseError(f"'{cmd_upper}(...)' 缺少右括号 ')'", self.cur().line, self.cur().col)
                if self.cur().kind == "IDENT" and self.peek().kind == "EQ":
                    k = self.advance().value.lower()
                    self.advance()
                    kwargs.append((k, self.parse_expr(space_sep=False)))
                else:
                    args.append(self.parse_expr(space_sep=False))
                if self.cur().kind == "COMMA":
                    self.advance()
                else:
                    break
            self.expect("RPAREN", f"'{cmd_upper}' 调用缺少 ')'")
            return args, kwargs

        # Space-separated command style on current line
        while True:
            tok = self.cur()
            if tok.kind in ("NEWLINE", "EOF", "LBRACE", "RBRACE"):
                break
            if tok.line != max_line:
                break

            if tok.kind == "IDENT":
                u = tok.value.upper()
                if u in BLOCK_END_KEYWORDS:
                    break

                # key=val kwarg
                if self.peek().kind == "EQ":
                    k = self.advance().value.lower()
                    self.advance()
                    kwargs.append((k, self.parse_expr(space_sep=False)))
                    if self.cur().kind == "COMMA":
                        self.advance()
                    continue

                # AT clause (`AT +3s -0.2s` / `AT 0s..4s` / `AT END -0.5s`)
                if u == "AT":
                    if self.peek().kind == "LPAREN":
                        call_node = self.parse_expr(space_sep=False)
                        kwargs.append(("at_pos", call_node))
                    else:
                        self.advance()
                        at_items = self._parse_at_clause(max_line)
                        kwargs.append(("at", at_items))
                    if self.cur().kind == "COMMA":
                        self.advance()
                    continue

                # Inline sub-clauses (`FIT 3s`, `SPEED 2x`, `FIRST 4s`, `LAST 2s`, `TRIM start=..`)
                if u == "FIT":
                    self.advance()
                    kwargs.append(("fit", self.parse_expr(space_sep=True)))
                    continue
                if u == "SPEED":
                    self.advance()
                    kwargs.append(("speed", self.parse_expr(space_sep=True)))
                    continue
                if u in ("FIRST", "LAST"):
                    self.advance()
                    kwargs.append((u.lower(), self.parse_expr(space_sep=True)))
                    continue
                if u == "TRIM" and cmd_upper != "TRIM":
                    self.advance()
                    # consume key=val args or 1-2 numbers right after TRIM
                    trim_vals: List[Any] = []
                    while self.cur().line == max_line and self.cur().kind not in ("NEWLINE", "EOF", "LBRACE", "RBRACE"):
                        t2 = self.cur()
                        if t2.kind == "IDENT" and self.peek().kind == "EQ":
                            tk = self.advance().value.lower()
                            self.advance()
                            kwargs.append((f"trim_{tk}", self.parse_expr(space_sep=False)))
                        elif t2.kind == "IDENT" and t2.value.upper() in _RANGE_STOP_WORDS:
                            break
                        else:
                            trim_vals.append(self.parse_expr(space_sep=True))
                            if len(trim_vals) >= 2:
                                break
                    if trim_vals:
                        kwargs.append(("trim", trim_vals))
                    continue

                # Symbolic flags like ALL, MUTE, SOLO, DUCK, REVERSE, SILENCE, NORMALIZE, DENOISE, KENBURNS, LOOP
                if u in _INLINE_CLAUSE_FLAGS:
                    self.advance()
                    args.append(SymbolicArg(u, tok.line))
                    if u == "SILENCE" and self.cur().kind == "OP" and self.cur().value in (">", ">="):
                        self.advance()
                        kwargs.append(("silence_gt", self.parse_expr(space_sep=True)))
                    if self.cur().kind == "COMMA":
                        self.advance()
                    continue

                # Color / direction flags on specific commands
                if cmd_upper in ("WIPE", "SLIDE") and u in ("LEFT", "RIGHT", "UP", "DOWN"):
                    self.advance()
                    args.append(SymbolicArg(u, tok.line))
                    continue

                # Stop only at block terminators (END/DONE); variables may share names with commands (e.g., broll, video)

            args.append(self.parse_expr(space_sep=True))
            if self.cur().kind == "COMMA":
                self.advance()

        return args, kwargs

    # ---------------- Expressions ----------------

    def parse_expr(self, space_sep: bool = False) -> Expr:
        return self._parse_tween(space_sep=space_sep)

    def _parse_tween(self, space_sep: bool = False) -> Expr:
        first = self._parse_range(space_sep=space_sep)
        if self.cur().kind != "ARROW":
            return first
        points = [first]
        while self.cur().kind == "ARROW":
            self.advance()
            points.append(self._parse_range(space_sep=space_sep))
        return TweenExpr(line=first.line, points=points)

    def _can_parse_range_end(self) -> bool:
        tok = self.cur()
        if tok.kind in ("NEWLINE", "EOF", "LBRACE", "RBRACE", "COMMA", "RPAREN", "RBRACKET", "ARROW"):
            return False
        if tok.kind == "IDENT":
            u = tok.value.upper()
            if self.peek().kind == "EQ":
                return False
            if u in _RANGE_STOP_WORDS:
                return False
        return True

    def _parse_range(self, space_sep: bool = False) -> Expr:
        if self.cur().kind == "DOTDOT":
            tok = self.advance()
            end_expr = self._parse_or(space_sep=space_sep) if self._can_parse_range_end() else None
            return RangeExpr(line=tok.line, start=None, end=end_expr)

        left = self._parse_or(space_sep=space_sep)
        if self.cur().kind == "DOTDOT":
            self.advance()
            end_expr = self._parse_or(space_sep=space_sep) if self._can_parse_range_end() else None
            return RangeExpr(line=left.line, start=left, end=end_expr)
        return left

    def _parse_or(self, space_sep: bool = False) -> Expr:
        expr = self._parse_and(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value == "OR":
            op = self.advance()
            right = self._parse_and(space_sep=space_sep)
            expr = BinaryExpr(op.line, "OR", expr, right)
        return expr

    def _parse_and(self, space_sep: bool = False) -> Expr:
        expr = self._parse_equality(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value == "AND":
            op = self.advance()
            right = self._parse_equality(space_sep=space_sep)
            expr = BinaryExpr(op.line, "AND", expr, right)
        return expr

    def _parse_equality(self, space_sep: bool = False) -> Expr:
        expr = self._parse_comparison(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value in ("==", "!="):
            op = self.advance()
            right = self._parse_comparison(space_sep=space_sep)
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_comparison(self, space_sep: bool = False) -> Expr:
        expr = self._parse_term(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value in ("<", ">", "<=", ">="):
            op = self.advance()
            right = self._parse_term(space_sep=space_sep)
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_term(self, space_sep: bool = False) -> Expr:
        expr = self._parse_factor()
        while self.cur().kind == "OP" and self.cur().value in ("+", "-"):
            op = self.cur()
            if space_sep and op.value == "-":
                prev_tok = self.tokens[self.pos - 1] if self.pos > 0 else None
                nxt_tok = self.peek()
                spaced_before = prev_tok is not None and (prev_tok.line != op.line or prev_tok.end_col < op.col)
                glued_after = nxt_tok.line == op.line and nxt_tok.col == op.end_col
                if spaced_before and glued_after:
                    break
            self.advance()
            right = self._parse_factor()
            if op.value == "+" and isinstance(expr, TimecodeExpr):
                expr = SpanPlusExpr(op.line, expr, right)
            else:
                expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_factor(self) -> Expr:
        expr = self._parse_power()
        while self.cur().kind == "OP" and self.cur().value in ("*", "/", "%"):
            op = self.advance()
            right = self._parse_power()
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_power(self) -> Expr:
        expr = self._parse_unary()
        while self.cur().kind == "OP" and self.cur().value in ("^", "**"):
            op = self.advance()
            right = self._parse_unary()
            expr = BinaryExpr(op.line, "**", expr, right)
        return expr

    def _parse_unary(self) -> Expr:
        tok = self.cur()
        if tok.kind == "OP" and tok.value in ("-", "+", "NOT"):
            self.advance()
            operand = self._parse_unary()
            return UnaryExpr(tok.line, tok.value, operand)
        return self._parse_postfix()

    def _parse_postfix(self) -> Expr:
        expr = self._parse_primary()
        while True:
            tok = self.cur()
            if tok.kind == "LBRACKET":
                self.advance()
                idx_expr = self.parse_expr()
                self.expect("RBRACKET", "索引缺少 ']'")
                expr = IndexExpr(tok.line, expr, idx_expr)
                continue
            if tok.kind == "DOT":
                self.advance()
                nxt = self.cur()
                if nxt.kind in ("IDENT", "STRING"):
                    self.advance()
                    expr = MemberExpr(tok.line, expr, str(nxt.value))
                else:
                    raise SyntaxParseError(f"'.' 后需要成员名称或文件名，实际遇到 '{nxt.value}'", nxt.line, nxt.col)
                continue
            break
        return expr

    def _parse_primary(self) -> Expr:
        tok = self.cur()
        if tok.kind == "NUMBER":
            self.advance()
            return LiteralExpr(tok.line, tok.value)
        if tok.kind == "STRING":
            self.advance()
            return LiteralExpr(tok.line, tok.value)
        if tok.kind == "UNIT":
            self.advance()
            return UnitExpr(tok.line, tok.value[0], tok.value[1])
        if tok.kind == "TIMECODE":
            self.advance()
            return TimecodeExpr(tok.line, tok.value[0], tok.value[1])
        if tok.kind == "RATIO":
            self.advance()
            return RatioExpr(tok.line, tok.value[0], tok.value[1], tok.value[2])
        if tok.kind == "RES":
            self.advance()
            return ResExpr(tok.line, tok.value[0], tok.value[1], tok.value[2])
        if tok.kind == "LPAREN":
            self.advance()
            first = self.parse_expr()
            if self.cur().kind == "COMMA":
                items = [first]
                while self.cur().kind == "COMMA":
                    self.advance()
                    items.append(self.parse_expr())
                self.expect("RPAREN", "坐标元组缺少 ')'")
                return ListExpr(tok.line, items)
            self.expect("RPAREN", "表达式缺少右括号 ')'")
            return first
        if tok.kind == "LBRACKET":
            self.advance()
            items: List[Expr] = []
            while self.cur().kind != "RBRACKET":
                items.append(self.parse_expr())
                if self.cur().kind == "COMMA":
                    self.advance()
                else:
                    break
            self.expect("RBRACKET", "列表缺少 ']'")
            return ListExpr(tok.line, items)
        if tok.kind == "IDENT":
            self.advance()
            if self.cur().kind == "LPAREN":
                self.advance()
                args: List[Expr] = []
                kwargs: List[Tuple[str, Expr]] = []
                while self.cur().kind != "RPAREN":
                    if self.cur().kind == "IDENT" and self.peek().kind == "EQ":
                        k = self.advance().value.lower()
                        self.advance()
                        kwargs.append((k, self.parse_expr()))
                    else:
                        args.append(self.parse_expr())
                    if self.cur().kind == "COMMA":
                        self.advance()
                    else:
                        break
                self.expect("RPAREN", f"函数 '{tok.value}(...)' 缺少 ')'")
                return CallExpr(tok.line, tok.value, args, kwargs)
            return VarExpr(tok.line, tok.value)

        raise SyntaxParseError(f"表达式语法错误，意外遇到 '{tok.value}'", tok.line, tok.col)


def parse_source(source: str) -> List[Stmt]:
    tokens = tokenize(source)
    parser = Parser(tokens)
    return parser.parse_program()
