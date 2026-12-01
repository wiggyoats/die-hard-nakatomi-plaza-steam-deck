#!/usr/bin/env python3
"""Patch Die Hard: Nakatomi Plaza v1.04 so it doesn't crash loading the level after Takagi's cutscene.

Bug: Object.lto (the game's server-side object code, stored in Nakatomi3.rez) allocates a list
object of 0x3b68 bytes with operator new: 200 entries of 0x4c bytes plus a count at +0x3b60 and a
helper pointer at +0x3b64. The constructor (0x1004c3e8) clears each entry and creates the helper,
but never sets the count to zero. On Windows the fresh heap block was zero; under Wine/Proton it
can hold leftover text, so the count is garbage (seen: 0x4547474f, "OGGE"). When a level loads,
a loop walks "count" entries, runs off the end of the 200-entry array, treats the count itself as
an object handle and the engine faults reading it (lithtech+0x5b765, read of 0x454748b7).

Fix: redirect the constructor's single call (0x10030f6a) to a stub in the unused tail of .text
that writes 0 to the count and then jumps to the original constructor.

Usage: patch_object.py <path to Nakatomi3.rez>   (patches in place, keeps a .orig-object backup)
"""
import shutil
import struct
import sys

BASE = 0x10000000
CALL_SITE = 0x10030F6A   # e8 79 b4 01 00  call 0x1004c3e8
CTOR = 0x1004C3E8
STUB = 0x1008C150        # .text slack: virtual size 0x8b14a, raw size 0x8c000 (same page, zero-filled)
SIZE_OF_IMAGE = 0xD8000  # v1.04 Object.lto (the v1.0 copy in Nakatomi.rez is 0xd6000 and not used)

ORIG_CALL = bytes.fromhex("e879b40100")
CTOR_HEAD = bytes.fromhex("568bf18bc6b9c8000000")   # push esi; mov esi,ecx; mov eax,esi; mov ecx,0xc8


def rel32(src_next, dst):
    return struct.pack("<i", dst - src_next)


def build_stub():
    code = bytearray(b"\xc7\x81\x60\x3b\x00\x00\x00\x00\x00\x00")   # mov dword [ecx+0x3b60], 0
    code += b"\xe9" + rel32(STUB + len(code) + 5, CTOR)              # jmp original constructor
    return bytes(code)


def find_object_lto(data):
    pos = 0
    while True:
        pos = data.find(b"MZ", pos)
        if pos < 0:
            return None
        if pos + 0x40 < len(data):
            pe = pos + struct.unpack_from("<I", data, pos + 0x3C)[0]
            if 0 < pe < len(data) - 0x100 and data[pe:pe + 4] == b"PE\0\0":
                base = struct.unpack_from("<I", data, pe + 24 + 28)[0]
                soi = struct.unpack_from("<I", data, pe + 24 + 56)[0]
                if base == BASE and soi == SIZE_OF_IMAGE:
                    return pos
        pos += 2


def main():
    rez = sys.argv[1]
    data = bytearray(open(rez, "rb").read())
    dll = find_object_lto(data)
    if dll is None:
        sys.exit("Object.lto v1.04 not found in " + rez + " (is the official 1.04 patch installed?)")

    call = dll + CALL_SITE - BASE          # .text raw offset == RVA in this DLL
    stub = dll + STUB - BASE
    new_call = b"\xe8" + rel32(CALL_SITE + 5, STUB)
    stub_code = build_stub()

    if data[call:call + 5] == new_call and data[stub:stub + len(stub_code)] == stub_code:
        print("Object.lto already patched")
        return
    if data[call:call + 5] != ORIG_CALL or data[dll + CTOR - BASE:dll + CTOR - BASE + len(CTOR_HEAD)] != CTOR_HEAD:
        sys.exit("unexpected bytes at the constructor call; not the v1.04 Object.lto, leaving it alone")
    if any(data[stub:stub + 32]):
        sys.exit("stub area is not empty; leaving it alone")

    shutil.copy2(rez, rez + ".orig-object")
    data[stub:stub + len(stub_code)] = stub_code
    data[call:call + 5] = new_call
    open(rez, "wb").write(data)
    print("Object.lto patched: list count now starts at zero")


if __name__ == "__main__":
    main()
