"""Locate data in SMB3 PRG-ROM by re-sizing a user-supplied NESASM disassembly.

A small original assembler for the subset of NESASM syntax used by the pinned
Southbird SMB3 disassembly. Its only purpose is to learn *where* each labelled
block lives, and every byte it predicts is then compared with the user's ROM.
No disassembly source is embedded here or written to any output.

The source text is treated as untrusted data: expressions are evaluated by a
restricted AST walker, never by ``eval``.
"""
from __future__ import annotations

import ast
import operator
import posixpath
import re
from dataclasses import dataclass, field

BANK_BYTES = 8192

# Official 6502 opcodes: mnemonic -> {mode: opcode}
_OPCODES_TEXT = """
ADC imm69 zp65 zpx75 abs6D absx7D absy79 indx61 indy71
AND imm29 zp25 zpx35 abs2D absx3D absy39 indx21 indy31
ASL imp0A zp06 zpx16 abs0E absx1E
BCC rel90
BCS relB0
BEQ relF0
BIT zp24 abs2C
BMI rel30
BNE relD0
BPL rel10
BRK imp00
BVC rel50
BVS rel70
CLC imp18
CLD impD8
CLI imp58
CLV impB8
CMP immC9 zpC5 zpxD5 absCD absxDD absyD9 indxC1 indyD1
CPX immE0 zpE4 absEC
CPY immC0 zpC4 absCC
DEC zpC6 zpxD6 absCE absxDE
DEX impCA
DEY imp88
EOR imm49 zp45 zpx55 abs4D absx5D absy59 indx41 indy51
INC zpE6 zpxF6 absEE absxFE
INX impE8
INY impC8
JMP abs4C ind6C
JSR abs20
LDA immA9 zpA5 zpxB5 absAD absxBD absyB9 indxA1 indyB1
LDX immA2 zpA6 zpyB6 absAE absyBE
LDY immA0 zpA4 zpxB4 absAC absxBC
LSR imp4A zp46 zpx56 abs4E absx5E
NOP impEA
ORA imm09 zp05 zpx15 abs0D absx1D absy19 indx01 indy11
PHA imp48
PHP imp08
PLA imp68
PLP imp28
ROL imp2A zp26 zpx36 abs2E absx3E
ROR imp6A zp66 zpx76 abs6E absx7E
RTI imp40
RTS imp60
SBC immE9 zpE5 zpxF5 absED absxFD absyF9 indxE1 indyF1
SEC imp38
SED impF8
SEI imp78
STA zp85 zpx95 abs8D absx9D absy99 indx81 indy91
STX zp86 zpy96 abs8E
STY zp84 zpx94 abs8C
TAX impAA
TAY impA8
TSX impBA
TXA imp8A
TXS imp9A
TYA imp98
"""
OPCODES: dict[str, dict[str, int]] = {}
for _line in _OPCODES_TEXT.split("\n"):
    if _line:
        _name, *_modes = _line.split()
        OPCODES[_name] = {m[:-2]: int(m[-2:], 16) for m in _modes}

_SIZE = {"imp": 1, "imm": 2, "zp": 2, "zpx": 2, "zpy": 2, "rel": 2, "indx": 2, "indy": 2,
         "abs": 3, "absx": 3, "absy": 3, "ind": 3}


class RefAsmError(ValueError):
    pass


@dataclass
class Emit:
    offset: int      # PRG-ROM offset (header excluded)
    data: list       # ints, or None where the value could not be evaluated
    kind: str        # code | data | space
    label: str       # nearest preceding global label
    local: str       # nearest preceding label of any kind
    file: str
    line: int


@dataclass
class Assembly:
    emits: list[Emit] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)          # name -> CPU address
    label_offsets: dict[str, int] = field(default_factory=dict)   # name -> PRG offset
    unresolved: list[tuple[str, int, str]] = field(default_factory=list)
    constants: dict[str, int] = field(default_factory=dict)       # evaluable NAME = value


_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.FloorDiv: operator.floordiv, ast.BitAnd: operator.and_, ast.BitOr: operator.or_,
           ast.BitXor: operator.xor, ast.LShift: operator.lshift, ast.RShift: operator.rshift,
           ast.Mod: operator.mod}


def _translate(expr: str) -> str:
    """Rewrite NESASM literals and local/param names into a Python expression."""
    expr = re.sub(r"'(.)'", lambda m: str(ord(m.group(1))), expr)
    expr = re.sub(r"\$([0-9A-Fa-f]+)", lambda m: str(int(m.group(1), 16)), expr)
    expr = re.sub(r"%([01]+)", lambda m: str(int(m.group(1), 2)), expr)
    expr = re.sub(r"(?<![\w.])\.([A-Za-z_]\w*)", r"__local__\1", expr)
    expr = re.sub(r"(?<![\w])0+(\d)", r"\1", expr)
    return expr.replace("/", "//").strip()


class _Asm:
    def __init__(self, files: dict[str, str], main: str):
        self.files, self.main = files, main
        self.constants: dict[str, str] = {}
        self.functions: dict[str, str] = {}
        self.macros: dict[str, list[str]] = {}
        self.labels: dict[str, int] = {}
        self.banks: dict[str, int] = {}
        self.cache: dict[str, int] = {}
        self._collect()

    # -- definitions -------------------------------------------------------
    def _collect(self):
        for name, text in self.files.items():
            if not name.endswith((".asm", ".inc", ".h")):
                continue
            current = None
            for raw in text.splitlines():
                code = _strip(raw)
                if current is not None:
                    if code.strip().lower() == ".endm":
                        current = None
                    else:
                        self.macros[current].append(code)
                    continue
                m = re.match(r"\s*([A-Za-z_]\w*):?\s+\.macro\b", code)
                if m:
                    current = m.group(1)
                    self.macros[current] = []
                    continue
                m = re.match(r"\s*([A-Za-z_]\w*):?\s+\.func\s+(.+)", code)
                if m:
                    self.functions[m.group(1)] = m.group(2).strip()
                    continue
                m = re.match(r"\s*([A-Za-z_]\w*)\s*(?:=|\s\.equ\s)\s*(.+)", code)
                if m:
                    self.constants[m.group(1)] = m.group(2).strip()

    # -- expressions -------------------------------------------------------
    def value(self, expr: str, scope: str, depth: int = 0) -> int:
        if depth > 40:
            raise RefAsmError(f"Recursive expression: {expr}")
        try:
            tree = ast.parse(_translate(expr), mode="eval")
        except (SyntaxError, ValueError) as exc:
            raise RefAsmError(f"Bad expression: {expr}") from exc
        return self._walk(tree.body, scope, depth)

    def _walk(self, node, scope, depth):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            left, right = self._walk(node.left, scope, depth), self._walk(node.right, scope, depth)
            if isinstance(node.op, (ast.LShift, ast.RShift)) and not 0 <= right <= 32:
                raise RefAsmError("Shift out of range")
            if isinstance(node.op, (ast.FloorDiv, ast.Mod)) and right == 0:
                raise RefAsmError("Division by zero")
            return _BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp):
            v = self._walk(node.operand, scope, depth)
            if isinstance(node.op, ast.USub):
                return -v
            if isinstance(node.op, ast.Invert):
                return ~v
            if isinstance(node.op, ast.UAdd):
                return v
        if isinstance(node, ast.Name):
            name = node.id
            if name.startswith("__local__"):
                key = f"{scope}.{name[9:]}"
                if key in self.labels:
                    return self.labels[key]
                raise RefAsmError(f"Unknown local label .{name[9:]}")
            if name in self.labels:
                return self.labels[name]
            if name in self.constants:
                if name not in self.cache:
                    self.cache[name] = self.value(self.constants[name], scope, depth + 1)
                return self.cache[name]
            raise RefAsmError(f"Unknown symbol {name}")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name = node.func.id
            if name.upper() == "BANK" and len(node.args) == 1 and isinstance(node.args[0], ast.Name):
                label = node.args[0].id
                if label in self.banks:
                    return self.banks[label]
                raise RefAsmError(f"Unknown bank of {label}")
            args = [self._walk(a, scope, depth) for a in node.args]
            if name.upper() == "LOW" and len(args) == 1:
                return args[0] & 0xFF
            if name.upper() == "HIGH" and len(args) == 1:
                return (args[0] >> 8) & 0xFF
            if name in self.functions:
                body = self.functions[name]
                for i, a in enumerate(args, 1):
                    body = body.replace(f"\\{i}", f"({a})")
                return self.value(body, scope, depth + 1)
        raise RefAsmError("Unsupported expression")

    # -- assembly ----------------------------------------------------------
    def run(self, final: bool) -> Assembly:
        self.out = Assembly()
        self.final = final
        self.bank = None
        self.pc = 0
        self.scope = ""
        self.label = ""
        self.lastlabel = ""
        self.cache = {}
        self._file(self.main, 0)
        self.out.labels = dict(self.labels)
        if final:
            for name, expr in self.constants.items():
                try:
                    self.out.constants[name] = self.value(expr, "")
                except RefAsmError:
                    continue  # register aliases and other non-numeric definitions
        return self.out

    def _file(self, name: str, depth: int):
        if depth > 8:
            raise RefAsmError("Include depth exceeded")
        if name not in self.files and name + ".asm" in self.files:
            name += ".asm"
        if name not in self.files:
            raise RefAsmError(f"Missing include: {name}")
        in_macro = False
        for number, raw in enumerate(self.files[name].splitlines(), 1):
            code = _strip(raw)
            if in_macro:
                in_macro = code.strip().lower() != ".endm"
                continue
            if re.match(r"\s*[A-Za-z_]\w*:?\s+\.macro\b", code):
                in_macro = True
                continue
            self._line(code, name, number, depth)

    def _define(self, label: str):
        if label.startswith("."):
            key = f"{self.scope}{label}"
        else:
            key = label
            self.scope = self.label = label
        self.lastlabel = key
        self.labels[key] = self.pc  # RAM labels are symbols too
        if self.bank is not None:
            self.banks[key] = self.bank
            self.out.label_offsets[key] = self._offset()

    def _offset(self) -> int:
        return self.bank * BANK_BYTES + (self.pc & (BANK_BYTES - 1))

    def _line(self, code: str, file: str, number: int, depth: int):
        text = code.strip()
        if not text:
            return
        if re.match(r"[A-Za-z_]\w*\s*=", text) or re.match(r"[A-Za-z_]\w*:?\s+\.(func|equ)\b", text):
            return
        m = re.match(r"(\.?[A-Za-z_]\w*):\s*(.*)$", text)
        if m:
            self._define(m.group(1))
            text = m.group(2)
        elif text.split()[0].lower() in ("org", "ds"):
            text = "." + text  # NESASM accepts these directives without the dot
        elif not code[0].isspace():
            word = text.split()[0]
            if word.upper() not in OPCODES and word not in self.macros and not _is_directive(word):
                self._define(word)
                text = text[len(word):].strip()
        if not text:
            return
        op, _, rest = text.replace("\t", " ").partition(" ")
        rest = rest.strip()
        if op.startswith("."):
            self._directive(op.lower(), rest, file, number, depth)
        elif op.upper() in OPCODES:
            self._instruction(op.upper(), rest, file, number)
        elif op in self.macros:
            if op.lower() == "boundcheck":
                return
            args: list[str] = []
            for part in _split(rest):
                if args and part.upper() in ("X", "Y"):
                    args[-1] += "," + part  # an index belongs to the preceding operand
                else:
                    args.append(part)
            for body in self.macros[op]:
                for i, a in enumerate(args, 1):
                    body = body.replace(f"\\{i}", a)
                self._line(body, file, number, depth + 0)
        else:
            raise RefAsmError(f"{file}:{number}: unknown statement {op!r}")

    def _directive(self, op, rest, file, number, depth):
        if op == ".include":
            target = posixpath.normpath(rest.strip().strip('"').replace("\\", "/"))
            self._file(target, depth + 1)
        elif op == ".bank":
            self.bank = self.value(rest, self.scope)
        elif op == ".org":
            self.pc = self.value(rest, self.scope)
        elif self.bank is None:
            if op == ".ds":  # RAM declaration: advances the address, emits nothing
                self.pc += self.value(rest, self.scope)
            return
        elif op in (".byte", ".db"):
            data = []
            for a in _split(rest):
                if len(a) > 1 and a[0] == a[-1] == '"':
                    data += list(a[1:-1].encode("latin-1"))
                else:
                    data.append(self._try(a, file, number))
            self._emit(data, "data", file, number)
        elif op in (".word", ".dw"):
            data = []
            for a in _split(rest):
                v = self._try(a, file, number, mask=0xFFFF)
                data += [None, None] if v is None else [v & 0xFF, v >> 8]
            self._emit(data, "data", file, number)
        elif op == ".ds":
            count = self.value(rest, self.scope)
            if not 0 <= count <= BANK_BYTES:
                raise RefAsmError(f"{file}:{number}: .ds size out of range")
            self._emit([0] * count, "space", file, number)

    def _try(self, expr, file, number, mask=0xFF):
        try:
            return self.value(expr, self.scope) & mask
        except RefAsmError:
            if self.final:
                self.out.unresolved.append((file, number, expr))
            return None

    def _instruction(self, op, operand, file, number):
        if self.bank is None:
            return
        mode, expr = _mode(op, operand)
        table = OPCODES[op]
        if mode not in table:
            raise RefAsmError(f"{file}:{number}: {op} has no {mode} mode ({operand!r})")
        data = [table[mode]]
        if mode != "imp":
            v = self._try(expr, file, number, mask=0xFFFF)
            if mode == "rel":
                delta = None if v is None else v - ((self.pc + 2) & 0xFFFF)
                data.append(None if delta is None or not -128 <= delta <= 127 else delta & 0xFF)
            elif _SIZE[mode] == 2:
                data.append(None if v is None else v & 0xFF)
            else:
                data += [None, None] if v is None else [v & 0xFF, v >> 8]
        self._emit(data, "code", file, number)

    def _emit(self, data, kind, file, number):
        if not data:
            return
        start = self.pc & (BANK_BYTES - 1)
        if start + len(data) > BANK_BYTES:
            raise RefAsmError(f"{file}:{number}: bank {self.bank} overflows 8 KiB")
        self.out.emits.append(Emit(self._offset(), data, kind, self.label, self.lastlabel, file, number))
        self.pc += len(data)


def _strip(line: str) -> str:
    quoted = False
    for i, c in enumerate(line):
        if c == '"':
            quoted = not quoted
        elif c == ";" and not quoted and not (i and line[i - 1] == "'"):
            return line[:i].rstrip()
    return line.rstrip()


def _is_directive(word: str) -> bool:
    return word.lower() in {".bank", ".org", ".include", ".byte", ".word", ".ds", ".db", ".dw",
                            ".incchr", ".data", ".code", ".zp", ".bss", ".inesprg", ".ineschr",
                            ".inesmap", ".inesmir", ".endm", ".if", ".endif", ".fail"}


def _split(rest: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for c in rest:
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += c
    if current.strip():
        parts.append(current.strip())
    return parts


def _mode(op: str, operand: str) -> tuple[str, str]:
    """Pick the addressing mode from NESASM syntax (zero page is always explicit)."""
    text = operand.strip()
    table = OPCODES[op]
    if not text or text.upper() == "A":
        return "imp", ""
    if "rel" in table:
        return "rel", text
    if text.startswith("#"):
        return "imm", text[1:]
    if text.startswith("["):
        m = re.match(r"\[(.*?)\s*,\s*[Xx]\s*\]$", text)
        if m:
            return "indx", m.group(1).lstrip("<")
        m = re.match(r"\[(.*?)\]\s*,\s*[Yy]$", text)
        if m:
            return "indy", m.group(1).lstrip("<")
        m = re.match(r"\[(.*)\]$", text)
        if m:
            return "ind", m.group(1)
    index = ""
    m = re.match(r"(.*?)\s*,\s*([XxYy])$", text)
    if m:
        text, index = m.group(1), m.group(2).lower()
    if text.startswith("<"):
        return "zp" + index, text[1:]
    return "abs" + index, text


def assemble(files: dict[str, str], main: str = "smb3.asm") -> Assembly:
    """Two passes: the first fixes label addresses, the second evaluates values."""
    asm = _Asm(files, main)
    asm.run(final=False)
    return asm.run(final=True)


def compare(assembly: Assembly, prg: bytes) -> dict:
    """Compare every predicted byte with the ROM; nothing is trusted unverified."""
    matched = mismatched = unevaluated = 0
    bad: list[dict] = []
    owner = bytearray(len(prg))
    for e in assembly.emits:
        for i, value in enumerate(e.data):
            at = e.offset + i
            if at >= len(prg):
                raise RefAsmError(f"{e.file}:{e.line}: outside PRG-ROM")
            if owner[at]:
                raise RefAsmError(f"{e.file}:{e.line}: overlaps earlier output at PRG 0x{at:05X}")
            owner[at] = 1
            if value is None:
                unevaluated += 1
            elif value == prg[at]:
                matched += 1
            else:
                mismatched += 1
                if len(bad) < 50:
                    bad.append({"prg_offset": at, "expected": value, "rom": prg[at],
                                "file": e.file, "line": e.line})
    return {"matched_bytes": matched, "mismatched_bytes": mismatched,
            "unevaluated_bytes": unevaluated, "unwritten_bytes": len(prg) - sum(owner),
            "first_mismatches": bad}
