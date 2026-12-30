"""Windows handle checks for the synthetic review desk."""
import contextlib
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import sys
import types

kernel = C.WinDLL("kernel32", use_last_error=True)


def api(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


open_handle = api("CreateFileW", W.HANDLE, W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID,
                  W.DWORD, W.DWORD, W.HANDLE)
close_handle = api("CloseHandle", W.BOOL, W.HANDLE)
final_name = api("GetFinalPathNameByHandleW", W.DWORD, W.HANDLE, W.LPWSTR, W.DWORD, W.DWORD)
get_info = api("GetFileInformationByHandleEx", W.BOOL, W.HANDLE, C.c_int, W.LPVOID, W.DWORD)
INVALID = C.c_void_p(-1).value


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse(data):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate JSON member")
        return obj
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)


def canonical(raw):
    path = Path(raw)
    require(str(path) == raw and re.fullmatch(r"[A-Z]:\\", path.anchor), "noncanonical drive path")
    for part in path.parts[1:]:
        require(re.fullmatch(r"[A-Za-z0-9_. -]+", part) and not part.endswith((".", " "))
                and not Path(part).is_reserved(), "unsafe path component")
    return path


@contextlib.contextmanager
def pinned_handle(path, directory):
    # Deny concurrent write/delete while inspecting the final handle and its ancestors.
    access = 0x80 if directory else 0x80000000
    handle = open_handle(str(path), access, 1, None, 3, 0x02200000, None)
    if handle == INVALID:
        raise OSError(C.get_last_error(), "cannot pin file or ancestor", str(path))
    try:
        attrs = (W.DWORD * 2)()
        require(get_info(handle, 9, attrs, C.sizeof(attrs)), "attribute lookup failed")
        require(not attrs[0] & 0x400 and bool(attrs[0] & 0x10) == directory,
                "reparse point or wrong object type")
        buf = C.create_unicode_buffer(32768)
        size = final_name(handle, buf, len(buf), 0)
        require(0 < size < len(buf) and buf.value == "\\\\?\\" + str(path), "redirect or path alias")
        if directory:
            yield None
        else:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            handle = INVALID  # fd now owns the handle
            with os.fdopen(fd, "rb") as stream:
                require(os.fstat(stream.fileno()).st_nlink == 1, "hardlink alias")
                yield stream
    finally:
        if handle != INVALID:
            close_handle(handle)


def read_exact(expected, request, *, consume=None):
    """expected comes from the independently pinned policy, never from request."""
    require(type(request) is dict and request == expected, "wrong membership, role or digest")
    paths = [canonical(name) for name in expected]
    require(len({str(p).casefold() for p in paths}) == len(paths), "aliased paths")
    with contextlib.ExitStack() as stack:
        directories = {d for p in paths for d in p.parents}
        for directory in sorted(directories, key=lambda p: (len(p.parts), str(p))):
            stack.enter_context(pinned_handle(directory, True))
        streams = {str(p): stack.enter_context(pinned_handle(p, False)) for p in paths}
        # No bytes are read until every requested handle passes the preflight.
        out = {}
        for name, stream in streams.items():
            if consume is not None:
                consume(name)
            data = stream.read()
            require(sha(data) == expected[name]["sha256"], "content digest mismatch")
            out[name] = data
        return out
