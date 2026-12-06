"""Windows DPAPI（CurrentUser）封装，用于落盘前加密邮箱授权码与 API Key。"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

_UI_FORBIDDEN = 0x01


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _call(function_name: str, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("凭证加密依赖 Windows DPAPI")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    function = getattr(crypt32, function_name)
    function.argtypes = [
        ctypes.POINTER(_Blob),
        ctypes.c_void_p,
        ctypes.POINTER(_Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_Blob),
    ]
    function.restype = wintypes.BOOL

    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    if not function(ctypes.byref(source), None, None, None, None, _UI_FORBIDDEN, ctypes.byref(result)):
        raise OSError(ctypes.get_last_error(), f"{function_name} 失败")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))


def protect(secret: str) -> bytes:
    return _call("CryptProtectData", secret.encode("utf-8"))


def unprotect(blob: bytes) -> str:
    return _call("CryptUnprotectData", bytes(blob)).decode("utf-8")
