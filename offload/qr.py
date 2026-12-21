"""QR codes for share links, drawn as SVG. Byte mode, medium error correction, versions 1-10.

Follows the QR code standard (ISO/IEC 18004) the way Project Nayuki's reference library
lays it out. Links up to 213 characters fit.
"""
from __future__ import annotations

from collections import deque

# Medium error correction ("M"): bytes of error correction per block, and blocks, by version.
_ECC_PER_BLOCK = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]
_BLOCKS = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]
_FORMAT_M = 0
_N1, _N2, _N3, _N4 = 3, 3, 40, 10


def _raw_modules(ver: int) -> int:
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        result -= (25 * n - 10) * n - 55
        if ver >= 7:
            result -= 36
    return result


def _data_bytes(ver: int) -> int:
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[ver] * _BLOCKS[ver]


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _bit(x: int, i: int) -> bool:
    return (x >> i) & 1 != 0


class QR:
    def __init__(self, text: str, mask: int | None = None):
        data = text.encode("utf-8")
        for ver in range(1, 11):
            count_bits = 8 if ver <= 9 else 16
            if 4 + count_bits + 8 * len(data) <= _data_bytes(ver) * 8:
                break
        else:
            raise ValueError("Too long for a QR code here (213 bytes at most)")
        self.version = ver
        self.size = ver * 4 + 17
        bits: list[int] = []

        def put(value: int, n: int) -> None:
            bits.extend((value >> i) & 1 for i in reversed(range(n)))

        put(0b0100, 4)
        put(len(data), count_bits)
        for b in data:
            put(b, 8)
        capacity = _data_bytes(ver) * 8
        put(0, min(4, capacity - len(bits)))
        put(0, -len(bits) % 8)
        pad = 0xEC
        while len(bits) < capacity:
            put(pad, 8)
            pad ^= 0xEC ^ 0x11
        codewords = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

        n = self.size
        self.modules = [[False] * n for _ in range(n)]
        self.function = [[False] * n for _ in range(n)]
        self._draw_function_patterns()
        self._draw_codewords(self._add_ecc(codewords))
        if mask is None:
            best = None
            for m in range(8):
                self._apply_mask(m)
                self._draw_format_bits(m)
                score = self._penalty()
                if best is None or score < best[0]:
                    best = (score, m)
                self._apply_mask(m)  # undo: XOR twice
            mask = best[1]
        self.mask = mask
        self._apply_mask(mask)
        self._draw_format_bits(mask)

    # ----- the fixed parts ---------------------------------------------------------------
    def _set(self, x: int, y: int, dark: bool) -> None:
        self.modules[y][x] = dark
        self.function[y][x] = True

    def _draw_function_patterns(self) -> None:
        n = self.size
        for i in range(n):
            self._set(6, i, i % 2 == 0)
            self._set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < n and 0 <= y < n:
                        self._set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = self._alignment_positions()
        last = len(pos) - 1
        for i, a in enumerate(pos):
            for j, b in enumerate(pos):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set(a + dx, b + dy, max(abs(dx), abs(dy)) != 1)
        self._draw_format_bits(0)
        if self.version >= 7:
            rem = self.version
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.version << 12 | rem
            for i in range(18):
                bit = _bit(bits, i)
                a, b = n - 11 + i % 3, i // 3
                self._set(a, b, bit)
                self._set(b, a, bit)

    def _alignment_positions(self) -> list[int]:
        ver = self.version
        if ver == 1:
            return []
        count = ver // 7 + 2
        step = (ver * 8 + count * 3 + 5) // (count * 4 - 4) * 2
        result = [self.size - 7 - i * step for i in range(count - 1)] + [6]
        return list(reversed(result))

    def _draw_format_bits(self, mask: int) -> None:
        data = _FORMAT_M << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        n = self.size
        for i in range(6):
            self._set(8, i, _bit(bits, i))
        self._set(8, 7, _bit(bits, 6))
        self._set(8, 8, _bit(bits, 7))
        self._set(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self._set(14 - i, 8, _bit(bits, i))
        for i in range(8):
            self._set(n - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self._set(8, n - 15 + i, _bit(bits, i))
        self._set(8, n - 8, True)

    # ----- the data ------------------------------------------------------------------------
    def _add_ecc(self, data: list[int]) -> list[int]:
        ver = self.version
        blocks_n, ecc_len = _BLOCKS[ver], _ECC_PER_BLOCK[ver]
        raw = _raw_modules(ver) // 8
        short_n = blocks_n - raw % blocks_n
        short_len = raw // blocks_n
        divisor = _rs_divisor(ecc_len)
        blocks, k = [], 0
        for i in range(blocks_n):
            take = short_len - ecc_len + (0 if i < short_n else 1)
            dat = data[k:k + take]
            k += take
            ecc = _rs_remainder(dat, divisor)
            if i < short_n:
                dat = dat + [0]
            blocks.append(dat + ecc)
        out = []
        for i in range(len(blocks[0])):
            for j, blk in enumerate(blocks):
                if i != short_len - ecc_len or j >= short_n:
                    out.append(blk[i])
        return out

    def _draw_codewords(self, data: list[int]) -> None:
        n = self.size
        i = 0
        right = n - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(n):
                for j in range(2):
                    x = right - j
                    upward = (right + 1) & 2 == 0
                    y = n - 1 - vert if upward else vert
                    if not self.function[y][x] and i < len(data) * 8:
                        self.modules[y][x] = _bit(data[i >> 3], 7 - (i & 7))
                        i += 1
            right -= 2

    def _apply_mask(self, mask: int) -> None:
        rules = (
            lambda x, y: (x + y) % 2 == 0,
            lambda x, y: y % 2 == 0,
            lambda x, y: x % 3 == 0,
            lambda x, y: (x + y) % 3 == 0,
            lambda x, y: (x // 3 + y // 2) % 2 == 0,
            lambda x, y: x * y % 2 + x * y % 3 == 0,
            lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
            lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
        )
        rule = rules[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.function[y][x] and rule(x, y):
                    self.modules[y][x] = not self.modules[y][x]

    # ----- choosing the mask ---------------------------------------------------------------
    def _penalty(self) -> int:
        n, m = self.size, self.modules
        result = 0
        for lines in (m, [list(col) for col in zip(*m)]):
            for line in lines:
                color, run = False, 0
                history: deque[int] = deque([0] * 7, 7)
                for cell in line:
                    if cell == color:
                        run += 1
                        if run == 5:
                            result += _N1
                        elif run > 5:
                            result += 1
                    else:
                        self._add_history(run, history)
                        if not color:
                            result += self._finder_like(history) * _N3
                        color, run = cell, 1
                if color:
                    self._add_history(run, history)
                    run = 0
                run += n
                self._add_history(run, history)
                result += self._finder_like(history) * _N3
        for y in range(n - 1):
            for x in range(n - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    result += _N2
        dark = sum(row.count(True) for row in m)
        total = n * n
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        return result + k * _N4

    def _add_history(self, run: int, history: deque) -> None:
        if history[0] == 0:
            run += self.size  # the light border before the first run
        history.appendleft(run)

    @staticmethod
    def _finder_like(h: deque) -> int:
        n = h[1]
        core = n > 0 and h[2] == h[4] == h[5] == n and h[3] == n * 3
        return (1 if core and h[0] >= n * 4 and h[6] >= n else 0) + (1 if core and h[6] >= n * 4 and h[0] >= n else 0)

    # ----- drawing -------------------------------------------------------------------------
    def svg(self, border: int = 4) -> str:
        size = self.size + border * 2
        path = "".join(f"M{x + border},{y + border}h1v1h-1z"
                       for y, row in enumerate(self.modules) for x, dark in enumerate(row) if dark)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
                f'shape-rendering="crispEdges"><rect width="{size}" height="{size}" fill="#fff"/>'
                f'<path d="{path}" fill="#000"/></svg>')


def svg(text: str) -> str:
    return QR(text).svg()
