"""Minimal NES CPU + MMC3 PRG banking, enough to run the ROM's own data routines.

No PPU, APU, interrupts or timing. It exists so that SMB3's level loader can be
executed exactly as shipped, instead of being re-implemented by hand. Decimal
mode is ignored, as on the NES's 2A03.
"""
from __future__ import annotations

from .refasm import OPCODES

BANK = 8192
DECODE: list = [None] * 256
for _name, _modes in OPCODES.items():
    for _mode, _code in _modes.items():
        DECODE[_code] = (_name, _mode)
_STOP = 0x5FF0  # return address outside all mapped memory


MAX_BREAKS = 8


class CpuError(RuntimeError):
    pass


class Machine:
    def __init__(self, prg: bytes, *, mode_c000: bool = True):
        self.prg = prg
        self.count = len(prg) // BANK
        self.ram = bytearray(0x800)
        self.sram = bytearray(0x2000)
        self.mode_c000 = mode_c000      # MMC3 bit 6: register 6 maps $C000, $8000 is second-last
        self.regs = [0, 0, 0, 0, 0, 0, 0, 1]
        self.select = 0
        self.a = self.x = self.y = 0
        self.breaks = 0                 # BRK instructions passed during the current call
        self.sp = 0xFD
        self.pc = 0
        self.c = self.z = self.i = self.d = self.v = self.n = 0

    # -- memory -------------------------------------------------------------
    def set_banks(self, a000: int, c000: int):
        self.regs[7], self.regs[6] = a000, c000

    def bank_at(self, address: int) -> int:
        window = (address - 0x8000) // BANK
        second_last = self.count - 2
        if window == 0:
            return second_last if self.mode_c000 else self.regs[6]
        if window == 1:
            return self.regs[7]
        if window == 2:
            return self.regs[6] if self.mode_c000 else second_last
        return self.count - 1

    def read(self, address: int) -> int:
        address &= 0xFFFF
        if address >= 0x8000:
            return self.prg[self.bank_at(address) % self.count * BANK + (address & (BANK - 1))]
        if address >= 0x6000:
            return self.sram[address - 0x6000]
        if address < 0x2000:
            return self.ram[address & 0x7FF]
        return 0  # PPU/APU/IO registers are not modelled

    def write(self, address: int, value: int):
        address &= 0xFFFF
        value &= 0xFF
        if address < 0x2000:
            self.ram[address & 0x7FF] = value
        elif 0x6000 <= address < 0x8000:
            self.sram[address - 0x6000] = value
        elif 0x8000 <= address < 0xA000:
            if address & 1:
                self.regs[self.select & 7] = value
            else:
                self.select = value
                self.mode_c000 = bool(value & 0x40)

    def read16(self, address: int) -> int:
        return self.read(address) | self.read(address + 1) << 8

    def _zp16(self, address: int) -> int:
        return self.read(address & 0xFF) | self.read((address + 1) & 0xFF) << 8

    # -- execution ----------------------------------------------------------
    def _fetch(self) -> int:
        value = self.read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF
        return value

    def _fetch16(self) -> int:
        return self._fetch() | self._fetch() << 8

    def _push(self, value: int):
        self.ram[0x100 + self.sp] = value & 0xFF
        self.sp = (self.sp - 1) & 0xFF

    def _pop(self) -> int:
        self.sp = (self.sp + 1) & 0xFF
        return self.ram[0x100 + self.sp]

    def _nz(self, value: int) -> int:
        value &= 0xFF
        self.z, self.n = int(value == 0), value >> 7
        return value

    def _address(self, mode: str) -> int:
        if mode == "zp":
            return self._fetch()
        if mode == "zpx":
            return (self._fetch() + self.x) & 0xFF
        if mode == "zpy":
            return (self._fetch() + self.y) & 0xFF
        if mode == "abs":
            return self._fetch16()
        if mode == "absx":
            return (self._fetch16() + self.x) & 0xFFFF
        if mode == "absy":
            return (self._fetch16() + self.y) & 0xFFFF
        if mode == "indx":
            return self._zp16(self._fetch() + self.x)
        if mode == "indy":
            return (self._zp16(self._fetch()) + self.y) & 0xFFFF
        if mode == "ind":
            pointer = self._fetch16()
            high = (pointer & 0xFF00) | ((pointer + 1) & 0xFF)  # 6502 page-wrap behaviour
            return self.read(pointer) | self.read(high) << 8
        raise CpuError(f"No address for mode {mode}")

    def _adc(self, value: int):
        total = self.a + value + self.c
        self.v = int(bool(~(self.a ^ value) & (self.a ^ total) & 0x80))
        self.c = int(total > 0xFF)
        self.a = self._nz(total)

    def _compare(self, register: int, value: int):
        self.c = int(register >= value)
        self._nz(register - value)

    def _status(self) -> int:
        return self.n << 7 | self.v << 6 | 0x20 | self.d << 3 | self.i << 2 | self.z << 1 | self.c

    def _restore(self, p: int):
        self.n, self.v, self.d, self.i, self.z, self.c = p >> 7, p >> 6 & 1, p >> 3 & 1, p >> 2 & 1, p >> 1 & 1, p & 1

    def call(self, address: int, *, limit: int = 3_000_000) -> int:
        """Run a subroutine until it returns; give the number of instructions."""
        self.sp = 0xFD
        self.breaks = 0
        self._push((_STOP - 1) >> 8)
        self._push((_STOP - 1) & 0xFF)
        self.pc = address
        for steps in range(limit):
            if self.pc == _STOP:
                return steps
            self.step()
        raise CpuError(f"Instruction limit reached at ${self.pc:04X}")

    def step(self):
        at = self.pc
        opcode = self._fetch()
        if DECODE[opcode] is None:
            raise CpuError(f"Unofficial opcode ${opcode:02X} at ${at:04X} (bank {self.bank_at(at)})")
        op, mode = DECODE[opcode]
        if at < 0x8000:
            raise CpuError(f"Execution left PRG-ROM at ${at:04X}")
        if mode == "rel":
            offset = self._fetch()
            flag = {"BCC": not self.c, "BCS": self.c, "BEQ": self.z, "BNE": not self.z,
                    "BMI": self.n, "BPL": not self.n, "BVC": not self.v, "BVS": self.v}[op]
            if flag:
                self.pc = (self.pc + offset - 256 * (offset > 127)) & 0xFFFF
            return
        if op == "BRK":
            # The game has one level generator with a bad branch that runs into a BRK. Its interrupt
            # handler returns two bytes past the BRK with the registers restored, so model that and
            # nothing else. A run of BRKs means execution is lost in zero-filled data.
            self.breaks += 1
            if self.breaks > MAX_BREAKS:
                raise CpuError(f"Repeated BRK, last at ${at:04X} (bank {self.bank_at(at)})")
            self.pc = (self.pc + 1) & 0xFFFF
            return
        if mode == "imp":
            self._implied(op)
            return
        if op == "JMP":
            self.pc = self._address(mode)
            return
        if op == "JSR":
            target = self._fetch16()
            self._push((self.pc - 1) >> 8)
            self._push((self.pc - 1) & 0xFF)
            self.pc = target
            return
        address = None if mode == "imm" else self._address(mode)
        if op in ("STA", "STX", "STY"):
            self.write(address, {"STA": self.a, "STX": self.x, "STY": self.y}[op])
            return
        value = self._fetch() if mode == "imm" else self.read(address)
        if op == "LDA":
            self.a = self._nz(value)
        elif op == "LDX":
            self.x = self._nz(value)
        elif op == "LDY":
            self.y = self._nz(value)
        elif op == "ADC":
            self._adc(value)
        elif op == "SBC":
            self._adc(value ^ 0xFF)
        elif op == "AND":
            self.a = self._nz(self.a & value)
        elif op == "ORA":
            self.a = self._nz(self.a | value)
        elif op == "EOR":
            self.a = self._nz(self.a ^ value)
        elif op == "CMP":
            self._compare(self.a, value)
        elif op == "CPX":
            self._compare(self.x, value)
        elif op == "CPY":
            self._compare(self.y, value)
        elif op == "BIT":
            self.z, self.n, self.v = int(not self.a & value), value >> 7, value >> 6 & 1
        elif op == "INC":
            self.write(address, self._nz(value + 1))
        elif op == "DEC":
            self.write(address, self._nz(value - 1))
        else:
            self.write(address, self._shift(op, value))

    def _shift(self, op: str, value: int) -> int:
        if op == "ASL":
            self.c, result = value >> 7, value << 1
        elif op == "LSR":
            self.c, result = value & 1, value >> 1
        elif op == "ROL":
            self.c, result = value >> 7, value << 1 | self.c
        elif op == "ROR":
            self.c, result = value & 1, value >> 1 | self.c << 7
        else:
            raise CpuError(f"Unhandled {op}")
        return self._nz(result)

    def _implied(self, op: str):
        if op in ("ASL", "LSR", "ROL", "ROR"):
            self.a = self._shift(op, self.a)
        elif op == "RTS":
            low = self._pop()
            self.pc = ((self._pop() << 8 | low) + 1) & 0xFFFF
        elif op == "PHA":
            self._push(self.a)
        elif op == "PLA":
            self.a = self._nz(self._pop())
        elif op == "PHP":
            self._push(self._status() | 0x10)
        elif op == "PLP":
            self._restore(self._pop())
        elif op == "RTI":
            self._restore(self._pop())
            low = self._pop()
            self.pc = self._pop() << 8 | low
        elif op in ("TAX", "TAY", "TXA", "TYA", "TSX", "TXS"):
            if op == "TXS":
                self.sp = self.x
            else:
                source = {"A": self.a, "X": self.x, "Y": self.y, "S": self.sp}[op[1]]
                setattr(self, op[2].lower(), self._nz(source))
        elif op in ("INX", "INY", "DEX", "DEY"):
            name = op[2].lower()
            setattr(self, name, self._nz(getattr(self, name) + (1 if op[0] == "I" else -1)))
        elif op in ("CLC", "SEC", "CLI", "SEI", "CLD", "SED", "CLV"):
            setattr(self, op[2].lower(), int(op[0] == "S"))
        elif op != "NOP":
            raise CpuError(f"Unhandled {op}")
