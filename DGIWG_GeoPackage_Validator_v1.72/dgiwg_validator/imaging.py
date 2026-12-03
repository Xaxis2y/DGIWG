# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 Eui Soo SON
"""Stdlib-only tile image header inspection (introduced in v1.66).

Used by Req 5 (tile encoding: WEBP not allowed), Req 26 (stored tile pixel
dimensions) and Req 33 (gridded coverage tile encoding).  Reading the image
header is enough for all three questions, so every stored tile can be
inspected instead of a LIMIT-N sample:

    PNG   width/height from IHDR, plus bit depth and colour type
    JPEG  width/height from the first SOFn marker
    TIFF  width/height, BitsPerSample, SamplesPerPixel, SampleFormat
    WEBP  width/height from the VP8 / VP8L / VP8X chunk

No pixel data is decoded.  Pillow is used only by callers as a fallback when
a header cannot be parsed.
"""

# Bytes fetched per tile for header parsing.  JPEG SOF markers normally sit in
# the first few kB; a tile whose header is not found in this prefix is
# re-read in full by the caller.
HEADER_PREFIX_BYTES = 65536


def _png(raw):
    if len(raw) < 29 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        return None
    w = int.from_bytes(raw[16:20], "big")
    h = int.from_bytes(raw[20:24], "big")
    return {"format": "PNG", "width": w, "height": h,
            "bit_depth": raw[24], "color_type": raw[25]}


_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg(raw):
    if len(raw) < 4 or raw[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(raw)
    while i + 4 <= n:
        if raw[i] != 0xFF:
            return {"format": "JPEG", "width": None, "height": None, "truncated": False}
        marker = raw[i + 1]
        if marker == 0xFF:          # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xD9:          # EOI before SOF
            break
        seg_len = int.from_bytes(raw[i + 2:i + 4], "big")
        if marker in _SOF_MARKERS:
            if i + 9 > n:
                break
            h = int.from_bytes(raw[i + 5:i + 7], "big")
            w = int.from_bytes(raw[i + 7:i + 9], "big")
            return {"format": "JPEG", "width": w, "height": h}
        i += 2 + seg_len
    return {"format": "JPEG", "width": None, "height": None, "truncated": True}


def _tiff(raw):
    if len(raw) < 8:
        return None
    if raw[:4] == b"II*\x00":
        bo = "little"
    elif raw[:4] == b"MM\x00*":
        bo = "big"
    else:
        return None
    info = {"format": "TIFF", "width": None, "height": None,
            "bits_per_sample": None, "samples_per_pixel": 1, "sample_format": 1}
    off = int.from_bytes(raw[4:8], bo)
    if off + 2 > len(raw):
        info["truncated"] = True
        return info
    count = int.from_bytes(raw[off:off + 2], bo)
    sizes = {1: 1, 3: 2, 4: 4}
    for e in range(count):
        p = off + 2 + e * 12
        if p + 12 > len(raw):
            info["truncated"] = True
            break
        tag = int.from_bytes(raw[p:p + 2], bo)
        typ = int.from_bytes(raw[p + 2:p + 4], bo)
        cnt = int.from_bytes(raw[p + 4:p + 8], bo)
        if typ not in sizes:
            continue
        sz = sizes[typ]
        if cnt * sz <= 4:
            val = int.from_bytes(raw[p + 8:p + 8 + sz], bo)
        else:
            # value stored elsewhere: read the first element
            vo = int.from_bytes(raw[p + 8:p + 12], bo)
            if vo + sz > len(raw):
                continue
            val = int.from_bytes(raw[vo:vo + sz], bo)
        if tag == 256:
            info["width"] = val
        elif tag == 257:
            info["height"] = val
        elif tag == 258:
            info["bits_per_sample"] = val
        elif tag == 277:
            info["samples_per_pixel"] = val
        elif tag == 339:
            info["sample_format"] = val
    return info


def _webp(raw):
    if len(raw) < 16 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        return None
    info = {"format": "WEBP", "width": None, "height": None}
    chunk = raw[12:16]
    try:
        if chunk == b"VP8 " and len(raw) >= 30:
            info["width"] = int.from_bytes(raw[26:28], "little") & 0x3FFF
            info["height"] = int.from_bytes(raw[28:30], "little") & 0x3FFF
        elif chunk == b"VP8L" and len(raw) >= 25:
            b = raw[21:25]
            info["width"] = 1 + (((b[1] & 0x3F) << 8) | b[0])
            info["height"] = 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        elif chunk == b"VP8X" and len(raw) >= 30:
            info["width"] = 1 + int.from_bytes(raw[24:27], "little")
            info["height"] = 1 + int.from_bytes(raw[27:30], "little")
    except Exception:
        pass
    return info


def image_info(blob):
    """Return a dict describing the tile image header, or None if the bytes
    are not a recognised PNG / JPEG / TIFF / WEBP image.

    Keys: format, width, height (None when not found), plus format-specific
    keys (bit_depth/color_type for PNG; bits_per_sample/samples_per_pixel/
    sample_format for TIFF) and truncated=True when the header ran past the
    supplied bytes.
    """
    if blob is None:
        return None
    raw = bytes(blob)
    for fn in (_png, _jpeg, _tiff, _webp):
        info = fn(raw)
        if info is not None:
            return info
    return None


def is_webp(blob):
    raw = bytes(blob[:12]) if blob is not None else b""
    return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
