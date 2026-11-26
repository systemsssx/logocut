"""LogoCut timeline cursor compiler: translates intuitive editing DSL into Timeline IR JSON."""

from __future__ import annotations

import copy
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .lexer_parser import (
    BinaryExpr,
    BlockCmdStmt,
    CallExpr,
    CmdStmt,
    Expr,
    FuncDefStmt,
    IfStmt,
    IndexExpr,
    ListExpr,
    LiteralExpr,
    MemberExpr,
    RangeExpr,
    RepeatStmt,
    ResExpr,
    ReturnStmt,
    RatioExpr,
    SpanPlusExpr,
    Stmt,
    SymbolicArg,
    TimecodeExpr,
    TweenExpr,
    UnaryExpr,
    UnitExpr,
    VarDeclStmt,
    VarExpr,
    parse_source,
)
from .media_hub import MEDIA_HUB, MediaHub, parse_subtitle_file


class ExecutionError(Exception):
    def __init__(self, message: str, line: int = 1):
        super().__init__(f"第 {line} 行执行错误: {message}")
        self.message = message
        self.line = line


class _ReturnSignal(Exception):
    def __init__(self, value: Any):
        self.value = value


POS_PRESETS: Dict[str, Tuple[float, float]] = {
    "center": (0.5, 0.5),
    "top": (0.5, 0.12),
    "bottom": (0.5, 0.88),
    "left": (0.16, 0.5),
    "right": (0.84, 0.5),
    "top-left": (0.16, 0.14),
    "tl": (0.16, 0.14),
    "top-right": (0.84, 0.14),
    "tr": (0.84, 0.14),
    "bottom-left": (0.16, 0.86),
    "bl": (0.16, 0.86),
    "bottom-right": (0.84, 0.86),
    "br": (0.84, 0.86),
    "pip-br": (0.79, 0.78),
    "pip-bl": (0.21, 0.78),
    "pip-tr": (0.79, 0.22),
    "pip-tl": (0.21, 0.22),
    "left-half": (0.25, 0.5),
    "right-half": (0.75, 0.5),
}

XFADE_ALIASES: Dict[str, str] = {
    "dissolve": "fade",
    "fade": "fade",
    "crossfade": "fade",
    "dip_black": "fadeblack",
    "fadeblack": "fadeblack",
    "dip_white": "fadewhite",
    "fadewhite": "fadewhite",
    "wipe": "wipeleft",
    "wipeleft": "wipeleft",
    "wiperight": "wiperight",
    "wipeup": "wipeup",
    "wipedown": "wipedown",
    "slide": "slideleft",
    "slideleft": "slideleft",
    "slideright": "slideright",
    "slideup": "slideup",
    "slidedown": "slidedown",
    "zoom_in": "zoomin",
    "zoomin": "zoomin",
    "circleopen": "circleopen",
    "circleclose": "circleclose",
    "smoothleft": "smoothleft",
    "smoothright": "smoothright",
    "pixelize": "pixelize",
    "radial": "radial",
}

HYPHEN_IDENT_WORDS = set(POS_PRESETS.keys()) | {
    "fade-up", "fade-in", "slide-left", "slide-right", "blur-in", "soft-light", "hard-light",
}


class _PosVec:
    """Internal normalized (x, y) position value supporting `+ offset` arithmetic."""

    def __init__(self, x: float, y: float):
        self.x = float(x)
        self.y = float(y)

    def to_list(self) -> List[float]:
        return [round(self.x, 5), round(self.y, 5)]


class _TweenVal:
    """Internal representation of A -> B -> C value keyframes."""

    def __init__(self, points: List[Any]):
        self.points = points


class _RangeVal:
    """Internal [start, end] range."""

    def __init__(self, start: Any, end: Any):
        self.start = start
        self.end = end


class _SpanPlusVal:
    """Internal [start, start + dur] span."""

    def __init__(self, start: float, dur: float):
        self.start = float(start)
        self.dur = float(dur)


def _subtract_intervals(base_start: float, base_end: float, omits: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Subtract sorted/overlapping omit intervals from [base_start, base_end]."""
    if base_end <= base_start:
        return []
    clipped: List[Tuple[float, float]] = []
    for s, e in omits:
        a = max(base_start, float(s))
        b = min(base_end, float(e))
        if b > a + 1e-4:
            clipped.append((a, b))
    if not clipped:
        return [(base_start, base_end)]
    clipped.sort(key=lambda x: x[0])
    merged: List[Tuple[float, float]] = [clipped[0]]
    for a, b in clipped[1:]:
        if a <= merged[-1][1] + 1e-4:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    kept: List[Tuple[float, float]] = []
    cur = base_start
    for a, b in merged:
        if a > cur + 1e-3:
            kept.append((cur, a))
        cur = max(cur, b)
    if base_end > cur + 1e-3:
        kept.append((cur, base_end))
    return kept


def _default_color_cfg() -> Dict[str, float]:
    return {"brightness": 0.0, "contrast": 1.0, "sat": 1.0, "gamma": 1.0, "temp": 0.0, "vignette": 0.0}


def _default_effect_cfg() -> Dict[str, Any]:
    return {"blur": 0.0, "sharpen": 0.0, "grain": 0.0, "shake": 0.0, "bw": False, "invert": False, "mosaic": 0.0}


def _default_style() -> Dict[str, Any]:
    return {
        "font": "Noto Serif SC",
        "size": 46,
        "color": "#F4EEE1",
        "stroke": 2.0,
        "stroke_color": "#140E09",
        "bg": "rgba(20,14,9,0.55)",
        "pos": [0.5, 0.88],
        "anim": "fade",
    }


def _parse_speed_val(val: Any) -> float:
    if isinstance(val, (int, float)):
        return max(0.05, min(32.0, float(val)))
    if isinstance(val, str):
        s = val.strip().lower().rstrip("x")
        try:
            return max(0.05, min(32.0, float(s)))
        except ValueError:
            pass
    return 1.0


def _parse_db_val(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s.endswith("db"):
            try:
                return float(s[:-2])
            except ValueError:
                pass
        if s.endswith("%"):
            try:
                pct = max(0.0001, float(s[:-1]) / 100.0)
                return round(20.0 * math.log10(pct), 2)
            except ValueError:
                pass
        try:
            return float(s)
        except ValueError:
            pass
    return 0.0


def _build_kf_prop(raw: Any, parser_fn: Any, ease: str = "linear") -> Any:
    if isinstance(raw, _TweenVal):
        pts = [parser_fn(p) for p in raw.points]
        n = len(pts)
        if n <= 1:
            return pts[0] if n == 1 else parser_fn(0)
        kf = [[round(i / (n - 1), 4), pts[i]] for i in range(n)]
        return {"kf": kf, "ease": ease}
    return parser_fn(raw)


def _kf_or_scalar_pos(raw: Any, width: int, height: int, ease: str = "linear") -> Any:
    def _conv(v: Any) -> List[float]:
        if isinstance(v, _PosVec):
            return v.to_list()
        if isinstance(v, str) and v.strip().lower() in POS_PRESETS:
            x, y = POS_PRESETS[v.strip().lower()]
            return [x, y]
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            vx = float(v[0])
            vy = float(v[1])
            if abs(vx) > 2.0:
                vx = vx / max(1, width)
            if abs(vy) > 2.0:
                vy = vy / max(1, height)
            return [round(vx, 5), round(vy, 5)]
        return [0.5, 0.5]

    return _build_kf_prop(raw, _conv, ease=ease)


class _Compiler:
    def __init__(
        self,
        media_hub: MediaHub,
        project_dir: Optional[str] = None,
        imported_files: Optional[set[str]] = None,
    ) -> None:
        self.hub = media_hub
        self.project_dir = project_dir
        self.imported_files: set[str] = imported_files if imported_files is not None else set()

        self.width = 1920
        self.height = 1080
        self.fps = 30.0
        self.bpm = 120.0
        self.bpm_offset = 0.0
        self.bg = "#140E09"

        self.cursor_t = 0.0
        self.active_track = "V1"
        self.base_z = 0

        self.markers: List[Dict[str, Any]] = []
        self.marker_map: Dict[str, float] = {}
        self.styles: Dict[str, Dict[str, Any]] = {
            "default": _default_style(),
            "caption": _default_style(),
            "title": {
                **_default_style(),
                "size": 60,
                "pos": [0.5, 0.5],
                "bg": "none",
                "stroke": 0.0,
            },
        }
        self.presets: Dict[str, List[Stmt]] = {}
        self.sequences: Dict[str, Dict[str, Any]] = {}
        self.functions: Dict[str, FuncDefStmt] = {}
        self.bound_folders: List[List[Dict[str, Any]]] = []
        self.named_folders: Dict[str, List[Dict[str, Any]]] = {}
        self.media_aliases: Dict[str, Dict[str, Any]] = {}

        self.video_clips: List[Dict[str, Any]] = []
        self.audio_clips: List[Dict[str, Any]] = []
        self.subtitles: List[Dict[str, Any]] = []
        self.adjustments: List[Dict[str, Any]] = []
        self.deferred_fullspan_audio: List[Dict[str, Any]] = []
        self.deferred_fullspan_video: List[Dict[str, Any]] = []
        self.deferred_fullspan_adjust: List[Dict[str, Any]] = []

        self.line_snapshots: Dict[str, Dict[str, Any]] = {}
        self.pending_transition: Optional[Dict[str, Any]] = None
        self.span_stack: List[Tuple[float, float]] = []
        self.track_defaults_stack: List[Dict[str, Any]] = []

        self._id_counter = 0
        self._iter_guard = 0
        self._max_iters = 8000
        self._call_depth = 0
        self._env_stack: List[Dict[str, Any]] = [
            {
                "PI": math.pi,
                "E": math.e,
                "TAU": math.tau,
            }
        ]

    def _next_id(self, prefix: str) -> str:
        self._id_counter += 1
        return f"{prefix}{self._id_counter}"

    def _tick_guard(self, line: int) -> None:
        self._iter_guard += 1
        if self._iter_guard > self._max_iters:
            raise ExecutionError("脚本循环或语句执行次数超过安全上限 (8000)", line)

    def _get_var(self, name: str, line: int) -> Any:
        low = name.lower()
        if low in POS_PRESETS:
            x, y = POS_PRESETS[low]
            return _PosVec(x, y)
        if low in ("normal", "screen", "multiply", "overlay", "add", "fade", "fade_up", "slide_left", "typewriter", "blur_in", "voice", "phone", "warm", "muffled", "linear", "in", "out", "inout", "circle", "rect", "rounded"):
            return low
        for scope in reversed(self._env_stack):
            if name in scope:
                return scope[name]
        # Allow referencing bound media folder items directly by stem if unquoted
        item = self.hub.resolve_media(name, self.bound_folders, self.project_dir)
        if item is not None:
            return item
        raise ExecutionError(f"未定义的变量或素材名称 '{name}'", line)

    def _set_var(self, name: str, val: Any, is_decl: bool) -> None:
        if is_decl:
            self._env_stack[-1][name] = val
            return
        for scope in reversed(self._env_stack):
            if name in scope:
                scope[name] = val
                return
        self._env_stack[-1][name] = val

    def _to_seconds(self, val: Any, line: int) -> float:
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, tuple) and len(val) == 2 and val[0] == "unit":
            num, u = val[1]
            return self._unit_to_number(num, u, line)
        raise ExecutionError(f"期望时间数值，实际得到 {val!r}", line)

    def _unit_to_number(self, num: float, unit: str, line: int) -> float:
        u = unit.lower()
        if u == "s":
            return num
        if u == "ms":
            return num / 1000.0
        if u == "f":
            return num / max(1.0, self.fps)
        if u == "b":
            return num * (60.0 / max(1.0, self.bpm))
        if u == "bar":
            return num * 4.0 * (60.0 / max(1.0, self.bpm))
        if u == "x":
            return num
        if u == "db":
            return num
        if u == "%":
            return num / 100.0
        if u == "px":
            return num
        if u in ("fps", "lufs"):
            return num
        raise ExecutionError(f"不支持的单位 '{unit}'", line)

    def _eval_expr(self, expr: Any) -> Any:
        if expr is None:
            return None
        if isinstance(expr, SymbolicArg):
            return expr
        if isinstance(expr, LiteralExpr):
            return expr.value
        if isinstance(expr, UnitExpr):
            if expr.unit == "px":
                return ("px", expr.value)
            if expr.unit == "x":
                return ("speed", expr.value)
            if expr.unit == "db":
                return ("db", expr.value)
            return self._unit_to_number(expr.value, expr.unit, expr.line)
        if isinstance(expr, TimecodeExpr):
            return expr.seconds
        if isinstance(expr, RatioExpr):
            return expr
        if isinstance(expr, ResExpr):
            return expr
        if isinstance(expr, ListExpr):
            return [self._eval_expr(x) for x in expr.items]
        if isinstance(expr, VarExpr):
            return self._get_var(expr.name, expr.line)
        if isinstance(expr, TweenExpr):
            return _TweenVal([self._eval_expr(p) for p in expr.points])
        if isinstance(expr, RangeExpr):
            s = self._eval_expr(expr.start) if expr.start is not None else None
            e = self._eval_expr(expr.end) if expr.end is not None else None
            return _RangeVal(self._unwrap_num(s), self._unwrap_num(e))
        if isinstance(expr, SpanPlusExpr):
            s = float(self._unwrap_num(self._eval_expr(expr.start)))
            d = float(self._unwrap_num(self._eval_expr(expr.dur)))
            return _SpanPlusVal(s, d)
        if isinstance(expr, UnaryExpr):
            v = self._eval_expr(expr.operand)
            if expr.op == "NOT":
                return 0 if v else 1
            if isinstance(v, tuple) and len(v) == 2 and v[0] in ("px", "db", "speed"):
                val = -v[1] if expr.op == "-" else v[1]
                return (v[0], val)
            if isinstance(v, (int, float)):
                return -v if expr.op == "-" else +v
            raise ExecutionError(f"一元运算符 '{expr.op}' 不能用于 {v!r}", expr.line)
        if isinstance(expr, BinaryExpr):
            # Support unquoted hyphenated keywords like top-left, pip-br, fade-up, zoom-in
            if expr.op == "-" and isinstance(expr.left, VarExpr) and isinstance(expr.right, VarExpr):
                combo = f"{expr.left.name}-{expr.right.name}".lower()
                if combo in HYPHEN_IDENT_WORDS:
                    if combo in POS_PRESETS:
                        px, py = POS_PRESETS[combo]
                        return _PosVec(px, py)
                    return combo
                # Also check 3-part like top-left-half? Handled cleanly below if needed
            lv = self._eval_expr(expr.left)
            rv = self._eval_expr(expr.right)
            if isinstance(lv, _PosVec) and expr.op in ("+", "-"):
                sign = 1.0 if expr.op == "+" else -1.0
                if isinstance(rv, tuple) and len(rv) == 2 and rv[0] == "px":
                    dy = sign * rv[1] / max(1, self.height)
                    return _PosVec(lv.x, lv.y + dy)
                if isinstance(rv, (int, float)):
                    dy = sign * float(rv) / max(1, self.height)
                    return _PosVec(lv.x, lv.y + dy)
            lu = self._unwrap_num(lv)
            ru = self._unwrap_num(rv)
            op = expr.op
            if op == "+":
                if isinstance(lu, str) or isinstance(ru, str):
                    return f"{lu}{ru}"
                return lu + ru
            if op == "-":
                return lu - ru
            if op == "*":
                return lu * ru
            if op == "/":
                if ru == 0:
                    raise ExecutionError("除数不能为 0", expr.line)
                return lu / ru
            if op == "%":
                return lu % ru
            if op == "**":
                return lu ** ru
            if op == "==":
                return 1 if lu == ru else 0
            if op == "!=":
                return 1 if lu != ru else 0
            if op == "<":
                return 1 if lu < ru else 0
            if op == ">":
                return 1 if lu > ru else 0
            if op == "<=":
                return 1 if lu <= ru else 0
            if op == ">=":
                return 1 if lu >= ru else 0
            if op == "AND":
                return 1 if (lu and ru) else 0
            if op == "OR":
                return 1 if (lu or ru) else 0
            raise ExecutionError(f"未知运算符 '{op}'", expr.line)
        if isinstance(expr, IndexExpr):
            target = self._eval_expr(expr.target)
            idx = int(self._unwrap_num(self._eval_expr(expr.index)))
            if isinstance(target, list):
                if -len(target) <= idx < len(target):
                    return target[idx]
                raise ExecutionError(f"列表索引越界: {idx} (长度 {len(target)})", expr.line)
            raise ExecutionError("下标 '[...]' 仅支持列表或素材夹", expr.line)
        if isinstance(expr, MemberExpr):
            target = self._eval_expr(expr.target)
            mem = expr.member
            if isinstance(target, list):
                if mem.lower() in ("len", "length", "count"):
                    return len(target)
                found = self.hub.resolve_media(mem, [target], self.project_dir)
                if found:
                    return found
                raise ExecutionError(f"素材夹中找不到名为 '{mem}' 的素材", expr.line)
            if isinstance(target, dict) and mem in target:
                return target[mem]
            raise ExecutionError(f"无法读取成员 '.{mem}'", expr.line)
        if isinstance(expr, CallExpr):
            return self._eval_call(expr)
        raise ExecutionError(f"不支持的表达式节点: {type(expr).__name__}", getattr(expr, "line", 1))

    @staticmethod
    def _unwrap_num(val: Any) -> Any:
        if isinstance(val, tuple) and len(val) == 2 and val[0] in ("px", "db", "speed"):
            return val[1]
        return val

    def _eval_call(self, call: CallExpr) -> Any:
        name = call.name
        low = name.lower()
        args = [self._unwrap_num(self._eval_expr(a)) for a in call.args]
        kwargs = {k: self._unwrap_num(self._eval_expr(v)) for k, v in call.kwargs}

        if low == "sin":
            return math.sin(math.radians(float(args[0])))
        if low == "cos":
            return math.cos(math.radians(float(args[0])))
        if low == "tan":
            return math.tan(math.radians(float(args[0])))
        if low == "sqrt":
            return math.sqrt(max(0.0, float(args[0])))
        if low == "abs":
            return abs(float(args[0]))
        if low == "min":
            return min(args)
        if low == "max":
            return max(args)
        if low == "floor":
            return math.floor(float(args[0]))
        if low == "ceil":
            return math.ceil(float(args[0]))
        if low == "round":
            return round(float(args[0]), int(args[1])) if len(args) > 1 else round(float(args[0]))
        if low == "pow":
            return math.pow(float(args[0]), float(args[1]))
        if low == "clamp":
            return max(float(args[1]), min(float(args[2]), float(args[0])))
        if low == "lerp":
            a, b, t = float(args[0]), float(args[1]), float(args[2])
            return a + (b - a) * t
        if low == "len":
            return len(args[0]) if args and hasattr(args[0], "__len__") else 0
        if low == "beats":
            return float(args[0]) * (60.0 / max(1.0, self.bpm))
        if low in ("rgb", "rgba"):
            if len(args) >= 4:
                return f"rgba({int(args[0])},{int(args[1])},{int(args[2])},{float(args[3])})"
            return f"#{int(args[0]):02X}{int(args[1]):02X}{int(args[2]):02X}"

        if name in self.functions:
            return self._invoke_user_func(self.functions[name], args, kwargs, call.line)
        for fn_name, fn_def in self.functions.items():
            if fn_name.lower() == low:
                return self._invoke_user_func(fn_def, args, kwargs, call.line)
        raise ExecutionError(f"未定义的函数 '{name}'", call.line)

    def _invoke_user_func(
        self,
        fn: FuncDefStmt,
        pos_args: List[Any],
        kw_args: Dict[str, Any],
        call_line: int,
    ) -> Any:
        self._call_depth += 1
        if self._call_depth > 64:
            raise ExecutionError(f"函数 '{fn.name}' 递归深度超过 64 层", call_line)
        local_scope: Dict[str, Any] = {}
        for idx, (pname, default_expr) in enumerate(fn.params):
            if idx < len(pos_args):
                local_scope[pname] = pos_args[idx]
            elif pname in kw_args:
                local_scope[pname] = kw_args[pname]
            elif pname.lower() in kw_args:
                local_scope[pname] = kw_args[pname.lower()]
            elif default_expr is not None:
                local_scope[pname] = self._eval_expr(default_expr)
            else:
                raise ExecutionError(f"调用函数 '{fn.name}' 缺少参数 '{pname}'", call_line)

        self._env_stack.append(local_scope)
        ret_val: Any = None
        try:
            self._exec_block(fn.body)
        except _ReturnSignal as sig:
            ret_val = sig.value
        finally:
            self._env_stack.pop()
            self._call_depth -= 1
        return ret_val

    def _record_snap(self, line: int, t: float, end_t: float, track: str, clip_id: str, label: str) -> None:
        self.line_snapshots[str(line)] = {
            "time": round(max(0.0, t), 4),
            "end_time": round(max(t, end_t), 4),
            "track": track,
            "clip_id": clip_id,
            "label": label,
        }

    def _resolve_media_or_raise(self, ref_expr: Any, line: int) -> Dict[str, Any]:
        val = self._eval_expr(ref_expr) if isinstance(ref_expr, Expr) else ref_expr
        if isinstance(val, dict) and val.get("path"):
            return val
        if isinstance(val, str):
            found = self.hub.resolve_media(val, self.bound_folders, self.project_dir)
            if found:
                return found
            raise ExecutionError(f"找不到素材 '{val}'（请确认已用 FOLDER 导入素材夹或文件路径正确）", line)
        raise ExecutionError(f"无效的素材引用: {val!r}", line)

    def _resolve_media_optional(self, ref_expr: Any) -> Optional[Dict[str, Any]]:
        val = self._eval_expr(ref_expr) if isinstance(ref_expr, Expr) else ref_expr
        if isinstance(val, dict) and val.get("path"):
            return val
        if isinstance(val, str):
            return self.hub.resolve_media(val, self.bound_folders, self.project_dir)
        return None

    def _resolve_time_or_marker(self, expr: Any, line: int) -> float:
        v = self._eval_expr(expr) if isinstance(expr, Expr) else expr
        if isinstance(v, str):
            if v in self.marker_map:
                return self.marker_map[v]
            for mk, mt in self.marker_map.items():
                if mk.lower() == v.lower():
                    return mt
            raise ExecutionError(f"找不到时间标记 '{v}'", line)
        return float(self._unwrap_num(v))

    def _eval_kwargs(self, kw_pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in kw_pairs:
            if k == "at" and isinstance(v, list):
                out["at"] = [self._eval_expr(item) for item in v]
            elif k == "trim" and isinstance(v, list):
                out["trim"] = [self._eval_expr(item) for item in v]
            else:
                out[k] = self._eval_expr(v)
        return out

    def compile(self, stmts: List[Stmt]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        self._exec_block(stmts)
        self._finalize()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return self._build_ir(elapsed_ms)

    def _exec_block(self, stmts: List[Stmt], ctx: Optional[Dict[str, Any]] = None) -> None:
        for stmt in stmts:
            self._tick_guard(stmt.line)
            self._exec_stmt(stmt, ctx=ctx)

    def _exec_stmt(self, stmt: Stmt, ctx: Optional[Dict[str, Any]] = None) -> None:
        if isinstance(stmt, VarDeclStmt):
            val = self._eval_expr(stmt.expr)
            self._set_var(stmt.name, val, stmt.is_declaration)
            return
        if isinstance(stmt, FuncDefStmt):
            self.functions[stmt.name] = stmt
            return
        if isinstance(stmt, ReturnStmt):
            val = self._eval_expr(stmt.expr) if stmt.expr is not None else None
            raise _ReturnSignal(val)
        if isinstance(stmt, RepeatStmt):
            target = self._eval_expr(stmt.target)
            if isinstance(target, list):
                for idx, item in enumerate(target):
                    self._tick_guard(stmt.line)
                    scope: Dict[str, Any] = {}
                    if stmt.index_var:
                        scope[stmt.index_var] = item
                    if stmt.extra_index_var:
                        scope[stmt.extra_index_var] = idx
                    self._env_stack.append(scope)
                    try:
                        self._exec_block(stmt.body, ctx=ctx)
                    finally:
                        self._env_stack.pop()
                return
            count = int(round(float(self._unwrap_num(target))))
            if count < 0 or count > 2000:
                raise ExecutionError(f"REPEAT 次数 '{count}' 超出允许范围 (0..2000)", stmt.line)
            for idx in range(count):
                self._tick_guard(stmt.line)
                scope = {stmt.index_var: idx} if stmt.index_var else {}
                self._env_stack.append(scope)
                try:
                    self._exec_block(stmt.body, ctx=ctx)
                finally:
                    self._env_stack.pop()
            return
        if isinstance(stmt, IfStmt):
            for cond_expr, body in stmt.branches:
                if cond_expr is None:
                    self._exec_block(body, ctx=ctx)
                    break
                if self._unwrap_num(self._eval_expr(cond_expr)):
                    self._exec_block(body, ctx=ctx)
                    break
            return

        if isinstance(stmt, (CmdStmt, BlockCmdStmt)):
            self._exec_cmd(stmt, ctx=ctx)

    def _exec_cmd(self, stmt: CmdStmt | BlockCmdStmt, ctx: Optional[Dict[str, Any]] = None) -> None:
        cmd = stmt.name.upper()
        body = stmt.body if isinstance(stmt, BlockCmdStmt) else []
        raw_args = stmt.args
        kw = self._eval_kwargs(stmt.kwargs)
        line = stmt.line

        # If we are inside an ADJUST or clip effect context, route effect commands there!
        if ctx is not None and ctx.get("mode") in ("clip_modifiers", "adjust_modifiers"):
            if self._handle_modifier_cmd(cmd, raw_args, kw, body, line, ctx):
                return

        if cmd == "PROJECT":
            for a in raw_args:
                v = self._eval_expr(a)
                if isinstance(v, ResExpr):
                    self.width, self.height = max(16, v.w), max(16, v.h)
                elif isinstance(v, RatioExpr):
                    if v.w >= v.h:
                        self.height = max(16, int(round(self.width * v.h / v.w)))
                    else:
                        self.width = max(16, int(round(self.height * v.w / v.h)))
                elif isinstance(v, (int, float)):
                    self.fps = max(1.0, float(v))
            if "fps" in kw:
                self.fps = max(1.0, float(self._unwrap_num(kw["fps"])))
            if "bpm" in kw:
                self.bpm = max(20.0, float(self._unwrap_num(kw["bpm"])))
            if "bg" in kw:
                self.bg = str(kw["bg"])
            if "offset" in kw:
                self.bpm_offset = float(self._unwrap_num(kw["offset"]))
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"PROJECT {self.width}x{self.height}")
            return

        if cmd == "BPM":
            if raw_args:
                self.bpm = max(20.0, float(self._unwrap_num(self._eval_expr(raw_args[0]))))
            if "offset" in kw:
                self.bpm_offset = float(self._unwrap_num(kw["offset"]))
            return

        if cmd == "IMPORT":
            if not raw_args:
                raise ExecutionError("IMPORT 缺少 .lcut 路径参数", line)
            imp_str = str(self._eval_expr(raw_args[0]))
            cand = Path(imp_str)
            if not cand.is_absolute() and self.project_dir:
                cand = Path(self.project_dir) / imp_str
            if not cand.is_file():
                raise ExecutionError(f"IMPORT 找不到脚本文件: {imp_str}", line)
            abs_imp = str(cand.resolve())
            if abs_imp in self.imported_files:
                return
            self.imported_files.add(abs_imp)
            imp_stmts = parse_source(cand.read_text(encoding="utf-8"))
            self._exec_block(imp_stmts)
            return

        if cmd == "FOLDER":
            rec = bool(self._unwrap_num(kw.get("recursive", False)))
            alias: Optional[str] = None
            folder_str: Optional[str] = None
            if raw_args:
                folder_str = str(self._eval_expr(raw_args[0]))
            elif kw:
                for k_name, v_val in kw.items():
                    if k_name not in ("recursive",):
                        alias = k_name
                        folder_str = str(v_val)
                        break
            if not folder_str:
                raise ExecutionError("FOLDER 缺少文件夹路径", line)
            p = Path(folder_str)
            if not p.is_absolute() and self.project_dir:
                p = Path(self.project_dir) / folder_str
            items = self.hub.scan_folder(str(p), recursive=rec)
            self.bound_folders.append(items)
            if alias:
                self.named_folders[alias] = items
                self._set_var(alias, items, True)
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"FOLDER {p.name} ({len(items)}项)")
            return

        if cmd == "MEDIA":
            alias_name: Optional[str] = None
            val_expr: Any = None
            if len(raw_args) >= 2:
                alias_name = raw_args[0].name if isinstance(raw_args[0], VarExpr) else str(self._eval_expr(raw_args[0]))
                val_expr = raw_args[1]
            elif len(raw_args) == 1:
                val_expr = raw_args[0]
            elif kw:
                alias_name, val_expr = next(iter(kw.items()))
            if val_expr is None:
                raise ExecutionError("MEDIA 缺少文件路径或列表", line)
            val = self._eval_expr(val_expr) if isinstance(val_expr, Expr) else val_expr
            if isinstance(val, list):
                resolved_list = [self._resolve_media_or_raise(it, line) for it in val]
                if alias_name:
                    self._set_var(alias_name, resolved_list, True)
            else:
                item = self._resolve_media_or_raise(val, line)
                if alias_name:
                    self.media_aliases[alias_name] = item
                    self._set_var(alias_name, item, True)
            return

        if cmd == "STYLE":
            if not raw_args:
                raise ExecutionError("STYLE 缺少样式名", line)
            sname = raw_args[0].name if isinstance(raw_args[0], VarExpr) else str(self._eval_expr(raw_args[0]))
            st = copy.deepcopy(self.styles.get(sname, _default_style()))
            for bstmt in body:
                if isinstance(bstmt, VarDeclStmt):
                    bval = self._eval_expr(bstmt.expr)
                    k = bstmt.name.lower()
                    if k == "pos":
                        st["pos"] = _kf_or_scalar_pos(bval, self.width, self.height)
                    else:
                        st[k] = self._unwrap_num(bval)
            self.styles[sname] = st
            return

        if cmd == "PRESET":
            if not raw_args:
                raise ExecutionError("PRESET 缺少预设名称", line)
            pname = raw_args[0].name if isinstance(raw_args[0], VarExpr) else str(self._eval_expr(raw_args[0]))
            self.presets[pname] = list(body)
            return

        if cmd == "SEQ":
            if not raw_args:
                raise ExecutionError("SEQ 缺少嵌套序列名", line)
            seq_name = raw_args[0].name if isinstance(raw_args[0], VarExpr) else str(self._eval_expr(raw_args[0]))
            sub = _Compiler(self.hub, project_dir=self.project_dir, imported_files=self.imported_files)
            sub.width, sub.height, sub.fps, sub.bpm, sub.bg = self.width, self.height, self.fps, self.bpm, self.bg
            sub.styles = copy.deepcopy(self.styles)
            sub.presets = dict(self.presets)
            sub.functions = dict(self.functions)
            sub.bound_folders = list(self.bound_folders)
            sub.named_folders = dict(self.named_folders)
            sub.media_aliases = dict(self.media_aliases)
            sub._env_stack = copy.deepcopy(self._env_stack)
            sub_ir = sub.compile(body)
            self.sequences[seq_name] = sub_ir
            return

        if cmd == "MARK":
            if not raw_args:
                raise ExecutionError("MARK 缺少标记名称", line)
            mname = str(self._eval_expr(raw_args[0]))
            mcolor = str(kw.get("color", "#C5A267"))
            mark_t = self.cursor_t
            if "at" in kw and kw["at"]:
                at_items = kw["at"] if isinstance(kw["at"], list) else [kw["at"]]
                acc_t = 0.0
                for it in at_items:
                    if isinstance(it, SymbolicArg):
                        u = it.symbol.upper()
                        acc_t = 0.0 if u == "START" else self.cursor_t
                    elif isinstance(it, str):
                        acc_t = self._resolve_time_or_marker(it, line)
                    else:
                        acc_t += float(self._unwrap_num(it))
                mark_t = max(0.0, acc_t)
            elif len(raw_args) >= 2:
                mark_t = max(0.0, self._resolve_time_or_marker(raw_args[1], line))
            self.marker_map[mname] = mark_t
            self.markers = [m for m in self.markers if m["name"] != mname]
            self.markers.append({"name": mname, "time": round(mark_t, 4), "line": line, "color": mcolor})
            self._record_snap(line, mark_t, mark_t, self.active_track, "", f"MARK {mname} @ {mark_t:.2f}s")
            return

        if cmd == "GOTO":
            if not raw_args:
                raise ExecutionError("GOTO 缺少目标标记或时间点", line)
            self.cursor_t = max(0.0, self._resolve_time_or_marker(raw_args[0], line))
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"GOTO {self.cursor_t:.2f}s")
            return

        if cmd == "RESET":
            if raw_args:
                self.cursor_t = max(0.0, self._resolve_time_or_marker(raw_args[0], line))
            else:
                self.cursor_t = 0.0
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"RESET -> {self.cursor_t:.2f}s")
            return

        if cmd == "BACK":
            d = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 0.0
            self.cursor_t = max(0.0, self.cursor_t - d)
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"BACK {d:.2f}s -> {self.cursor_t:.2f}s")
            return

        if cmd == "FWD":
            d = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 0.0
            self.cursor_t = max(0.0, self.cursor_t + d)
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"FWD {d:.2f}s -> {self.cursor_t:.2f}s")
            return

        if cmd == "SAVE":
            saved_t = self.cursor_t
            saved_tr = self.active_track
            saved_pending = self.pending_transition
            self.pending_transition = None
            try:
                self._exec_block(body, ctx=ctx)
            finally:
                self.cursor_t = saved_t
                self.active_track = saved_tr
                self.pending_transition = saved_pending
            return

        if cmd in ("FADE", "TRANSITION", "DIP_BLACK", "DIP_WHITE", "WIPE", "SLIDE", "ZOOM_IN"):
            self._handle_transition_cmd(cmd, raw_args, kw, line)
            return

        if cmd in ("JCUT", "LCUT"):
            dur = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 0.5
            self.pending_transition = {"kind": cmd.lower(), "duration": max(0.05, dur), "line": line}
            self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"{cmd} {dur:.2f}s")
            return

        if cmd == "GAP":
            dur = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 1.0
            t0 = self.cursor_t
            self.cursor_t += max(0.0, dur)
            self._record_snap(line, t0, self.cursor_t, self.active_track, "", f"GAP {dur:.2f}s")
            return

        if cmd == "HOLD":
            self._handle_hold(raw_args, kw, body, line)
            return

        if cmd == "CLIP":
            self._handle_clip(raw_args, kw, body, line)
            return

        if cmd in ("CUT_RANGE", "DELETE", "DISCARD"):
            self._handle_cut_range(raw_args, line)
            return

        if cmd == "KEEP":
            self._handle_keep_range(raw_args, line)
            return

        if cmd == "FROM":
            if len(raw_args) < 2:
                raise ExecutionError("FROM ... TO ... 需要起止时间或标记", line)
            t0 = self._resolve_time_or_marker(raw_args[0], line)
            t1 = self._resolve_time_or_marker(raw_args[1], line)
            if t1 < t0:
                t0, t1 = t1, t0
            saved_t = self.cursor_t
            self.cursor_t = t0
            self.span_stack.append((t0, t1))
            try:
                self._exec_block(body)
            finally:
                self.span_stack.pop()
                self.cursor_t = saved_t
            return

        if cmd == "TRACK":
            tr_name = str(self._eval_expr(raw_args[0])) if raw_args else "V2"
            saved_t = self.cursor_t
            saved_tr = self.active_track
            saved_z = self.base_z
            tr_def: Dict[str, Any] = {
                "opacity": float(self._unwrap_num(kw.get("opacity", 1.0))),
                "vol_db": _parse_db_val(kw.get("vol", 0.0)),
                "mute": any(isinstance(a, SymbolicArg) and a.symbol == "MUTE" for a in raw_args) or bool(kw.get("mute", False)),
                "solo": any(isinstance(a, SymbolicArg) and a.symbol == "SOLO" for a in raw_args) or bool(kw.get("solo", False)),
                "blend": str(kw.get("blend", "normal")).lower(),
            }
            self.active_track = tr_name
            self.base_z = int(kw.get("z", self.base_z + 1))
            self.track_defaults_stack.append(tr_def)
            try:
                self._exec_block(body)
            finally:
                self.track_defaults_stack.pop()
                self.cursor_t = saved_t
                self.active_track = saved_tr
                self.base_z = saved_z
            return

        if cmd == "TRACK_SUB":
            self._handle_track_sub(raw_args, kw, line)
            return

        if cmd == "TRACK_AUDIO":
            self._handle_track_audio(raw_args, kw, line)
            return

        if cmd == "TRACK_VIDEO":
            self._handle_track_video(raw_args, kw, line)
            return

        if cmd == "ADJUST":
            self._handle_adjust(raw_args, kw, body, line)
            return

        if cmd in ("BROLL", "VIDEO", "PIC", "AUDIO", "SFX", "BGM", "SUB", "TEXT"):
            self._handle_overlay_or_standalone(cmd, raw_args, kw, body, line)
            return

        # User function called as statement: my_func(...)
        if stmt.name in self.functions or stmt.name.lower() in {k.lower() for k in self.functions}:
            pos_vals = [self._unwrap_num(self._eval_expr(a)) for a in raw_args]
            kw_vals = {k: self._unwrap_num(v) for k, v in kw.items()}
            target_fn = self.functions.get(stmt.name) or next(
                fn for k, fn in self.functions.items() if k.lower() == stmt.name.lower()
            )
            self._invoke_user_func(target_fn, pos_vals, kw_vals, line)
            return

        raise ExecutionError(f"未知或不可在此处使用的指令 '{stmt.name}'", line)

    def _handle_transition_cmd(self, cmd: str, raw_args: List[Any], kw: Dict[str, Any], line: int) -> None:
        xf_type = XFADE_ALIASES.get(cmd.lower(), "fade")
        dur = 0.5
        for a in raw_args:
            val = self._eval_expr(a)
            if isinstance(val, SymbolicArg):
                dir_w = val.symbol.lower()
                if cmd in ("WIPE", "SLIDE"):
                    xf_type = f"{cmd.lower()}{dir_w}"
            elif isinstance(val, str):
                xf_type = XFADE_ALIASES.get(val.lower(), val.lower())
            elif isinstance(val, (int, float)):
                dur = float(val)
        if "dur" in kw:
            dur = float(self._unwrap_num(kw["dur"]))
        if "type" in kw:
            tname = str(kw["type"]).lower()
            xf_type = XFADE_ALIASES.get(tname, tname)
        self.pending_transition = {"kind": "xfade", "type": xf_type, "duration": max(0.05, dur), "line": line}
        self._record_snap(line, self.cursor_t, self.cursor_t, self.active_track, "", f"{cmd} ({xf_type}) {dur:.2f}s")

    def _parse_clip_source_window(
        self,
        raw_args: List[Any],
        kw: Dict[str, Any],
        media_dur: float,
        line: int,
    ) -> Tuple[float, float, set[str]]:
        flags: set[str] = set()
        src_in = 0.0
        src_out = media_dur if media_dur > 0 else 5.0
        has_window = False

        for a in raw_args[1:]:
            v = self._eval_expr(a)
            if isinstance(v, SymbolicArg):
                flags.add(v.symbol.upper())
            elif isinstance(v, _RangeVal):
                src_in = max(0.0, float(v.start)) if v.start is not None else 0.0
                src_out = min(media_dur, float(v.end)) if (v.end is not None and media_dur > 0) else (float(v.end) if v.end is not None else media_dur)
                has_window = True
            elif isinstance(v, _SpanPlusVal):
                src_in = max(0.0, v.start)
                src_out = min(media_dur, src_in + v.dur) if media_dur > 0 else (src_in + v.dur)
                has_window = True
            elif isinstance(v, tuple) and v[0] == "speed":
                kw.setdefault("speed", v[1])
            elif isinstance(v, tuple) and v[0] == "db":
                kw.setdefault("vol", ("db", v[1]))
            elif isinstance(v, (int, float)) and not has_window:
                src_in = 0.0
                src_out = min(media_dur, float(v)) if media_dur > 0 else float(v)
                has_window = True

        if "first" in kw:
            d = max(0.02, float(self._unwrap_num(kw["first"])))
            src_in = 0.0
            src_out = min(media_dur, d) if media_dur > 0 else d
        if "last" in kw:
            d = max(0.02, float(self._unwrap_num(kw["last"])))
            end_lim = media_dur if media_dur > 0 else d
            src_in = max(0.0, end_lim - d)
            src_out = end_lim

        trim_start = float(self._unwrap_num(kw.get("trim_start", 0.0)))
        trim_end = float(self._unwrap_num(kw.get("trim_end", 0.0)))
        if "trim" in kw and isinstance(kw["trim"], list):
            tv = [float(self._unwrap_num(x)) for x in kw["trim"]]
            if len(tv) >= 1:
                trim_start += tv[0]
            if len(tv) >= 2:
                trim_end += tv[1]
        src_in += max(0.0, trim_start)
        src_out -= max(0.0, trim_end)
        if src_out <= src_in:
            raise ExecutionError(f"剪辑入出点无效 ({src_in:.2f}s .. {src_out:.2f}s)", line)
        return src_in, src_out, flags

    def _new_video_clip_dict(self, media: Optional[Dict[str, Any]], track: str, z: int, line: int) -> Dict[str, Any]:
        return {
            "id": self._next_id("v"),
            "track": track,
            "z": z,
            "kind": "media" if media else "solid",
            "media_id": media["id"] if media else "",
            "path": media["path"] if media else "",
            "media_kind": media["kind"] if media else "solid",
            "name": media["name"] if media else "纯色/定格",
            "timeline_start": 0.0,
            "timeline_end": 0.0,
            "src_in": 0.0,
            "src_out": 0.0,
            "speed": 1.0,
            "reverse": False,
            "freeze": False,
            "kenburns": False,
            "pos": [0.5, 0.5],
            "scale": 1.0,
            "rot": 0.0,
            "opacity": 1.0,
            "crop": None,
            "flip_h": False,
            "flip_v": False,
            "blend": "normal",
            "color": _default_color_cfg(),
            "lut": None,
            "chromakey": None,
            "lumakey": None,
            "mask": None,
            "effect": _default_effect_cfg(),
            "letterbox": 0.0,
            "bg_blur": False,
            "bg_color": self.bg,
            "ffmpeg_vf": "",
            "transition_in": None,
            "source_line": line,
        }

    def _new_audio_clip_dict(self, media: Dict[str, Any], track: str, role: str, line: int) -> Dict[str, Any]:
        return {
            "id": self._next_id("a"),
            "track": track,
            "role": role,
            "media_id": media["id"],
            "path": media["path"],
            "name": media["name"],
            "timeline_start": 0.0,
            "timeline_end": 0.0,
            "src_in": 0.0,
            "src_out": 0.0,
            "speed": 1.0,
            "reverse": False,
            "loop": False,
            "mute": False,
            "solo": False,
            "vol_db": 0.0,
            "vol_kf": None,
            "fade_in": 0.0,
            "fade_out": 0.0,
            "pan": 0.0,
            "duck": False,
            "duck_by": "main",
            "duck_db": -12.0,
            "normalize": False,
            "denoise": False,
            "eq": "",
            "reverb": 0.0,
            "ffmpeg_af": "",
            "source_line": line,
        }

    def _apply_common_kwargs_to_clip(
        self,
        vclip: Optional[Dict[str, Any]],
        aclip: Optional[Dict[str, Any]],
        kw: Dict[str, Any],
        flags: set[str],
    ) -> None:
        ease = str(kw.get("ease", "linear")).lower()
        if vclip is not None:
            if "pos" in kw:
                vclip["pos"] = _kf_or_scalar_pos(kw["pos"], self.width, self.height, ease=ease)
            if "scale" in kw:
                vclip["scale"] = _build_kf_prop(kw["scale"], lambda x: float(self._unwrap_num(x)), ease=ease)
            if "rot" in kw:
                vclip["rot"] = _build_kf_prop(kw["rot"], lambda x: float(self._unwrap_num(x)), ease=ease)
            if "opacity" in kw:
                vclip["opacity"] = _build_kf_prop(kw["opacity"], lambda x: max(0.0, min(1.0, float(self._unwrap_num(x)))), ease=ease)
            if "blend" in kw:
                vclip["blend"] = str(kw["blend"]).lower()
            if "radius" in kw:
                rad = float(self._unwrap_num(kw["radius"]))
                vclip["mask"] = {"shape": "rounded", "radius": rad, "feather": 0.0, "x": 0.5, "y": 0.5, "w": 1.0, "h": 1.0}
            if "bg" in kw:
                vclip["bg_color"] = str(kw["bg"])
            if "KENBURNS" in flags or kw.get("kenburns"):
                vclip["kenburns"] = True
                if vclip["scale"] == 1.0:
                    vclip["scale"] = {"kf": [[0.0, 1.0], [1.0, 1.12]], "ease": "linear"}
            if "REVERSE" in flags or kw.get("reverse"):
                vclip["reverse"] = True
            if "flip" in kw:
                fl = str(kw["flip"]).lower()
                if "h" in fl or "x" in fl:
                    vclip["flip_h"] = True
                if "v" in fl or "y" in fl:
                    vclip["flip_v"] = True
            if "crop" in kw and isinstance(kw["crop"], list) and len(kw["crop"]) == 4:
                vclip["crop"] = [float(self._unwrap_num(c)) for c in kw["crop"]]
            if "preset" in kw:
                self._apply_named_preset(str(kw["preset"]), vclip, aclip, 0)
            if self.track_defaults_stack:
                td = self.track_defaults_stack[-1]
                if vclip["opacity"] == 1.0 and td["opacity"] != 1.0:
                    vclip["opacity"] = td["opacity"]
                if vclip["blend"] == "normal" and td["blend"] != "normal":
                    vclip["blend"] = td["blend"]

        if aclip is not None:
            if "vol" in kw:
                if isinstance(kw["vol"], _TweenVal):
                    pts = [_parse_db_val(self._unwrap_num(p)) for p in kw["vol"].points]
                    aclip["vol_kf"] = [[round(i / max(1, len(pts) - 1), 4), pts[i]] for i in range(len(pts))]
                else:
                    aclip["vol_db"] = _parse_db_val(self._unwrap_num(kw["vol"]))
            if "fadein" in kw:
                aclip["fade_in"] = max(0.0, float(self._unwrap_num(kw["fadein"])))
            if "fadeout" in kw:
                aclip["fade_out"] = max(0.0, float(self._unwrap_num(kw["fadeout"])))
            if "pan" in kw:
                aclip["pan"] = max(-1.0, min(1.0, float(self._unwrap_num(kw["pan"]))))
            if "MUTE" in flags or kw.get("mute"):
                aclip["mute"] = True
            if "SOLO" in flags or kw.get("solo"):
                aclip["solo"] = True
            if "NORMALIZE" in flags or kw.get("normalize"):
                aclip["normalize"] = True
            if "DENOISE" in flags or kw.get("denoise"):
                aclip["denoise"] = True
            if "DUCK" in flags or kw.get("duck") or kw.get("duck_by"):
                aclip["duck"] = True
                if "duck_by" in kw:
                    aclip["duck_by"] = str(kw["duck_by"])
                if "duck_db" in kw:
                    aclip["duck_db"] = _parse_db_val(self._unwrap_num(kw["duck_db"]))
            if "LOOP" in flags or kw.get("loop"):
                aclip["loop"] = True
            if "REVERSE" in flags or kw.get("reverse"):
                aclip["reverse"] = True
            if "eq" in kw:
                aclip["eq"] = str(kw["eq"]).lower()
            if "reverb" in kw:
                aclip["reverb"] = float(self._unwrap_num(kw["reverb"]))
            if self.track_defaults_stack:
                td = self.track_defaults_stack[-1]
                aclip["vol_db"] += td["vol_db"]
                if td["mute"]:
                    aclip["mute"] = True
                if td["solo"]:
                    aclip["solo"] = True

    def _apply_named_preset(self, name: str, vclip: Optional[Dict[str, Any]], aclip: Optional[Dict[str, Any]], line: int) -> None:
        if name not in self.presets:
            raise ExecutionError(f"找不到预设 PRESET '{name}'", line)
        ctx = {
            "mode": "clip_modifiers",
            "vclip": vclip,
            "aclip": aclip,
            "omits": [],
            "vol_kfs": [],
            "attachments": [],
        }
        self._exec_block(self.presets[name], ctx=ctx)

    def _handle_modifier_cmd(
        self,
        cmd: str,
        raw_args: List[Any],
        kw: Dict[str, Any],
        body: List[Stmt],
        line: int,
        ctx: Dict[str, Any],
    ) -> bool:
        vclip: Optional[Dict[str, Any]] = ctx.get("vclip")
        aclip: Optional[Dict[str, Any]] = ctx.get("aclip")
        is_adj = ctx.get("mode") == "adjust_modifiers"

        if cmd == "OMIT" and not is_adj:
            args = [self._eval_expr(a) for a in raw_args]
            has_silence = any(isinstance(a, SymbolicArg) and a.symbol == "SILENCE" for a in args)
            if has_silence:
                min_dur = float(self._unwrap_num(kw.get("silence_gt", 0.45)))
                for a in args:
                    if isinstance(a, (int, float)):
                        min_dur = float(a)
                pad = float(self._unwrap_num(kw.get("pad", 0.08)))
                noise_db = _parse_db_val(self._unwrap_num(kw.get("noise", -35.0)))
                ctx["omits"].append(("silence", min_dur, pad, noise_db))
                return True
            for a in args:
                if isinstance(a, _RangeVal):
                    s = float(a.start) if a.start is not None else 0.0
                    e = float(a.end) if a.end is not None else 999999.0
                    ctx["omits"].append(("range", s, e))
                elif isinstance(a, _SpanPlusVal):
                    ctx["omits"].append(("range", a.start, a.start + a.dur))
            return True

        if cmd == "TRIM" and not is_adj:
            ts = float(self._unwrap_num(kw.get("start", 0.0)))
            te = float(self._unwrap_num(kw.get("end", 0.0)))
            if raw_args:
                ts = float(self._unwrap_num(self._eval_expr(raw_args[0])))
            if len(raw_args) >= 2:
                te = float(self._unwrap_num(self._eval_expr(raw_args[1])))
            ctx["trim_start"] = ctx.get("trim_start", 0.0) + max(0.0, ts)
            ctx["trim_end"] = ctx.get("trim_end", 0.0) + max(0.0, te)
            return True

        if cmd == "USE_PRESET":
            pname = str(self._eval_expr(raw_args[0])) if raw_args else ""
            if pname in self.presets:
                self._exec_block(self.presets[pname], ctx=ctx)
            else:
                raise ExecutionError(f"找不到预设 PRESET '{pname}'", line)
            return True

        if cmd == "COLOR" and vclip is not None:
            c = vclip["color"]
            for k_src, k_dst in (
                ("exp", "brightness"), ("brightness", "brightness"),
                ("contrast", "contrast"), ("sat", "sat"), ("saturation", "sat"),
                ("gamma", "gamma"), ("temp", "temp"), ("vignette", "vignette"),
            ):
                if k_src in kw:
                    c[k_dst] = float(self._unwrap_num(kw[k_src]))
            return True

        if cmd == "LUT" and vclip is not None:
            ref = self._eval_expr(raw_args[0]) if raw_args else kw.get("file", "")
            item = self._resolve_media_optional(ref)
            lpath = item["path"] if item else str(ref)
            strength = float(self._unwrap_num(kw.get("strength", 1.0)))
            vclip["lut"] = {"path": lpath, "strength": max(0.0, min(1.0, strength))}
            return True

        if cmd == "CHROMAKEY" and vclip is not None:
            col = str(self._eval_expr(raw_args[0])) if raw_args else str(kw.get("color", "#00B140"))
            sim = float(self._unwrap_num(kw.get("sim", kw.get("similarity", 0.25))))
            bld = float(self._unwrap_num(kw.get("blend", 0.1)))
            vclip["chromakey"] = {"color": col, "sim": sim, "blend": bld}
            return True

        if cmd == "LUMAKEY" and vclip is not None:
            vclip["lumakey"] = {
                "threshold": float(self._unwrap_num(kw.get("threshold", 0.1))),
                "tolerance": float(self._unwrap_num(kw.get("tolerance", 0.1))),
                "softness": float(self._unwrap_num(kw.get("softness", 0.1))),
            }
            return True

        if cmd == "MASK" and vclip is not None:
            shape = "rounded"
            if raw_args:
                sv = self._eval_expr(raw_args[0])
                shape = sv.symbol.lower() if isinstance(sv, SymbolicArg) else str(sv).lower()
            vclip["mask"] = {
                "shape": shape,
                "radius": float(self._unwrap_num(kw.get("radius", 16.0))),
                "feather": float(self._unwrap_num(kw.get("feather", 12.0))),
                "x": float(self._unwrap_num(kw.get("x", 0.5))),
                "y": float(self._unwrap_num(kw.get("y", 0.5))),
                "w": float(self._unwrap_num(kw.get("w", 0.7))),
                "h": float(self._unwrap_num(kw.get("h", 0.7))),
            }
            return True

        if cmd == "EFFECT" and vclip is not None:
            ef = vclip["effect"]
            for a in raw_args:
                av = self._eval_expr(a)
                if isinstance(av, str):
                    if av.lower() in ("bw", "grayscale", "mono"):
                        ef["bw"] = True
                    elif av.lower() == "invert":
                        ef["invert"] = True
            for k in ("blur", "sharpen", "grain", "shake", "mosaic"):
                if k in kw:
                    val = kw[k]
                    if isinstance(val, str):
                        ef[k] = {"light": 0.4, "medium": 0.8, "heavy": 1.4}.get(val.lower(), 0.5)
                    else:
                        ef[k] = float(self._unwrap_num(val))
            for k in ("bw", "invert"):
                if k in kw:
                    ef[k] = bool(self._unwrap_num(kw[k]))
            if "brightness" in kw:
                vclip["color"]["brightness"] = float(self._unwrap_num(kw["brightness"]))
            return True

        if cmd == "MOSAIC" and vclip is not None:
            vclip["effect"]["mosaic"] = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 16.0
            return True

        if cmd == "BG_BLUR" and vclip is not None:
            vclip["bg_blur"] = True
            return True

        if cmd == "LETTERBOX" and vclip is not None:
            if raw_args:
                rv = self._eval_expr(raw_args[0])
                if isinstance(rv, RatioExpr):
                    vclip["letterbox"] = round(rv.w / max(0.1, rv.h), 3)
                else:
                    vclip["letterbox"] = float(self._unwrap_num(rv))
            else:
                vclip["letterbox"] = 2.35
            return True

        if cmd == "FFMPEG_VF" and vclip is not None:
            if raw_args:
                vclip["ffmpeg_vf"] = str(self._eval_expr(raw_args[0]))
            return True

        if cmd == "FFMPEG_AF" and aclip is not None:
            if raw_args:
                aclip["ffmpeg_af"] = str(self._eval_expr(raw_args[0]))
            return True

        if cmd == "VOL" and not is_adj:
            val = self._eval_expr(raw_args[0]) if raw_args else 0.0
            at_spec = kw.get("at")
            if isinstance(val, _TweenVal):
                pts = [_parse_db_val(self._unwrap_num(p)) for p in val.points]
                ctx["vol_kfs"].append({"points": pts, "at": at_spec})
            elif aclip is not None:
                aclip["vol_db"] = _parse_db_val(self._unwrap_num(val))
            return True

        if cmd in ("DENOISE", "NORMALIZE", "EQ", "REVERB", "PAN", "MUTE", "DUCK") and aclip is not None:
            if cmd == "DENOISE":
                aclip["denoise"] = True
            elif cmd == "NORMALIZE":
                aclip["normalize"] = True
                if raw_args:
                    aclip["target_lufs"] = float(self._unwrap_num(self._eval_expr(raw_args[0])))
            elif cmd == "EQ":
                aclip["eq"] = str(self._eval_expr(raw_args[0])).lower() if raw_args else "voice"
            elif cmd == "REVERB":
                aclip["reverb"] = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 0.4
            elif cmd == "PAN":
                aclip["pan"] = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 0.0
            elif cmd == "MUTE":
                aclip["mute"] = True
            elif cmd == "DUCK":
                aclip["duck"] = True
            return True

        if not is_adj and cmd in ("SUB", "TEXT", "BROLL", "VIDEO", "PIC", "SFX", "AUDIO"):
            ctx["attachments"].append((cmd, raw_args, kw, body, line))
            return True

        return False

    def _resolve_at_interval(
        self,
        at_spec: Any,
        base_start: float,
        base_end: float,
        default_dur: float,
        line: int,
    ) -> Tuple[float, float]:
        """Resolve local AT clause (`AT +3s -0.2s`, `AT 0s..4s`, `AT END -1s`, `AT START`) inside [base_start, base_end]."""
        clip_dur = max(0.05, base_end - base_start)
        if not at_spec:
            return base_start, base_start + min(default_dur, clip_dur)
        items = at_spec if isinstance(at_spec, list) else [at_spec]
        if len(items) == 1:
            it = items[0]
            if isinstance(it, _RangeVal):
                s = float(it.start) if it.start is not None else 0.0
                e = float(it.end) if it.end is not None else clip_dur
                return base_start + s, base_start + max(s + 0.02, e)
            if isinstance(it, _SpanPlusVal):
                return base_start + it.start, base_start + it.start + max(0.02, it.dur)
            if isinstance(it, SymbolicArg):
                u = it.symbol.upper()
                if u == "START":
                    return base_start, base_start + default_dur
                if u == "MID":
                    mid = base_start + clip_dur * 0.5
                    return max(base_start, mid - default_dur * 0.5), mid + default_dur * 0.5
                if u == "END":
                    return max(base_start, base_end - default_dur), base_end
            off = float(self._unwrap_num(it))
            s = base_end + off if off < 0 else base_start + off
            return s, s + default_dur

        # Combined anchor + offset like [END, -0.5] or [+3.0, -0.2]
        acc = 0.0
        has_anchor = False
        for it in items:
            if isinstance(it, SymbolicArg):
                has_anchor = True
                u = it.symbol.upper()
                if u == "START":
                    acc = 0.0
                elif u == "MID":
                    acc = clip_dur * 0.5
                elif u == "END":
                    acc = clip_dur
            else:
                acc += float(self._unwrap_num(it))
        s = base_start + acc if (has_anchor or acc >= 0) else base_end + acc
        return max(0.0, s), max(0.0, s) + default_dur

    def _compile_attachments(
        self,
        attachments: List[Tuple[str, List[Any], Dict[str, Any], List[Stmt], int]],
        parent_start: float,
        parent_end: float,
        parent_z: int,
    ) -> None:
        clip_dur = max(0.05, parent_end - parent_start)
        # First count sequential un-timed SUB items to distribute duration intuitively
        untimed_subs = [
            idx for idx, (c, _ra, kw, _bd, _ln) in enumerate(attachments)
            if c == "SUB" and "at" not in kw and "dur" not in kw
        ]
        sub_cursor = parent_start
        auto_sub_dur = clip_dur / max(1, len(untimed_subs))

        for idx, (c, rargs, akw, abody, aline) in enumerate(attachments):
            if c in ("SUB", "TEXT"):
                text = str(self._eval_expr(rargs[0])) if rargs else ""
                st_name = str(akw.get("style", "caption" if c == "SUB" else "title"))
                style = copy.deepcopy(self.styles.get(st_name, _default_style()))
                explicit_dur = float(self._unwrap_num(akw["dur"])) if "dur" in akw else None
                if "at" in akw:
                    d_fallback = explicit_dur if explicit_dur is not None else (2.5 if c == "TEXT" else clip_dur)
                    s_t, e_t = self._resolve_at_interval(akw["at"], parent_start, parent_end, d_fallback, aline)
                    if explicit_dur is not None and not isinstance(akw["at"][0], (_RangeVal, _SpanPlusVal)):
                        e_t = s_t + explicit_dur
                elif c == "SUB":
                    d = explicit_dur if explicit_dur is not None else auto_sub_dur
                    s_t = sub_cursor
                    e_t = min(parent_end, s_t + d) if explicit_dur is None else s_t + d
                    sub_cursor = e_t
                else:
                    s_t = parent_start
                    e_t = parent_start + (explicit_dur if explicit_dur is not None else clip_dur)

                ease = str(akw.get("ease", "linear")).lower()
                sub_obj = {
                    "id": self._next_id("s"),
                    "track": "S1",
                    "kind": c.lower(),
                    "text": text,
                    "timeline_start": round(s_t, 4),
                    "timeline_end": round(max(s_t + 0.05, e_t), 4),
                    "font": str(akw.get("font", style["font"])),
                    "size": int(float(self._unwrap_num(akw.get("size", style["size"])))),
                    "color": str(akw.get("color", style["color"])),
                    "stroke": float(self._unwrap_num(akw.get("stroke", style["stroke"]))),
                    "stroke_color": str(akw.get("stroke_color", style["stroke_color"])),
                    "bg": str(akw.get("bg", style["bg"])),
                    "pos": _kf_or_scalar_pos(akw.get("pos", style["pos"]), self.width, self.height, ease=ease),
                    "opacity": _build_kf_prop(akw.get("opacity", 1.0), lambda x: max(0.0, min(1.0, float(self._unwrap_num(x)))), ease=ease),
                    "anim": str(akw.get("anim", style.get("anim", "fade"))).lower(),
                    "source_line": aline,
                }
                self.subtitles.append(sub_obj)
                self._record_snap(aline, s_t, sub_obj["timeline_end"], "S1", sub_obj["id"], f"{c}: {text[:16]}")
                continue

            if c in ("BROLL", "VIDEO", "PIC"):
                if not rargs:
                    raise ExecutionError(f"{c} 缺少素材参数", aline)
                media = self._resolve_media_or_raise(rargs[0], aline)
                mdur = media["duration"] if media["duration"] > 0 else clip_dur
                s_in, s_out, fl = self._parse_clip_source_window(rargs, akw, mdur, aline)
                raw_d = s_out - s_in
                speed = _parse_speed_val(akw.get("speed", 1.0))
                if "fit" in akw:
                    target_d = max(0.05, float(self._unwrap_num(akw["fit"])))
                    speed = raw_d / target_d
                out_d = raw_d / speed
                s_t, e_t = self._resolve_at_interval(akw.get("at"), parent_start, parent_end, out_d, aline)
                actual_d = max(0.04, e_t - s_t)
                if media["kind"] == "video":
                    s_out = min(mdur, s_in + actual_d * speed) if mdur > 0 else (s_in + actual_d * speed)
                vc = self._new_video_clip_dict(media, "V2", parent_z + 1, aline)
                vc["timeline_start"] = round(s_t, 4)
                vc["timeline_end"] = round(s_t + actual_d, 4)
                vc["src_in"] = round(s_in, 4)
                vc["src_out"] = round(s_out, 4)
                vc["speed"] = round(speed, 4)
                self._apply_common_kwargs_to_clip(vc, None, akw, fl)
                if abody:
                    mctx = {"mode": "clip_modifiers", "vclip": vc, "aclip": None, "omits": [], "vol_kfs": [], "attachments": []}
                    self._exec_block(abody, ctx=mctx)
                self.video_clips.append(vc)
                if c in ("VIDEO",) and media.get("has_audio") and "MUTE" not in fl and not akw.get("mute"):
                    ac = self._new_audio_clip_dict(media, "A2", "voice", aline)
                    ac["timeline_start"] = vc["timeline_start"]
                    ac["timeline_end"] = vc["timeline_end"]
                    ac["src_in"] = vc["src_in"]
                    ac["src_out"] = vc["src_out"]
                    ac["speed"] = vc["speed"]
                    self._apply_common_kwargs_to_clip(None, ac, akw, fl)
                    self.audio_clips.append(ac)
                self._record_snap(aline, s_t, vc["timeline_end"], "V2", vc["id"], f"{c} {media['stem']}")
                continue

            if c in ("SFX", "AUDIO"):
                if not rargs:
                    raise ExecutionError(f"{c} 缺少音频素材参数", aline)
                media = self._resolve_media_or_raise(rargs[0], aline)
                mdur = media["duration"] if media["duration"] > 0 else 2.0
                s_in, s_out, fl = self._parse_clip_source_window(rargs, akw, mdur, aline)
                speed = _parse_speed_val(akw.get("speed", 1.0))
                out_d = (s_out - s_in) / speed
                s_t, e_t = self._resolve_at_interval(akw.get("at"), parent_start, parent_end, out_d, aline)
                actual_d = max(0.04, e_t - s_t)
                ac = self._new_audio_clip_dict(media, "A2" if c == "SFX" else "A3", c.lower(), aline)
                ac["timeline_start"] = round(s_t, 4)
                ac["timeline_end"] = round(s_t + actual_d, 4)
                ac["src_in"] = round(s_in, 4)
                ac["src_out"] = round(min(mdur, s_in + actual_d * speed) if mdur > 0 else (s_in + actual_d * speed), 4)
                ac["speed"] = round(speed, 4)
                self._apply_common_kwargs_to_clip(None, ac, akw, fl)
                if abody:
                    mctx = {"mode": "clip_modifiers", "vclip": None, "aclip": ac, "omits": [], "vol_kfs": [], "attachments": []}
                    self._exec_block(abody, ctx=mctx)
                    if mctx["vol_kfs"]:
                        self._apply_vol_kfs_to_audio(mctx["vol_kfs"], [ac], ac["timeline_start"], ac["timeline_end"], aline)
                self.audio_clips.append(ac)
                self._record_snap(aline, s_t, ac["timeline_end"], ac["track"], ac["id"], f"{c} {media['stem']}")

    def _instantiate_sequence(self, seq_name: str, kw: Dict[str, Any], body: List[Stmt], line: int) -> None:
        sub_ir = self.sequences[seq_name]
        seq_dur = float(sub_ir["duration"])
        base_t = self.cursor_t
        v_id_first = ""
        for vc in sub_ir["video_clips"]:
            nc = copy.deepcopy(vc)
            nc["id"] = self._next_id("v")
            if not v_id_first:
                v_id_first = nc["id"]
            nc["timeline_start"] = round(base_t + vc["timeline_start"], 4)
            nc["timeline_end"] = round(base_t + vc["timeline_end"], 4)
            nc["z"] = self.base_z + vc["z"]
            self._apply_common_kwargs_to_clip(nc, None, kw, set())
            self.video_clips.append(nc)
        for ac in sub_ir["audio_clips"]:
            na = copy.deepcopy(ac)
            na["id"] = self._next_id("a")
            na["timeline_start"] = round(base_t + ac["timeline_start"], 4)
            na["timeline_end"] = round(base_t + ac["timeline_end"], 4)
            self._apply_common_kwargs_to_clip(None, na, kw, set())
            self.audio_clips.append(na)
        for sc in sub_ir["subtitles"]:
            ns = copy.deepcopy(sc)
            ns["id"] = self._next_id("s")
            ns["timeline_start"] = round(base_t + sc["timeline_start"], 4)
            ns["timeline_end"] = round(base_t + sc["timeline_end"], 4)
            self.subtitles.append(ns)
        self.cursor_t = base_t + seq_dur
        if body:
            mctx = {"mode": "clip_modifiers", "vclip": None, "aclip": None, "omits": [], "vol_kfs": [], "attachments": []}
            self._exec_block(body, ctx=mctx)
            self._compile_attachments(mctx["attachments"], base_t, self.cursor_t, self.base_z)
        self._record_snap(line, base_t, self.cursor_t, self.active_track, v_id_first, f"SEQ {seq_name}")

    def _handle_clip(self, raw_args: List[Any], kw: Dict[str, Any], body: List[Stmt], line: int) -> None:
        if not raw_args:
            raise ExecutionError("CLIP 缺少素材名或嵌套序列名", line)
        first_val = self._eval_expr(raw_args[0])
        if isinstance(first_val, str) and first_val in self.sequences:
            self._instantiate_sequence(first_val, kw, body, line)
            return

        media = self._resolve_media_or_raise(first_val, line)
        mdur = media["duration"] if media["duration"] > 0 else 5.0
        src_in, src_out, flags = self._parse_clip_source_window(raw_args, kw, mdur, line)

        # Collect modifiers and OMITs from optional { ... } block
        proto_v = self._new_video_clip_dict(media, self.active_track, self.base_z, line)
        proto_a = self._new_audio_clip_dict(media, "A1", "main", line) if media.get("has_audio") else None
        self._apply_common_kwargs_to_clip(proto_v, proto_a, kw, flags)

        mctx: Dict[str, Any] = {
            "mode": "clip_modifiers",
            "vclip": proto_v,
            "aclip": proto_a,
            "omits": [],
            "vol_kfs": [],
            "trim_start": 0.0,
            "trim_end": 0.0,
            "attachments": [],
        }
        if body:
            self._exec_block(body, ctx=mctx)

        src_in += mctx["trim_start"]
        src_out -= mctx["trim_end"]
        if src_out <= src_in:
            raise ExecutionError("CLIP 经过 TRIM 后剩余时长 <= 0", line)

        omit_ranges: List[Tuple[float, float]] = []
        raw_span = src_out - src_in
        for item in mctx["omits"]:
            if item[0] == "silence":
                _, min_dur, pad, noise_db = item
                if media.get("has_audio"):
                    silences = self.hub.detect_silence(media["path"], noise_db=noise_db, min_dur=min_dur, total_duration=mdur)
                    for s0, s1 in silences:
                        if s1 - pad > s0 + pad + 0.05:
                            omit_ranges.append((s0 + pad, s1 - pad))
            else:
                _, o0, o1 = item
                # Forgive clip-local omit ranges if completely below src_in
                if o1 <= raw_span and o0 >= 0.0 and o1 < src_in:
                    omit_ranges.append((src_in + o0, src_in + o1))
                else:
                    omit_ranges.append((o0, o1))

        kept_segments = _subtract_intervals(src_in, src_out, omit_ranges)
        if not kept_segments:
            raise ExecutionError("CLIP 经过 OMIT 切除后没有剩余画面", line)

        total_src_kept = sum(b - a for a, b in kept_segments)
        speed = _parse_speed_val(kw.get("speed", 1.0))
        if "fit" in kw:
            target_d = max(0.05, float(self._unwrap_num(kw["fit"])))
            speed = total_src_kept / target_d

        # Handle pending transition / J-Cut / L-Cut against previous clip on active_track
        pending = self.pending_transition
        self.pending_transition = None
        prev_v = next((c for c in reversed(self.video_clips) if c["track"] == self.active_track), None)
        prev_a = next((a for a in reversed(self.audio_clips) if a["role"] == "main"), None)

        first_seg_out_dur = (kept_segments[0][1] - kept_segments[0][0]) / speed
        xfade_overlap = 0.0
        jcut_lead = 0.0
        lcut_tail = 0.0

        if pending is not None:
            pk = pending["kind"]
            pd = pending["duration"]
            if pk == "xfade" and prev_v is not None:
                prev_dur = prev_v["timeline_end"] - prev_v["timeline_start"]
                xfade_overlap = min(pd, prev_dur * 0.48, first_seg_out_dur * 0.48)
                self.cursor_t = max(0.0, prev_v["timeline_end"] - xfade_overlap)
            elif pk == "jcut":
                jcut_lead = min(pd, self.cursor_t)
            elif pk == "lcut" and prev_a is not None:
                lcut_tail = pd

        clip_tl_start = self.cursor_t
        first_v_id = ""
        created_audio_pieces: List[Dict[str, Any]] = []

        for idx, (seg_in, seg_out) in enumerate(kept_segments):
            seg_dur = (seg_out - seg_in) / speed
            seg_start = self.cursor_t
            seg_end = seg_start + seg_dur

            vc = copy.deepcopy(proto_v)
            vc["id"] = self._next_id("v")
            if not first_v_id:
                first_v_id = vc["id"]
            vc["timeline_start"] = round(seg_start, 4)
            vc["timeline_end"] = round(seg_end, 4)
            vc["src_in"] = round(seg_in, 4)
            vc["src_out"] = round(seg_out, 4)
            vc["speed"] = round(speed, 4)
            if idx == 0 and xfade_overlap > 0.01 and pending is not None:
                vc["transition_in"] = {"type": pending["type"], "duration": round(xfade_overlap, 4)}
            self.video_clips.append(vc)

            if proto_a is not None and not proto_a["mute"]:
                ac = copy.deepcopy(proto_a)
                ac["id"] = self._next_id("a")
                a_start = seg_start
                a_src_in = seg_in
                if idx == 0 and jcut_lead > 0.02:
                    a_start = max(0.0, seg_start - jcut_lead)
                    actual_lead = seg_start - a_start
                    if a_src_in >= actual_lead * speed:
                        a_src_in -= actual_lead * speed
                    ac["fade_in"] = max(ac["fade_in"], min(0.25, actual_lead * 0.5))
                    # Trim previous main audio so it doesn't collide abruptly if overlapping
                    if prev_a is not None and prev_a["timeline_end"] > a_start:
                        prev_a["fade_out"] = max(prev_a["fade_out"], min(0.25, prev_a["timeline_end"] - a_start))
                if idx == 0 and xfade_overlap > 0.01:
                    ac["fade_in"] = max(ac["fade_in"], xfade_overlap)
                    if prev_a is not None:
                        prev_a["fade_out"] = max(prev_a["fade_out"], xfade_overlap)
                ac["timeline_start"] = round(a_start, 4)
                ac["timeline_end"] = round(seg_end, 4)
                ac["src_in"] = round(a_src_in, 4)
                ac["src_out"] = round(seg_out, 4)
                ac["speed"] = round(speed, 4)
                self.audio_clips.append(ac)
                created_audio_pieces.append(ac)

            self.cursor_t = seg_end

        if lcut_tail > 0.02 and prev_a is not None:
            prev_media = self.hub.get_item(prev_a["media_id"])
            avail = max(0.0, (prev_media["duration"] - prev_a["src_out"]) / max(0.05, prev_a["speed"])) if prev_media and prev_media["duration"] > 0 else lcut_tail
            ext = min(lcut_tail, avail) if avail > 0.05 else 0.0
            if ext > 0.02:
                prev_a["timeline_end"] = round(prev_a["timeline_end"] + ext, 4)
                prev_a["src_out"] = round(prev_a["src_out"] + ext * prev_a["speed"], 4)
                prev_a["fade_out"] = max(prev_a["fade_out"], min(0.4, ext * 0.65))

        clip_tl_end = self.cursor_t

        # Map block-level VOL A -> B curves onto created audio clips
        if mctx["vol_kfs"] and created_audio_pieces:
            self._apply_vol_kfs_to_audio(mctx["vol_kfs"], created_audio_pieces, clip_tl_start, clip_tl_end, line)

        # Compile attached SUB / TEXT / BROLL / SFX
        if mctx["attachments"]:
            self._compile_attachments(mctx["attachments"], clip_tl_start, clip_tl_end, proto_v["z"])

        self._record_snap(
            line,
            clip_tl_start,
            clip_tl_end,
            self.active_track,
            first_v_id,
            f"CLIP {media['stem']} ({clip_tl_start:.2f}s..{clip_tl_end:.2f}s)",
        )

    def _handle_hold(self, raw_args: List[Any], kw: Dict[str, Any], body: List[Stmt], line: int) -> None:
        dur = float(self._unwrap_num(self._eval_expr(raw_args[0]))) if raw_args else 2.0
        dur = max(0.05, dur)
        prev_v = next((c for c in reversed(self.video_clips) if c["track"] == self.active_track), None)
        use_solid = ("bg" in kw) or (prev_v is None) or (prev_v.get("kind") == "solid")
        if not use_solid and prev_v is not None:
            media = self.hub.get_item(prev_v["media_id"])
            vc = self._new_video_clip_dict(media, self.active_track, self.base_z, line)
            frame_step = 1.0 / max(1.0, self.fps)
            vc["src_out"] = prev_v["src_out"]
            vc["src_in"] = max(0.0, prev_v["src_out"] - frame_step)
            vc["freeze"] = True
        else:
            vc = self._new_video_clip_dict(None, self.active_track, self.base_z, line)
            vc["kind"] = "solid"
            vc["bg_color"] = str(kw.get("bg", self.bg))

        t0 = self.cursor_t
        t1 = t0 + dur
        vc["timeline_start"] = round(t0, 4)
        vc["timeline_end"] = round(t1, 4)
        self._apply_common_kwargs_to_clip(vc, None, kw, set())

        mctx: Dict[str, Any] = {"mode": "clip_modifiers", "vclip": vc, "aclip": None, "omits": [], "vol_kfs": [], "attachments": []}
        if body:
            self._exec_block(body, ctx=mctx)
        self.video_clips.append(vc)
        self.cursor_t = t1
        if mctx["attachments"]:
            self._compile_attachments(mctx["attachments"], t0, t1, vc["z"])
        self._record_snap(line, t0, t1, self.active_track, vc["id"], f"HOLD {dur:.2f}s")

    def _resolve_range_pair(self, raw_args: List[Any], line: int, cmd_label: str) -> Tuple[float, float]:
        if len(raw_args) == 1:
            rv = self._eval_expr(raw_args[0])
            if isinstance(rv, _RangeVal):
                t0 = self._resolve_time_or_marker(rv.start, line) if rv.start is not None else 0.0
                t1 = self._resolve_time_or_marker(rv.end, line) if rv.end is not None else self.cursor_t
            elif isinstance(rv, _SpanPlusVal):
                t0 = rv.start
                t1 = rv.start + rv.dur
            else:
                raise ExecutionError(f"{cmd_label} 需要时间区间或两个标记，例如 {cmd_label} \"M1\" TO \"M2\" 或 {cmd_label} 0:30..1:15", line)
        elif len(raw_args) >= 2:
            t0 = self._resolve_time_or_marker(raw_args[0], line)
            t1 = self._resolve_time_or_marker(raw_args[1], line)
        else:
            raise ExecutionError(f"{cmd_label} 缺少起止点", line)
        if t1 < t0:
            t0, t1 = t1, t0
        return max(0.0, t0), max(0.0, t1)

    def _ripple_delete_interval(self, t0: float, t1: float, keep_boundary_markers: bool = False) -> None:
        if t1 <= t0 + 1e-4:
            return
        delta = t1 - t0

        def _ripple_clip_list(clips: List[Dict[str, Any]], has_src: bool) -> List[Dict[str, Any]]:
            out: List[Dict[str, Any]] = []
            for c in clips:
                cs, ce = c["timeline_start"], c["timeline_end"]
                if ce <= t0 + 1e-4:
                    out.append(c)
                elif cs >= t1 - 1e-4:
                    c["timeline_start"] = round(cs - delta, 4)
                    c["timeline_end"] = round(ce - delta, 4)
                    out.append(c)
                elif cs < t0 and ce > t1:
                    left = copy.deepcopy(c)
                    left["timeline_end"] = round(t0, 4)
                    if has_src:
                        left["src_out"] = round(left["src_in"] + (t0 - cs) * left.get("speed", 1.0), 4)
                    right = copy.deepcopy(c)
                    right["id"] = self._next_id(c["id"][0])
                    right["timeline_start"] = round(t0, 4)
                    right["timeline_end"] = round(ce - delta, 4)
                    if has_src:
                        right["src_in"] = round(c["src_in"] + (t1 - cs) * c.get("speed", 1.0), 4)
                    out.append(left)
                    out.append(right)
                elif cs < t0 < ce <= t1:
                    c["timeline_end"] = round(t0, 4)
                    if has_src:
                        c["src_out"] = round(c["src_in"] + (t0 - cs) * c.get("speed", 1.0), 4)
                    out.append(c)
                elif t0 <= cs < t1 < ce:
                    cut_amt = t1 - cs
                    c["timeline_start"] = round(t0, 4)
                    c["timeline_end"] = round(ce - delta, 4)
                    if has_src:
                        c["src_in"] = round(c["src_in"] + cut_amt * c.get("speed", 1.0), 4)
                    out.append(c)
            return out

        self.video_clips = _ripple_clip_list(self.video_clips, True)
        self.audio_clips = _ripple_clip_list(self.audio_clips, True)
        self.subtitles = _ripple_clip_list(self.subtitles, False)
        self.adjustments = _ripple_clip_list(self.adjustments, False)

        new_markers: List[Dict[str, Any]] = []
        self.marker_map.clear()
        for m in self.markers:
            mt = m["time"]
            if keep_boundary_markers:
                if t0 + 1e-3 < mt < t1 - 1e-3:
                    continue
                if mt >= t1 - 1e-3:
                    mt = round(max(0.0, mt - delta), 4)
            else:
                if t0 <= mt <= t1:
                    continue
                if mt > t1:
                    mt = round(max(0.0, mt - delta), 4)
            nm = {**m, "time": mt}
            new_markers.append(nm)
            self.marker_map[nm["name"]] = mt
        self.markers = new_markers
        if self.cursor_t > t1:
            self.cursor_t = max(0.0, self.cursor_t - delta)
        elif self.cursor_t > t0:
            self.cursor_t = t0

    def _handle_cut_range(self, raw_args: List[Any], line: int) -> None:
        t0, t1 = self._resolve_range_pair(raw_args, line, "DISCARD")
        self._ripple_delete_interval(t0, t1, keep_boundary_markers=False)
        self._record_snap(line, t0, t0, self.active_track, "", f"DISCARD {t0:.2f}s..{t1:.2f}s")

    def _handle_keep_range(self, raw_args: List[Any], line: int) -> None:
        t0, t1 = self._resolve_range_pair(raw_args, line, "KEEP")
        if t1 <= t0 + 1e-3:
            return
        max_end = max(
            [self.cursor_t]
            + [c["timeline_end"] for c in self.video_clips]
            + [a["timeline_end"] for a in self.audio_clips]
            + [s["timeline_end"] for s in self.subtitles],
            default=t1,
        )
        if max_end > t1 + 1e-3:
            self._ripple_delete_interval(t1, max_end + 1.0, keep_boundary_markers=True)
        if t0 > 1e-3:
            self._ripple_delete_interval(0.0, t0, keep_boundary_markers=True)
        self._record_snap(line, 0.0, max(0.0, t1 - t0), self.active_track, "", f"KEEP {t0:.2f}s..{t1:.2f}s")

    def _handle_track_sub(self, raw_args: List[Any], kw: Dict[str, Any], line: int) -> None:
        if len(raw_args) >= 2:
            tr_name = str(self._eval_expr(raw_args[0]))
            ref_expr = raw_args[1]
        elif len(raw_args) == 1:
            tr_name = "S1"
            ref_expr = raw_args[0]
        else:
            raise ExecutionError("TRACK_SUB 缺少字幕文件参数", line)

        media = self._resolve_media_or_raise(ref_expr, line)
        events = parse_subtitle_file(media["path"])
        if not events:
            raise ExecutionError(f"字幕文件为空或无法解析: {media['name']}", line)
        st_name = str(kw.get("style", "caption"))
        style = copy.deepcopy(self.styles.get(st_name, _default_style()))
        shift = float(self._unwrap_num(kw.get("shift", 0.0)))
        span = self.span_stack[-1] if self.span_stack else None

        for ev in events:
            s_t = ev["start"] + shift
            e_t = ev["end"] + shift
            if span is not None:
                if e_t <= span[0] or s_t >= span[1]:
                    continue
                s_t = max(span[0], s_t)
                e_t = min(span[1], e_t)
            if e_t <= max(0.0, s_t):
                continue
            self.subtitles.append({
                "id": self._next_id("s"),
                "track": tr_name,
                "kind": "sub",
                "text": ev["text"],
                "timeline_start": round(max(0.0, s_t), 4),
                "timeline_end": round(e_t, 4),
                "font": str(kw.get("font", style["font"])),
                "size": int(float(self._unwrap_num(kw.get("size", style["size"])))),
                "color": str(kw.get("color", style["color"])),
                "stroke": float(self._unwrap_num(kw.get("stroke", style["stroke"]))),
                "stroke_color": str(kw.get("stroke_color", style["stroke_color"])),
                "bg": str(kw.get("bg", style["bg"])),
                "pos": _kf_or_scalar_pos(kw.get("pos", style["pos"]), self.width, self.height),
                "opacity": 1.0,
                "anim": str(kw.get("anim", style.get("anim", "none"))).lower(),
                "source_line": line,
            })
        self._record_snap(line, events[0]["start"] + shift, events[-1]["end"] + shift, tr_name, "", f"TRACK_SUB {media['stem']} ({len(events)}条)")

    def _handle_track_audio(self, raw_args: List[Any], kw: Dict[str, Any], line: int) -> None:
        if len(raw_args) >= 2 and isinstance(self._eval_expr(raw_args[0]), str) and self._resolve_media_optional(raw_args[0]) is None:
            tr_name = str(self._eval_expr(raw_args[0]))
            media_arg = raw_args[1]
            rest_idx = 2
        elif raw_args:
            tr_name = "A3"
            media_arg = raw_args[0]
            rest_idx = 1
        else:
            raise ExecutionError("TRACK_AUDIO 缺少音频素材参数", line)

        media = self._resolve_media_or_raise(media_arg, line)
        mdur = media["duration"] if media["duration"] > 0 else 10.0
        sub_args = [media_arg] + raw_args[rest_idx:]
        s_in, s_out, fl = self._parse_clip_source_window(sub_args, kw, mdur, line)
        ac = self._new_audio_clip_dict(media, tr_name, "track", line)
        self._apply_common_kwargs_to_clip(None, ac, kw, fl)
        ac["src_in"] = round(s_in, 4)
        ac["src_out"] = round(s_out, 4)

        if self.span_stack:
            t0, t1 = self.span_stack[-1]
            ac["timeline_start"] = round(t0, 4)
            ac["timeline_end"] = round(t1, 4)
            if not ac["loop"]:
                ac["src_out"] = round(min(mdur, s_in + (t1 - t0)), 4)
                ac["timeline_end"] = round(t0 + (ac["src_out"] - s_in), 4)
            self.audio_clips.append(ac)
        elif ac["loop"]:
            ac["timeline_start"] = round(self.cursor_t, 4)
            self.deferred_fullspan_audio.append(ac)
        else:
            ac["timeline_start"] = round(self.cursor_t, 4)
            ac["timeline_end"] = round(self.cursor_t + (s_out - s_in), 4)
            self.audio_clips.append(ac)
        self._record_snap(line, ac["timeline_start"], ac.get("timeline_end", ac["timeline_start"]), tr_name, ac["id"], f"TRACK_AUDIO {media['stem']}")

    def _handle_track_video(self, raw_args: List[Any], kw: Dict[str, Any], line: int) -> None:
        if len(raw_args) >= 2 and isinstance(self._eval_expr(raw_args[0]), str) and self._resolve_media_optional(raw_args[0]) is None:
            tr_name = str(self._eval_expr(raw_args[0]))
            media_arg = raw_args[1]
            rest_idx = 2
        elif raw_args:
            tr_name = "V3"
            media_arg = raw_args[0]
            rest_idx = 1
        else:
            raise ExecutionError("TRACK_VIDEO 缺少视频/图片素材参数", line)

        media = self._resolve_media_or_raise(media_arg, line)
        mdur = media["duration"] if media["duration"] > 0 else 10.0
        sub_args = [media_arg] + raw_args[rest_idx:]
        s_in, s_out, fl = self._parse_clip_source_window(sub_args, kw, mdur, line)
        vc = self._new_video_clip_dict(media, tr_name, int(kw.get("z", self.base_z + 2)), line)
        self._apply_common_kwargs_to_clip(vc, None, kw, fl)
        vc["src_in"] = round(s_in, 4)
        vc["src_out"] = round(s_out, 4)

        if self.span_stack:
            t0, t1 = self.span_stack[-1]
            vc["timeline_start"] = round(t0, 4)
            vc["timeline_end"] = round(t1, 4)
            self.video_clips.append(vc)
        elif media["kind"] == "image" or "LOOP" in fl or kw.get("loop"):
            vc["timeline_start"] = round(self.cursor_t, 4)
            self.deferred_fullspan_video.append(vc)
        else:
            vc["timeline_start"] = round(self.cursor_t, 4)
            vc["timeline_end"] = round(self.cursor_t + (s_out - s_in), 4)
            self.video_clips.append(vc)
        self._record_snap(line, vc["timeline_start"], vc.get("timeline_end", vc["timeline_start"]), tr_name, vc["id"], f"TRACK_VIDEO {media['stem']}")

    def _handle_adjust(self, raw_args: List[Any], kw: Dict[str, Any], body: List[Stmt], line: int) -> None:
        dummy_v = self._new_video_clip_dict(None, "ADJ", 99, line)
        mctx: Dict[str, Any] = {"mode": "adjust_modifiers", "vclip": dummy_v, "aclip": None}
        if body:
            self._exec_block(body, ctx=mctx)

        adj_obj = {
            "id": self._next_id("adj"),
            "timeline_start": 0.0,
            "timeline_end": 0.0,
            "color": dummy_v["color"],
            "lut": dummy_v["lut"],
            "effect": dummy_v["effect"],
            "letterbox": dummy_v["letterbox"],
            "source_line": line,
        }

        if len(raw_args) >= 2:
            t0 = self._resolve_time_or_marker(raw_args[0], line)
            t1 = self._resolve_time_or_marker(raw_args[1], line)
            adj_obj["timeline_start"] = round(min(t0, t1), 4)
            adj_obj["timeline_end"] = round(max(t0, t1), 4)
            self.adjustments.append(adj_obj)
        elif len(raw_args) == 1 and isinstance(self._eval_expr(raw_args[0]), _RangeVal):
            rv = self._eval_expr(raw_args[0])
            t0 = float(rv.start) if rv.start is not None else 0.0
            if rv.end is None:
                adj_obj["timeline_start"] = round(t0, 4)
                self.deferred_fullspan_adjust.append(adj_obj)
            else:
                adj_obj["timeline_start"] = round(t0, 4)
                adj_obj["timeline_end"] = round(float(rv.end), 4)
                self.adjustments.append(adj_obj)
        elif self.span_stack:
            t0, t1 = self.span_stack[-1]
            adj_obj["timeline_start"] = round(t0, 4)
            adj_obj["timeline_end"] = round(t1, 4)
            self.adjustments.append(adj_obj)
        else:
            adj_obj["timeline_start"] = 0.0
            self.deferred_fullspan_adjust.append(adj_obj)

        self._record_snap(line, adj_obj["timeline_start"], adj_obj.get("timeline_end", adj_obj["timeline_start"]), "ADJ", adj_obj["id"], "ADJUST 调整图层")

    def _apply_vol_kfs_to_audio(
        self,
        vol_kfs: List[Dict[str, Any]],
        audio_pieces: List[Dict[str, Any]],
        base_start: float,
        base_end: float,
        line: int,
    ) -> None:
        span_dur = max(0.05, base_end - base_start)
        for vk in vol_kfs:
            s_t, e_t = self._resolve_at_interval(vk["at"], base_start, base_end, span_dur, line)
            pts = vk["points"]
            n = len(pts)
            for ac in audio_pieces:
                a0, a1 = ac["timeline_start"], ac["timeline_end"]
                adur = max(0.01, a1 - a0)
                kf_list = ac["vol_kf"] or []
                for i, dbv in enumerate(pts):
                    t_abs = s_t + (e_t - s_t) * (i / max(1, n - 1))
                    t_norm = max(0.0, min(1.0, (t_abs - a0) / adur))
                    kf_list.append([round(t_norm, 4), dbv])
                kf_list.sort(key=lambda x: x[0])
                ac["vol_kf"] = kf_list

    def _handle_overlay_or_standalone(
        self,
        cmd: str,
        raw_args: List[Any],
        kw: Dict[str, Any],
        body: List[Stmt],
        line: int,
    ) -> None:
        if cmd == "BGM":
            if not raw_args:
                raise ExecutionError("BGM 缺少音频素材参数", line)
            media = self._resolve_media_or_raise(raw_args[0], line)
            mdur = media["duration"] if media["duration"] > 0 else 10.0
            has_explicit_end = False
            s_in, s_out = 0.0, mdur
            flags: set[str] = set()
            for a in raw_args[1:]:
                v = self._eval_expr(a)
                if isinstance(v, SymbolicArg):
                    flags.add(v.symbol.upper())
                elif isinstance(v, _RangeVal):
                    s_in = float(v.start) if v.start is not None else 0.0
                    if v.end is not None:
                        s_out = min(mdur, float(v.end))
                        has_explicit_end = True
                elif isinstance(v, _SpanPlusVal):
                    s_in = v.start
                    s_out = min(mdur, s_in + v.dur)
                    has_explicit_end = True
            ac = self._new_audio_clip_dict(media, "BGM", "bgm", line)
            ac["src_in"] = round(s_in, 4)
            ac["src_out"] = round(s_out, 4)
            ac["loop"] = True
            self._apply_common_kwargs_to_clip(None, ac, kw, flags)
            mctx = {"mode": "clip_modifiers", "vclip": None, "aclip": ac, "omits": [], "vol_kfs": [], "attachments": []}
            if body:
                self._exec_block(body, ctx=mctx)
            if self.span_stack:
                t0, t1 = self.span_stack[-1]
                ac["timeline_start"] = round(t0, 4)
                ac["timeline_end"] = round(t1, 4)
                if mctx["vol_kfs"]:
                    self._apply_vol_kfs_to_audio(mctx["vol_kfs"], [ac], t0, t1, line)
                self.audio_clips.append(ac)
            elif has_explicit_end:
                ac["timeline_start"] = round(self.cursor_t, 4)
                ac["timeline_end"] = round(self.cursor_t + (s_out - s_in), 4)
                if mctx["vol_kfs"]:
                    self._apply_vol_kfs_to_audio(mctx["vol_kfs"], [ac], ac["timeline_start"], ac["timeline_end"], line)
                self.audio_clips.append(ac)
            else:
                ac["timeline_start"] = round(self.cursor_t, 4)
                if mctx["vol_kfs"]:
                    ac["_pending_vol_kfs"] = (mctx["vol_kfs"], line)
                self.deferred_fullspan_audio.append(ac)
            self._record_snap(line, ac["timeline_start"], ac.get("timeline_end", ac["timeline_start"]), "BGM", ac["id"], f"BGM {media['stem']}")
            return

        # Standalone SUB / TEXT / BROLL / VIDEO / PIC / SFX / AUDIO anchored at current cursor_t (or FROM..TO)
        base_start = self.span_stack[-1][0] if self.span_stack else self.cursor_t
        base_end = self.span_stack[-1][1] if self.span_stack else (self.cursor_t + float(self._unwrap_num(kw.get("dur", 3.0))))
        self._compile_attachments([(cmd, raw_args, kw, body, line)], base_start, base_end, self.base_z)

    def _finalize(self) -> None:
        max_t = self.cursor_t
        for c in self.video_clips:
            max_t = max(max_t, c["timeline_end"])
        for a in self.audio_clips:
            max_t = max(max_t, a["timeline_end"])
        for s in self.subtitles:
            max_t = max(max_t, s["timeline_end"])
        total_dur = max(0.1, round(max_t, 4))

        for ac in self.deferred_fullspan_audio:
            ac["timeline_end"] = max(ac["timeline_start"] + 0.1, total_dur)
            pending_vk = ac.pop("_pending_vol_kfs", None)
            if pending_vk:
                vk_list, vk_line = pending_vk
                self._apply_vol_kfs_to_audio(vk_list, [ac], ac["timeline_start"], ac["timeline_end"], vk_line)
            self.audio_clips.append(ac)
        for vc in self.deferred_fullspan_video:
            vc["timeline_end"] = max(vc["timeline_start"] + 0.1, total_dur)
            self.video_clips.append(vc)
        for adj in self.deferred_fullspan_adjust:
            adj["timeline_end"] = max(adj["timeline_start"] + 0.1, total_dur)
            self.adjustments.append(adj)

    def _build_ir(self, elapsed_ms: float) -> Dict[str, Any]:
        all_end = [self.cursor_t]
        all_end.extend(c["timeline_end"] for c in self.video_clips)
        all_end.extend(a["timeline_end"] for a in self.audio_clips)
        all_end.extend(s["timeline_end"] for s in self.subtitles)
        duration = round(max(all_end, default=0.0), 4)

        media_used_map: Dict[str, Dict[str, Any]] = {}
        for c in self.video_clips + self.audio_clips:
            mid = c.get("media_id")
            if mid and mid not in media_used_map:
                it = self.hub.get_item(mid)
                if it:
                    media_used_map[mid] = it

        tracks = set()
        for c in self.video_clips:
            tracks.add(c["track"])
        for a in self.audio_clips:
            tracks.add(a["track"])
        for s in self.subtitles:
            tracks.add(s["track"])

        return {
            "ok": True,
            "elapsed_ms": elapsed_ms,
            "project": {
                "width": self.width,
                "height": self.height,
                "fps": self.fps,
                "bpm": self.bpm,
                "bpm_offset": self.bpm_offset,
                "bg": self.bg,
            },
            "duration": duration,
            "cursor": round(self.cursor_t, 4),
            "active_track": self.active_track,
            "markers": self.markers,
            "video_clips": self.video_clips,
            "audio_clips": self.audio_clips,
            "subtitles": self.subtitles,
            "adjustments": self.adjustments,
            "media_used": list(media_used_map.values()),
            "line_snapshots": self.line_snapshots,
            "stats": {
                "video_count": len(self.video_clips),
                "audio_count": len(self.audio_clips),
                "sub_count": len(self.subtitles),
                "marker_count": len(self.markers),
                "track_count": len(tracks),
            },
        }


def compile_source(
    source: str,
    project_dir: Optional[str] = None,
    media_hub: Optional[MediaHub] = None,
) -> Dict[str, Any]:
    """Parse and compile LogoCut DSL source into Timeline IR JSON."""
    stmts = parse_source(source)
    comp = _Compiler(media_hub or MEDIA_HUB, project_dir=project_dir)
    return comp.compile(stmts)
