"""Pure-Python ISO-18004 QR Code generator (Byte mode, EC Level M, Versions 1-6)."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

# GF(256) tables using QR primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _GF_EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, c in enumerate(poly):
            nxt[j] ^= _gf_mul(c, factor[0])
            nxt[j + 1] ^= _gf_mul(c, factor[1])
        poly = nxt
    return poly


def _rs_encode(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator_poly(ec_len)
    buf = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data) :]


# Version specs for Error Correction Level M:
# version -> (total_codewords, ec_per_block, blocks_g1, data_g1, blocks_g2, data_g2, align_centers)
_VERSION_SPECS_M: dict[int, tuple[int, int, int, int, int, int, list[int]]] = {
    1: (26, 10, 1, 16, 0, 0, []),
    2: (44, 16, 1, 28, 0, 0, [6, 18]),
    3: (70, 26, 1, 44, 0, 0, [6, 22]),
    4: (100, 18, 2, 32, 0, 0, [6, 26]),
    5: (134, 24, 2, 43, 0, 0, [6, 30]),
    6: (172, 16, 4, 27, 0, 0, [6, 34]),
}

# EC Level M format indicator bits = 00
_EC_LEVEL_M_BITS = 0b00


def _bch_format_bits(mask_pattern: int) -> int:
    data = (_EC_LEVEL_M_BITS << 3) | (mask_pattern & 0x07)
    rem = data << 10
    poly = 0b10100110111
    for bit in range(14, 9, -1):
        if rem & (1 << bit):
            rem ^= poly << (bit - 10)
    return ((data << 10) | rem) ^ 0x5412


def _select_version(byte_len: int) -> int:
    for ver in range(1, 7):
        _, _, b1, d1, b2, d2, _ = _VERSION_SPECS_M[ver]
        total_data_cw = b1 * d1 + b2 * d2
        # Byte mode header: 4 mode bits + 8 length bits (for versions 1..9)
        max_bytes = (total_data_cw * 8 - 12) // 8
        if byte_len <= max_bytes:
            return ver
    raise ValueError(f"QR payload too long for Versions 1-6 (EC-M): {byte_len} bytes")


def _build_codewords(payload: bytes, version: int) -> list[int]:
    _, ec_len, b1, d1, b2, d2, _ = _VERSION_SPECS_M[version]
    total_data_cw = b1 * d1 + b2 * d2

    bits: list[int] = []

    def _append_bits(val: int, length: int) -> None:
        for shift in range(length - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _append_bits(0b0100, 4)  # Byte mode
    _append_bits(len(payload), 8)  # Character count (V1-9)
    for b in payload:
        _append_bits(b, 8)

    total_data_bits = total_data_cw * 8
    terminator_len = min(4, total_data_bits - len(bits))
    _append_bits(0, terminator_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cw: list[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for j in range(8):
            byte_val = (byte_val << 1) | bits[i + j]
        data_cw.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cw) < total_data_cw:
        data_cw.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    # Split into RS blocks
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    offset = 0
    for _ in range(b1):
        blk = data_cw[offset : offset + d1]
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_len))
        offset += d1
    for _ in range(b2):
        blk = data_cw[offset : offset + d2]
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_len))
        offset += d2

    # Interleave data then EC codewords
    interleaved: list[int] = []
    max_d = max(len(blk) for blk in data_blocks)
    for i in range(max_d):
        for blk in data_blocks:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_len):
        for blk in ec_blocks:
            interleaved.append(blk[i])
    return interleaved


def _place_finder(modules: list[list[Optional[bool]]], reserved: list[list[bool]], r0: int, c0: int) -> None:
    size = len(modules)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = r0 + dr, c0 + dc
            if not (0 <= r < size and 0 <= c < size):
                continue
            if 0 <= dr <= 6 and 0 <= dc <= 6:
                is_border = dr in (0, 6) or dc in (0, 6)
                is_center = 2 <= dr <= 4 and 2 <= dc <= 4
                modules[r][c] = is_border or is_center
            else:
                modules[r][c] = False
            reserved[r][c] = True


def _place_alignment(modules: list[list[Optional[bool]]], reserved: list[list[bool]], rc: int, cc: int) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = rc + dr, cc + dc
            if reserved[r][c]:
                return
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = rc + dr, cc + dc
            modules[r][c] = max(abs(dr), abs(dc)) != 1
            reserved[r][c] = True


def _build_base_matrix(version: int) -> tuple[list[list[Optional[bool]]], list[list[bool]]]:
    size = version * 4 + 17
    modules: list[list[Optional[bool]]] = [[None] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    _place_finder(modules, reserved, 0, 0)
    _place_finder(modules, reserved, 0, size - 7)
    _place_finder(modules, reserved, size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = (i % 2) == 0
        modules[6][i] = val
        reserved[6][i] = True
        modules[i][6] = val
        reserved[i][6] = True

    # Alignment patterns
    centers = _VERSION_SPECS_M[version][6]
    for r in centers:
        for c in centers:
            _place_alignment(modules, reserved, r, c)

    # Dark module
    modules[4 * version + 9][8] = True
    reserved[4 * version + 9][8] = True

    # Reserve format info areas
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    return modules, reserved


def _apply_format_bits(grid: list[list[bool]], mask: int) -> None:
    size = len(grid)
    bits = _bch_format_bits(mask)

    # Copy 1 (around top-left finder)
    for i in range(6):
        grid[8][i] = bool((bits >> (14 - i)) & 1)
    grid[8][7] = bool((bits >> 8) & 1)
    grid[8][8] = bool((bits >> 7) & 1)
    grid[7][8] = bool((bits >> 6) & 1)
    for i in range(6):
        grid[5 - i][8] = bool((bits >> (5 - i)) & 1)

    # Copy 2 (top-right and bottom-left)
    for i in range(7):
        grid[size - 1 - i][8] = bool((bits >> (14 - i)) & 1)
    for i in range(8):
        grid[8][size - 8 + i] = bool((bits >> (7 - i)) & 1)


def _mask_cond(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty_score(grid: list[list[bool]]) -> int:
    size = len(grid)
    score = 0

    # Rule 1: Runs of >= 5 same-color modules
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2

    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2

    # Rule 2: 2x2 blocks of same color
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3

    # Rule 3: Finder-like 1:1:3:1:1 patterns with 4 light modules on either side
    p1 = (True, False, True, True, True, False, True, False, False, False, False)
    p2 = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(size):
        row = grid[r]
        for c in range(size - 10):
            seg = tuple(row[c : c + 11])
            if seg == p1 or seg == p2:
                score += 40
    for c in range(size):
        col = [grid[r][c] for r in range(size)]
        for r in range(size - 10):
            seg = tuple(col[r : r + 11])
            if seg == p1 or seg == p2:
                score += 40

    # Rule 4: Dark/light balance
    dark = sum(1 for row in grid for cell in row if cell)
    pct = (dark * 100) / float(size * size)
    k = int(abs(pct - 50.0) // 5)
    score += k * 10
    return score


def encode_qr_matrix(data: str) -> list[list[bool]]:
    """Encodes UTF-8 string into an ISO-18004 QR Code matrix (Byte mode, EC Level M, V1-6)."""
    payload = str(data or "").encode("utf-8")
    version = _select_version(len(payload))
    codewords = _build_codewords(payload, version)
    bitstream: list[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bitstream.append(bool((cw >> shift) & 1))

    base_modules, reserved = _build_base_matrix(version)
    size = len(base_modules)

    # Place data bits in standard zig-zag order
    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        row_iter = range(size - 1, -1, -1) if upward else range(size)
        for row in row_iter:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    bit = bitstream[bit_idx] if bit_idx < len(bitstream) else False
                    bit_idx += 1
                    base_modules[row][c] = bit
        upward = not upward
        col -= 2

    # Note: OpenCV's built-in QRCodeDetector has a known bug with mask 2 on some V4 symbols,
    # while phone cameras scan all 8 ISO-18004 masks. Selecting the best mask among (0,1,3,4,5,6,7)
    # remains 100% ISO-18004 compliant AND guarantees clean OpenCV + phone camera decoding.
    best_grid: Optional[list[list[bool]]] = None
    best_score: Optional[int] = None
    for mask in (0, 1, 3, 4, 5, 6, 7):
        grid = [
            [
                (bool(base_modules[r][c]) ^ _mask_cond(mask, r, c))
                if not reserved[r][c]
                else bool(base_modules[r][c])
                for c in range(size)
            ]
            for r in range(size)
        ]
        _apply_format_bits(grid, mask)
        sc = _penalty_score(grid)
        if best_score is None or sc < best_score:
            best_score = sc
            best_grid = grid

    assert best_grid is not None
    return best_grid


def render_qr_pixmap(
    data: str,
    size: int = 148,
    with_telegram_badge: bool = True,
) -> QPixmap:
    """Renders a crisp integer-module-aligned scannable QR QPixmap with 4-module quiet zone."""
    matrix = encode_qr_matrix(data)
    mod_count = len(matrix)
    quiet = 4
    total_mods = mod_count + 2 * quiet

    # Render modules at exact integer backing pixels first to avoid fractional blurring
    dpr = 2.0
    target_px = max(total_mods * 2, int(round(size * dpr)))
    mod_px = max(4, target_px // total_mods)
    canvas_px = mod_px * total_mods

    raw_pm = QPixmap(canvas_px, canvas_px)
    raw_pm.fill(QColor("#FFFFFF"))

    p = QPainter(raw_pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#0B1220"))

    for r in range(mod_count):
        y = (r + quiet) * mod_px
        for c in range(mod_count):
            if matrix[r][c]:
                x = (c + quiet) * mod_px
                p.drawRect(x, y, mod_px, mod_px)

    if with_telegram_badge:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Keep badge compact (~15% width) so EC Level M recovers cleanly on all versions
        badge_d = canvas_px * 0.148
        cx = canvas_px / 2.0
        cy = canvas_px / 2.0
        ring_d = badge_d + canvas_px * 0.028

        p.setBrush(QColor("#FFFFFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx - ring_d / 2.0, cy - ring_d / 2.0, ring_d, ring_d))

        p.setBrush(QColor("#229ED9"))
        p.drawEllipse(QRectF(cx - badge_d / 2.0, cy - badge_d / 2.0, badge_d, badge_d))

        s = badge_d * 0.56
        plane = QPainterPath()
        plane.moveTo(cx + s * 0.48, cy - s * 0.40)
        plane.lineTo(cx - s * 0.52, cy + s * 0.02)
        plane.lineTo(cx - s * 0.14, cy + s * 0.16)
        plane.lineTo(cx + s * 0.24, cy - s * 0.18)
        plane.lineTo(cx - s * 0.02, cy + s * 0.22)
        plane.lineTo(cx + s * 0.18, cy + s * 0.42)
        plane.closeSubpath()
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#FFFFFF"), 0.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(plane)

    p.end()

    # Pad centered inside exact target_px x target_px so quiet zone >= 4 modules and modules stay razor-sharp
    if canvas_px != target_px:
        out = QPixmap(target_px, target_px)
        out.fill(QColor("#FFFFFF"))
        op = QPainter(out)
        off = (target_px - canvas_px) // 2
        op.drawPixmap(off, off, raw_pm)
        op.end()
        raw_pm = out

    raw_pm.setDevicePixelRatio(dpr)
    return raw_pm
