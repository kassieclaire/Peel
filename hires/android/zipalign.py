#!/usr/bin/env python3
"""Align an APK's uncompressed entries to 4 bytes, like Android's `zipalign -f 4`.

bin/peel-hires (build_overlay) signs the framework overlay with jarsigner after
aapt2 links it. jarsigner writes META-INF/ first, which
moves resources.arsc off its 4-byte boundary. Android then copies that table
instead of mapping it, and refuses to install any app that targets Android 11+
("Targeting R+ ... requires the resources.arsc ... aligned on a 4-byte
boundary"), Apple Music included, because every app's AssetManager loads the
framework overlays.

File contents are unchanged, so a v1 (jar) signature stays valid. Padding goes
into an extra field with Android's zipalign tag (0xD935).

usage: zipalign.py IN.apk [OUT.apk]   (OUT defaults to IN, replaced atomically)
       zipalign.py --check APK        exit 1 if a stored entry is misaligned
"""
import os
import struct
import sys
import tempfile
import zipfile

ALIGN = 4
ALIGN_TAG = 0xD935


def data_offset(path, info):
    with open(path, "rb") as f:
        f.seek(info.header_offset)
        header = f.read(30)
    name_len, extra_len = struct.unpack("<HH", header[26:30])
    return info.header_offset + 30 + name_len + extra_len


def misaligned(path):
    with zipfile.ZipFile(path) as z:
        return [i.filename for i in z.infolist()
                if i.compress_type == zipfile.ZIP_STORED and data_offset(path, i) % ALIGN]


def strip_align_field(extra):
    """Drop an earlier alignment field so re-aligning doesn't stack padding."""
    out, i = b"", 0
    while i + 4 <= len(extra):
        tag, size = struct.unpack("<HH", extra[i:i + 4])
        if tag != ALIGN_TAG:
            out += extra[i:i + 4 + size]
        i += 4 + size
    return out


def align(src, dst):
    with zipfile.ZipFile(src) as zin, \
            tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(dst)), delete=False) as tmp:
        with zipfile.ZipFile(tmp, "w") as zout:
            for info in zin.infolist():
                data = zin.read(info)
                new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                new.compress_type = info.compress_type
                new.external_attr, new.create_system = info.external_attr, info.create_system
                extra = strip_align_field(info.extra)
                if info.compress_type == zipfile.ZIP_STORED:
                    start = tmp.tell() + 30 + len(info.filename.encode()) + len(extra)
                    pad = (-(start + 4)) % ALIGN   # the field's own 4-byte header counts too
                    extra += struct.pack("<HH", ALIGN_TAG, pad) + b"\0" * pad
                new.extra = extra
                zout.writestr(new, data)
        tmp_name = tmp.name
    os.chmod(tmp_name, 0o644)
    os.replace(tmp_name, dst)


def main(argv):
    if len(argv) == 3 and argv[1] == "--check":
        bad = misaligned(argv[2])
        for name in bad:
            print(f"misaligned: {name}")
        return 1 if bad else 0
    if len(argv) not in (2, 3):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    src = argv[1]
    dst = argv[2] if len(argv) == 3 else src
    align(src, dst)
    bad = misaligned(dst)
    if bad:
        print(f"still misaligned: {bad}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
