"""Minimal zero-dependency ISO/IEC 18004 QR Code (EC Level L, Byte mode) to SVG."""
from __future__ import annotations

# GF(256) with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]

# Version table for EC Level L (single block): (version, data_bytes, ec_bytes, align_centers)
_VERSIONS_L = (
    (1, 19, 7, ()),
    (2, 34, 10, (6, 18)),
    (3, 55, 15, (6, 22)),
    (4, 80, 20, (6, 26)),
    (5, 108, 26, (6, 30)),
)


def _gf_mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = rem[i]
        if factor:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data):]


def _format_bits(mask: int) -> int:
    # EC level L = 01
    data = (0b01 << 3) | mask
    rem = data << 10
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= 0x537 << i
    return ((data << 10) | rem) ^ 0x5412


def encode_qr_matrix(text: str) -> list[list[bool]]:
    raw = text.encode("utf-8")
    selected = None
    for ver, data_cap, ec_len, aligns in _VERSIONS_L:
        # 4-bit mode (0100) + 8-bit length + raw bytes + 4-bit terminator
        if len(raw) + 2 <= data_cap:
            selected = (ver, data_cap, ec_len, aligns)
            break
    if selected is None:
        raise ValueError("Text too long for QR v1-v5")
    ver, data_cap, ec_len, aligns = selected
    size = 17 + 4 * ver

    bits: list[int] = []
    def push(val: int, width: int):
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)
    push(len(raw), 8)
    for b in raw:
        push(b, 8)
    # Terminator & byte padding
    for _ in range(min(4, data_cap * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8:
        bits.append(0)
    codewords = [0] * (len(bits) // 8)
    for idx in range(len(codewords)):
        byte = 0
        for b in range(8):
            byte = (byte << 1) | bits[idx * 8 + b]
        codewords[idx] = byte
    pad = (0xEC, 0x11)
    p = 0
    while len(codewords) < data_cap:
        codewords.append(pad[p & 1])
        p += 1

    all_bytes = codewords + _rs_remainder(codewords, ec_len)
    stream = [(b >> s) & 1 for b in all_bytes for s in range(7, -1, -1)]

    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: bool):
        modules[r][c] = val
        is_func[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_core = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, in_outer and (on_border or in_core))

    # Timing patterns
    for i in range(8, size - 8):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    # Alignment patterns
    for ar in aligns:
        for ac in aligns:
            if is_func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    set_func(ar + dr, ac + dc, max(abs(dr), abs(dc)) != 1)

    # Dark module & reserve format info areas
    set_func(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(8):
        is_func[8][size - 1 - i] = True
        is_func[size - 1 - i][8] = True

    # Place data bits in upward/downward zigzag
    bit_idx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for row in rows:
            for c in (col, col - 1):
                if not is_func[row][c]:
                    modules[row][c] = bool(stream[bit_idx]) if bit_idx < len(stream) else False
                    bit_idx += 1
        col -= 2
        up = not up

    # Apply mask 0 (clean & deterministic; evaluate 4 common masks and pick lowest penalty)
    mask_fns = (
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
    )

    def build_masked(m_id: int) -> list[list[bool]]:
        fn = mask_fns[m_id]
        grid = [row[:] for row in modules]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and fn(r, c):
                    grid[r][c] = not grid[r][c]
        fb = _format_bits(m_id)
        for i in range(6):
            v = bool((fb >> i) & 1)
            grid[8][size - 1 - i] = v
            grid[i][8] = v
        grid[8][size - 7] = bool((fb >> 6) & 1)
        grid[7][8] = bool((fb >> 6) & 1)
        grid[8][size - 8] = bool((fb >> 7) & 1)
        grid[8][8] = bool((fb >> 7) & 1)
        grid[8][7] = bool((fb >> 8) & 1)
        grid[size - 7][8] = bool((fb >> 8) & 1)
        for i in range(9, 15):
            v = bool((fb >> i) & 1)
            grid[8][14 - i] = v
            grid[size - 15 + i][8] = v
        return grid

    def penalty(grid: list[list[bool]]) -> int:
        score = 0
        for r in range(size):
            run = 1
            for c in range(1, size):
                if grid[r][c] == grid[r][c - 1]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        for c in range(size):
            run = 1
            for r in range(1, size):
                if grid[r][c] == grid[r - 1][c]:
                    run += 1
                    if run == 5:
                        score += 3
                    elif run > 5:
                        score += 1
                else:
                    run = 1
        for r in range(size - 1):
            for c in range(size - 1):
                v = grid[r][c]
                if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                    score += 3
        return score

    best_grid = min((build_masked(m) for m in range(len(mask_fns))), key=penalty)
    return best_grid


def qr_svg(text: str, *, dark: str = "#0c101d", light: str = "#ffffff", quiet: int = 3) -> str:
    grid = encode_qr_matrix(text)
    size = len(grid)
    total = size + quiet * 2
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" shape-rendering="crispEdges">',
        f'<rect width="{total}" height="{total}" fill="{light}"/>',
    ]
    rects = []
    for r, row in enumerate(grid):
        for c, on in enumerate(row):
            if on:
                rects.append(f"M{c + quiet},{r + quiet}h1v1h-1z")
    parts.append(f'<path d="{"".join(rects)}" fill="{dark}"/></svg>')
    return "".join(parts)
