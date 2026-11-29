"""``ARCH000`` resource archives (``resources/packed/*.a``), read-only.

Format and decoders follow Gibbed.Rebirth (zlib license). Every entry carries a
checksum, which is verified after decoding. Compression modes:

- 0: scrambled words (graphics.a, sfx.a, music.a, videos.a)
- 1: LZW blocks
- 2: raw-DEFLATE blocks; full 1024-byte blocks are ISAAC-cipher encrypted instead
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

MASK32 = 0xFFFFFFFF
MASK64 = 0xFFFFFFFFFFFFFFFF


class ArchiveError(RuntimeError):
    """A malformed archive or an entry that fails to decode."""


def name_hashes(path: str) -> tuple[int, int]:
    """The two 32-bit hashes of a lower-cased, forward-slash path (DJB2 and FNV-1a variant)."""

    hash_a, hash_b = 5381, 0x5BB2220E
    for byte in path.lower().replace("\\", "/").encode("utf-8"):
        hash_a = (hash_a * 33 + byte) & MASK32
        hash_b = ((hash_b ^ byte) * 0x1000193) & MASK32
    return hash_a, hash_b


def entry_checksum(data: bytes, seed: int = 0xABABEB98) -> int:
    """Rolling checksum over 512-byte blocks.

    A short last block is padded with bytes left over from the previous block
    (the original tool reuses its buffer), not with zeros.
    """

    checksum = seed
    block = bytearray(512)
    for start in range(0, len(data), 512):
        chunk = data[start : start + 512]
        block[: len(chunk)] = chunk
        for (word,) in struct.iter_unpack("<I", block[: (len(chunk) + 3) & ~3]):
            checksum = ((checksum >> 1) + word + ((checksum << 31) & MASK32)) & MASK32
    return checksum


@dataclass(frozen=True)
class ArchiveEntry:
    hash_a: int
    hash_b: int
    offset: int
    length: int
    checksum: int


# --- mode 0: scrambled words -------------------------------------------------

_SCRAMBLE_KEY = 0xF9524287


def _unscramble(data: bytes, entry: ArchiveEntry) -> bytes:
    """XOR each word with a xorshift stream and permute its bytes by the stream's low nibble.

    The original extractor reads whole words, so a trailing partial word is
    completed with the bytes that follow the entry in the archive.
    """

    padded_length = (entry.length + 3) & ~3
    block = data[entry.offset : entry.offset + padded_length]
    block += bytes(padded_length - len(block))
    state = (entry.hash_b ^ _SCRAMBLE_KEY) | 1
    output = bytearray(padded_length)
    for position in range(0, padded_length, 4):
        word = struct.unpack_from("<I", block, position)[0] ^ state
        b0, b1, b2, b3 = word.to_bytes(4, "little")
        nibble = state & 0xF
        if nibble == 9:
            b0, b1, b2, b3 = b1, b0, b3, b2
        elif nibble == 13:
            b0, b1, b2, b3 = b2, b3, b0, b1
        elif nibble == 2:
            b0, b1, b2, b3 = b3, b2, b1, b0
        output[position : position + 4] = (b0, b1, b2, b3)
        state ^= (state << 8) & MASK32
        state ^= state >> 9
        state ^= (state << 23) & MASK32
    return bytes(output[: entry.length])


# --- mode 1: LZW -------------------------------------------------------------

_LZW_CAPACITY = 4096


def _lzw_decode(data: bytes, offset: int, length: int) -> bytes:
    output = bytearray()
    # Dictionary: parallel lists of (parent code, last byte); roots have parent -1.
    parents: list[int] = []
    last_bytes: list[int] = []

    def reset() -> None:
        parents[:] = [-1] * 256
        last_bytes[:] = range(256)

    def expand(code: int) -> bytes:
        if not 0 <= code < len(parents):
            raise ArchiveError(f"invalid LZW code {code}")
        values = bytearray()
        while code != -1:
            values.append(last_bytes[code])
            code = parents[code]
            if len(values) > _LZW_CAPACITY:
                raise ArchiveError("cyclic LZW dictionary entry")
        values.reverse()
        return bytes(values)

    reset()
    code_bits = 8
    cursor = offset
    while len(output) < length:
        if cursor + 4 > len(data):
            raise ArchiveError("truncated LZW block header")
        (block_length,) = struct.unpack_from("<I", data, cursor)
        block = data[cursor + 4 : cursor + 4 + block_length]
        cursor += 4 + block_length
        if len(block) != block_length:
            raise ArchiveError("truncated LZW block")

        bit_buffer = bit_count = position = 0

        def read_code(bits: int) -> int:
            nonlocal bit_buffer, bit_count, position
            while bit_count < bits:
                if position >= len(block):
                    raise ArchiveError("unexpected end of LZW bitstream")
                bit_buffer = ((bit_buffer << 8) | block[position]) & MASK32
                position += 1
                bit_count += 8
            bit_count -= bits
            return (bit_buffer >> bit_count) & ((1 << bits) - 1)

        previous = read_code(code_bits)
        chunk = expand(previous)
        output += chunk
        while position < len(block):
            if len(parents) + 1 >= _LZW_CAPACITY:
                reset()
                code_bits = 8
                previous = read_code(code_bits)
                chunk = expand(previous)
                output += chunk
                continue
            while len(parents) >= 1 << code_bits:
                code_bits += 1
            code = read_code(code_bits)
            if code > len(parents):
                raise ArchiveError("invalid future LZW code")
            if code == len(parents):  # the code being defined right now
                parents.append(previous)
                last_bytes.append(chunk[0])
                chunk = expand(code)
            else:
                chunk = expand(code)
                parents.append(previous)
                last_bytes.append(chunk[0])
            output += chunk
            previous = code

    if len(output) != length:
        raise ArchiveError(f"LZW length mismatch: expected {length}, got {len(output)}")
    return bytes(output)


# --- mode 2: DEFLATE + ISAAC cipher -----------------------------------------


class _IsaacCipher:
    """Bob Jenkins' ISAAC generator, seeded from the entry's second name hash."""

    SIZE = 256

    def __init__(self, seed: int) -> None:
        seed &= MASK32
        low = (seed ^ (((seed ^ ((seed << 15) & MASK64)) << 8) & MASK64) ^ (seed >> 9)) & MASK32
        pcg = ((seed << 32) | low) & MASK64
        self.results = []
        for _ in range(self.SIZE):  # PCG32 output fills the initial results
            xorshifted = ((pcg >> 27) ^ (pcg >> 45)) & MASK32
            rotation = pcg >> 59
            self.results.append(((xorshifted >> rotation) | (xorshifted << (-rotation & 31))) & MASK32)
            pcg = (pcg * 6364136223846793005 + 127) & MASK64
        self.memory = [0] * self.SIZE
        self.a = self.b = self.c = 0
        self.index = 0
        self._seed_memory()

    @staticmethod
    def _mix(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int) -> list[int]:
        a ^= (b << 11) & MASK32; d = (d + a) & MASK32; b = (b + c) & MASK32
        b ^= c >> 2;             e = (e + b) & MASK32; c = (c + d) & MASK32
        c ^= (d << 8) & MASK32;  f = (f + c) & MASK32; d = (d + e) & MASK32
        d ^= e >> 16;            g = (g + d) & MASK32; e = (e + f) & MASK32
        e ^= (f << 10) & MASK32; h = (h + e) & MASK32; f = (f + g) & MASK32
        f ^= g >> 4;             a = (a + f) & MASK32; g = (g + h) & MASK32
        g ^= (h << 8) & MASK32;  b = (b + g) & MASK32; h = (h + a) & MASK32
        h ^= a >> 9;             c = (c + h) & MASK32; a = (a + b) & MASK32
        return [a, b, c, d, e, f, g, h]

    def _seed_memory(self) -> None:
        values = [0x9E3779B9] * 8
        for _ in range(4):
            values = self._mix(*values)
        for source in (self.results, self.memory):  # two passes, as in ISAAC's randinit
            for start in range(0, self.SIZE, 8):
                values = self._mix(*((v + source[start + i]) & MASK32 for i, v in enumerate(values)))
                self.memory[start : start + 8] = values
        self._refill()

    def _refill(self) -> None:
        memory, results = self.memory, self.results
        self.c = (self.c + 1) & MASK32
        self.b = (self.b + self.c) & MASK32
        half = self.SIZE // 2
        for index in range(self.SIZE):
            match index % 4:
                case 0: self.a ^= (self.a << 13) & MASK32
                case 1: self.a ^= self.a >> 6
                case 2: self.a ^= (self.a << 2) & MASK32
                case 3: self.a ^= self.a >> 16
            x = memory[index]
            self.a = (self.a + memory[(index + half) % self.SIZE]) & MASK32
            y = (memory[(x >> 2) & 0xFF] + self.a + self.b) & MASK32
            memory[index] = y
            self.b = (memory[(y >> 10) & 0xFF] + x) & MASK32
            results[index] = self.b

    def next_word(self) -> int:
        value = self.results[self.index]
        self.index += 1
        if self.index == self.SIZE:
            self._refill()
            self.index = 0
        return value


def _inflate_blocks(data: bytes, entry: ArchiveEntry) -> bytes:
    output = bytearray()
    cursor = entry.offset
    cipher: _IsaacCipher | None = None
    encrypted = False  # once a block is encrypted, the rest of the entry is too
    while True:
        if cursor + 4 > len(data):
            raise ArchiveError("truncated DEFLATE block header")
        (flags,) = struct.unpack_from("<I", data, cursor)
        block_length = flags & 0x7FFFFFFF
        is_last = bool(flags & 0x80000000)
        block = data[cursor + 4 : cursor + 4 + block_length]
        cursor += 4 + block_length
        if len(block) != block_length:
            raise ArchiveError("truncated DEFLATE block")

        if encrypted or (not is_last and block_length == 1024):
            encrypted = True
            cipher = cipher or _IsaacCipher(entry.hash_b)
            plain = bytearray(block)
            for position in range(0, len(plain), 4):
                key = cipher.next_word().to_bytes(4, "little")
                for i in range(min(4, len(plain) - position)):
                    plain[position + i] ^= key[i]
            output += plain
        else:
            # Chunks may lack the end-of-stream marker; decompressobj keeps what it decoded
            # and the length and checksum checks catch real corruption.
            try:
                inflater = zlib.decompressobj(wbits=-15)
                output += inflater.decompress(block) + inflater.flush()
            except zlib.error as error:
                raise ArchiveError(f"raw DEFLATE failed: {error}") from error

        if len(output) > entry.length:
            raise ArchiveError("DEFLATE output exceeds the entry length")
        if is_last:
            break
    if len(output) != entry.length:
        raise ArchiveError(f"DEFLATE length mismatch: expected {entry.length}, got {len(output)}")
    return bytes(output)


# --- reader ------------------------------------------------------------------


class Archive:
    """One ``.a`` file loaded into memory."""

    MAGIC = b"ARCH000"

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._data = self.path.read_bytes()
        if len(self._data) < 14 or not self._data.startswith(self.MAGIC):
            raise ArchiveError(f"not an ARCH000 archive: {self.path}")
        self.mode = self._data[7]
        table_offset, count = struct.unpack_from("<IH", self._data, 8)
        if table_offset + count * 20 > len(self._data):
            raise ArchiveError(f"entry table runs past the end of {self.path}")
        self.entries = tuple(
            ArchiveEntry(*fields) for fields in struct.iter_unpack("<5I", self._data[table_offset : table_offset + count * 20])
        )
        self._by_hash = {(entry.hash_a, entry.hash_b): entry for entry in self.entries}

    def __contains__(self, path: str) -> bool:
        return name_hashes(path) in self._by_hash

    def find(self, path: str) -> ArchiveEntry | None:
        return self._by_hash.get(name_hashes(path))

    def read(self, path: str) -> bytes | None:
        """Decoded bytes of ``path`` (e.g. ``resources/gfx/grid/grid_pit.anm2``), or None if absent."""

        entry = self.find(path)
        return None if entry is None else self.read_entry(entry, label=path)

    def read_entry(self, entry: ArchiveEntry, *, label: str = "") -> bytes:
        if self.mode == 0:
            data = _unscramble(self._data, entry)
        elif self.mode == 1:
            data = _lzw_decode(self._data, entry.offset, entry.length)
        elif self.mode == 2:
            data = _inflate_blocks(self._data, entry)
        else:
            raise ArchiveError(f"unsupported archive mode {self.mode} in {self.path}")
        if entry_checksum(data) != entry.checksum:
            name = label or f"entry 0x{entry.hash_a:08X}"
            raise ArchiveError(f"checksum mismatch for {name} in {self.path.name}")
        return data


class ArchiveStack:
    """Several archives searched newest-first, like the game's resource layers."""

    # Newest layer first; graphics.a is the base (Rebirth) layer.
    GAME_ORDER = ("repentance.a", "afterbirthp.a", "afterbirth.a", "resources.a", "graphics.a")

    def __init__(self, archives: list[Archive]) -> None:
        self.archives = archives

    @classmethod
    def from_packed_dir(cls, packed_dir: Path, names: tuple[str, ...] = GAME_ORDER) -> "ArchiveStack":
        return cls([Archive(packed_dir / name) for name in names if (packed_dir / name).is_file()])

    def read(self, path: str) -> bytes | None:
        for archive in self.archives:
            data = archive.read(path)
            if data is not None:
                return data
        return None
