"""Independent algorithm-level references; no RTL model is reused here."""
import math

# ---- AES-128 (FIPS-197) -----------------------------------------------------------------
def _gmul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = ((a << 1) ^ 0x11b) if a & 0x80 else a << 1
        b >>= 1
    return r & 0xff


def _make_sbox():
    sbox = []
    for x in range(256):
        inv = 0
        if x:
            inv = next(y for y in range(1, 256) if _gmul(x, y) == 1)
        s = inv
        for shift in range(1, 5):
            s ^= ((inv << shift) | (inv >> (8 - shift))) & 0xff
        sbox.append(s ^ 0x63)
    return sbox


SBOX = _make_sbox()
assert SBOX[0] == 0x63 and SBOX[0x53] == 0xed


def aes_expand(key):
    words = [list(key[4 * i:4 * i + 4]) for i in range(4)]
    rcon = 1
    for i in range(4, 44):
        t = words[i - 1][:]
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _gmul(rcon, 2)
        words.append([a ^ b for a, b in zip(words[i - 4], t)])
    return [sum((words[4 * r + c] for c in range(4)), []) for r in range(11)]


def aes_encrypt(block, key):
    rk = aes_expand(key)
    s = [b ^ k for b, k in zip(block, rk[0])]
    for rnd in range(1, 11):
        s = [SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]       # ShiftRows (column-major)
        if rnd != 10:
            t = []
            for c in range(4):
                col = s[4 * c:4 * c + 4]
                t += [_gmul(col[0], 2) ^ _gmul(col[1], 3) ^ col[2] ^ col[3],
                      col[0] ^ _gmul(col[1], 2) ^ _gmul(col[2], 3) ^ col[3],
                      col[0] ^ col[1] ^ _gmul(col[2], 2) ^ _gmul(col[3], 3),
                      _gmul(col[0], 3) ^ col[1] ^ col[2] ^ _gmul(col[3], 2)]
            s = t
        s = [b ^ k for b, k in zip(s, rk[rnd])]
    return bytes(s)


# ---- elementwise nonlinear references ----------------------------------------------------
def softmax(x):
    m = max(x)
    e = [math.exp(v - m) for v in x]
    s = sum(e)
    return [v / s for v in e]


def log_softmax(x):
    m = max(x)
    lse = m + math.log(sum(math.exp(v - m) for v in x))
    return [v - lse for v in x]


def rmsnorm(x, gamma, eps):
    ms = sum(v * v for v in x) / len(x)
    return [g * v / math.sqrt(ms + eps) for v, g in zip(x, gamma)]


def silu(x):
    return x / (1 + math.exp(-x))


def gelu(x):
    return 0.5 * x * (1 + math.erf(x / math.sqrt(2)))


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def lstm_step(i, f, g, o, c):
    """Gate pre-activations -> new cell and hidden state."""
    c2 = sigmoid(f) * c + sigmoid(i) * math.tanh(g)
    return c2, sigmoid(o) * math.tanh(c2)


def rope(x0, x1, turns):
    c, s = math.cos(2 * math.pi * turns), math.sin(2 * math.pi * turns)
    return x0 * c - x1 * s, x0 * s + x1 * c


def rotr32(x, n):
    return ((x >> n) | (x << (32 - n))) & 0xFFFFFFFF


def sha_sigma(x):
    """SHA-256 Sigma0, Sigma1, sigma0, sigma1."""
    return (rotr32(x, 2) ^ rotr32(x, 13) ^ rotr32(x, 22), rotr32(x, 6) ^ rotr32(x, 11) ^ rotr32(x, 25),
            rotr32(x, 7) ^ rotr32(x, 18) ^ (x >> 3), rotr32(x, 17) ^ rotr32(x, 19) ^ (x >> 10))


def xorshift32(x):
    x ^= (x << 13) & 0xFFFFFFFF
    x ^= x >> 17
    x ^= (x << 5) & 0xFFFFFFFF
    return x


def crc32c_table():
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ (0x82F63B78 if c & 1 else 0)
        table.append(c)
    return table


def crc32c(data, crc=0xFFFFFFFF):
    t = crc32c_table()
    for b in data:
        crc = t[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


def gf_tables(poly=0x11D):
    exp, log = [0] * 512, [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= poly
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


def gf_mul(a, b):
    exp, log = gf_tables()
    return 0 if a == 0 or b == 0 else exp[log[a] + log[b]]


def rs_generator(nsym):
    exp, _ = gf_tables()
    g = [1]
    for i in range(nsym):
        nxt = [0] * (len(g) + 1)
        for j, c in enumerate(g):
            nxt[j] ^= gf_mul(c, 1) if False else c          # x * g
            nxt[j + 1] ^= gf_mul(c, exp[i])
        g = nxt
    return g                                               # high degree first, monic


def rs_parity(msg, nsym):
    g = rs_generator(nsym)
    r = [0] * nsym
    for m in msg:
        fb = m ^ r[0]
        r = r[1:] + [0]
        for i in range(nsym):
            r[i] ^= gf_mul(fb, g[i + 1])
    return r


def rs_syndromes(codeword, nsym):
    exp, _ = gf_tables()
    out = []
    for i in range(nsym):
        s = 0
        for c in codeword:
            s = gf_mul(s, exp[i]) ^ c
        out.append(s)
    return out
