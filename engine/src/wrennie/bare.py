"""A picture without what is written beside it.

A phone notes in every photo where it was taken, to a few feet, along with when, and on which phone.
The station's picture is shown to whoever a share link is sent to, so none of that may go with it.
The picture itself isn't touched: its file is taken apart into the pieces its format is made of, and
only those a browser needs to draw it are kept. (Which way up a photo is held is one of the notes: it
is written afresh, by itself, or a phone's photos would lie on their side.) Whatever follows the
picture in the file, as some phones add a second picture or a short video, is left out as well.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Iterator

UPRIGHT = 1
_MARKER = re.compile(rb"\xff+[^\xff\x00\xd0-\xd7]")  # where the drawn part of a JPEG ends or pauses
_PNG = b"\x89PNG\r\n\x1a\n"
_PNG_KEPT = frozenset(
    b"IHDR PLTE IDAT IEND tRNS gAMA cHRM sRGB iCCP sBIT bKGD pHYs cICP mDCV cLLI acTL fcTL fdAT".split()
)
_WEBP_KEPT = frozenset((b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"))


class NotWhole(ValueError):
    """The file isn't put together as its format says."""


def bare(data: bytes) -> bytes:
    """A JPEG, PNG, WebP or GIF with nothing written beside the picture. Raises ``NotWhole``."""
    try:
        if data[:3] == b"\xff\xd8\xff":
            return _jpeg(data)
        if data.startswith(_PNG):
            return _png(data)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(data)
        if data[:4] == b"GIF8":
            return _gif(data)
    except (IndexError, struct.error) as exc:
        raise NotWhole("it ends too soon") from exc
    raise NotWhole("it isn't a kind of picture that is known")


def _way_up(tiff: bytes) -> int:
    """Which way up the photo is, by its notes (``tiff``: what follows "Exif" in them)."""
    try:
        order = {b"II": "<", b"MM": ">"}[tiff[:2]]
        at = struct.unpack_from(order + "I", tiff, 4)[0]
        for k in range(struct.unpack_from(order + "H", tiff, at)[0]):
            tag, kind, _count, value = struct.unpack_from(order + "HHIH", tiff, at + 2 + 12 * k)
            if (tag, kind) == (0x0112, 3) and 1 <= value <= 8:
                return value
    except (KeyError, struct.error):
        pass
    return UPRIGHT


def _only(way_up: int) -> bytes:
    """Notes that say which way up a photo is, and nothing else."""
    return struct.pack("<2sHIHHHIHHI", b"II", 42, 8, 1, 0x0112, 3, 1, way_up, 0, 0)


def _jpeg(data: bytes) -> bytes:
    way_up, kept, at = UPRIGHT, [], 2
    while True:
        if data[at] != 0xFF:
            raise NotWhole("a piece of it is missing")
        while data[at] == 0xFF:
            at += 1
        kind = data[at]
        at += 1
        if kind == 0xD9:  # the end of the picture, whatever comes after it
            break
        if kind == 0x01 or 0xD0 <= kind <= 0xD7:
            continue
        size = struct.unpack_from(">H", data, at)[0]
        end = at + size
        if size < 2 or end > len(data):
            raise NotWhole("it ends too soon")
        body = data[at + 2 : end]
        if kind == 0xE1 and body.startswith(b"Exif\x00\x00") and way_up == UPRIGHT:
            way_up = _way_up(body[6:])
        # Its own notes (APP0 to APP15) and remarks: only what says how its colors are meant is kept.
        meant = (
            (kind == 0xE0 and body.startswith(b"JFIF\x00"))
            or (kind == 0xE2 and body.startswith(b"ICC_PROFILE\x00"))
            or (kind == 0xEE and body.startswith(b"Adobe"))
        )
        if meant or not (0xE0 <= kind <= 0xEF or kind == 0xFE):
            kept.append(bytes((0xFF, kind)) + data[at:end])
        at = end
        if kind == 0xDA:  # what is drawn follows, up to the next piece
            stop = _MARKER.search(data, at)
            if stop is None:  # (cut short: a browser still shows what there is)
                kept.append(data[at:])
                break
            kept.append(data[at : stop.start()])
            at = stop.start()
    if way_up != UPRIGHT:
        notes = b"Exif\x00\x00" + _only(way_up)
        first = 1 if kept and kept[0][1] == 0xE0 else 0
        kept.insert(first, b"\xff\xe1" + struct.pack(">H", len(notes) + 2) + notes)
    return b"\xff\xd8" + b"".join(kept) + b"\xff\xd9"


def _png(data: bytes) -> bytes:
    import zlib

    kept, at = [_PNG], len(_PNG)
    while True:
        size, kind = struct.unpack_from(">I4s", data, at)
        end = at + 12 + size
        if end > len(data):
            raise NotWhole("it ends too soon")
        if kind in _PNG_KEPT:
            kept.append(data[at:end])
        elif kind == b"eXIf" and (way_up := _way_up(data[at + 8 : end - 4])) != UPRIGHT:
            notes = kind + _only(way_up)
            kept.append(struct.pack(">I", len(notes) - 4) + notes + struct.pack(">I", zlib.crc32(notes)))
        at = end
        if kind == b"IEND":
            return b"".join(kept)


def _webp(data: bytes) -> bytes:
    kept: list[tuple[bytes, bytes]] = []
    way_up = UPRIGHT
    at, end = 12, min(len(data), 8 + struct.unpack_from("<I", data, 4)[0])
    while at + 8 <= end:
        kind, size = struct.unpack_from("<4sI", data, at)
        if at + 8 + size > end:
            raise NotWhole("it ends too soon")
        body = data[at + 8 : at + 8 + size]
        if kind == b"EXIF":
            way_up = _way_up(body.removeprefix(b"Exif\x00\x00"))
        elif kind in _WEBP_KEPT:
            kept.append((kind, body))
        at += 8 + size + size % 2
    if not kept:
        raise NotWhole("there is no picture in it")
    if kept[0][0] == b"VP8X":  # (its first byte says which notes there are)
        flags = kept[0][1][0] & ~0x0C | (0x08 if way_up != UPRIGHT else 0)
        kept[0] = (b"VP8X", bytes((flags,)) + kept[0][1][1:])
        if way_up != UPRIGHT:
            kept.append((b"EXIF", _only(way_up)))
    pieces = b"".join(k + struct.pack("<I", len(b)) + b + b"\x00" * (len(b) % 2) for k, b in kept)
    return b"RIFF" + struct.pack("<I", 4 + len(pieces)) + b"WEBP" + pieces


def _gif(data: bytes) -> bytes:
    def blocks(at: int) -> Iterator[int]:
        """The places after each of the small blocks a piece is made of, up to the empty one."""
        while True:
            size = data[at]
            at += 1 + size
            yield at
            if size == 0:
                return

    at = 13 + (3 * 2 ** ((data[10] & 7) + 1) if data[10] & 0x80 else 0)
    kept = [data[:at]]
    while True:
        start, kind = at, data[at]
        if kind == 0x3B:
            return b"".join(kept) + b"\x3b"
        if kind == 0x2C:
            at += 10 + (3 * 2 ** ((data[at + 9] & 7) + 1) if data[at + 9] & 0x80 else 0) + 1
            keep = True
        elif kind == 0x21:
            # (Of what others add, only how often it is played again.)
            keep = data[at + 1] == 0xF9 or data[at + 3 : at + 14] in (b"NETSCAPE2.0", b"ANIMEXTS1.0")
            at += 2
        else:
            raise NotWhole("a piece of it is missing")
        *_, at = blocks(at)
        if at > len(data):
            raise NotWhole("it ends too soon")
        if keep:
            kept.append(data[start:at])
