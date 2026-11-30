"""Test-only AES-CBC *encrypt* (the shipped code only decrypts).

``cryptography`` is optional and not installed in the test env, so building a
ciphertext for a key-rotation scenario uses the module's own S-box and key
schedule. Verified against FIPS-197 in ``test_resolver_hardening``.
"""

from __future__ import annotations

from anime_sh.resolvers.flixcloud.crypto import _SBOX, _expand_key, _mul


def _encrypt_block(block: bytes, rk: list[list[int]]) -> bytes:
    nr = len(rk) - 1
    s = [a ^ b for a, b in zip(block, rk[0], strict=True)]
    for r in range(1, nr + 1):
        s = [_SBOX[b] for b in s]
        t = [0] * 16  # shift rows (column-major state)
        for c in range(4):
            for row in range(4):
                t[c * 4 + row] = s[((c + row) % 4) * 4 + row]
        s = t
        if r != nr:  # mix columns
            n: list[int] = []
            for c in range(4):
                a0, a1, a2, a3 = s[c * 4:c * 4 + 4]
                n += [
                    _mul(a0, 2) ^ _mul(a1, 3) ^ a2 ^ a3,
                    a0 ^ _mul(a1, 2) ^ _mul(a2, 3) ^ a3,
                    a0 ^ a1 ^ _mul(a2, 2) ^ _mul(a3, 3),
                    _mul(a0, 3) ^ a1 ^ a2 ^ _mul(a3, 2),
                ]
            s = n
        s = [a ^ b for a, b in zip(s, rk[r], strict=True)]
    return bytes(s)


def aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """PKCS7-pad ``data`` and encrypt it AES-CBC."""
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    rk = _expand_key(key)
    out, prev = bytearray(), iv
    for off in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[off:off + 16], prev, strict=True))
        prev = _encrypt_block(blk, rk)
        out += prev
    return bytes(out)
