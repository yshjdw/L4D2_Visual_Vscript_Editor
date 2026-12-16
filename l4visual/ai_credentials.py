"""Windows generic credentials, scoped to one provider and exact endpoint."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import sys


class _Credential(ct.Structure):
    _fields_ = [
        ("Flags", wt.DWORD),
        ("Type", wt.DWORD),
        ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR),
        ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD),
        ("CredentialBlob", ct.c_void_p),
        ("Persist", wt.DWORD),
        ("AttributeCount", wt.DWORD),
        ("Attributes", ct.c_void_p),
        ("TargetAlias", wt.LPWSTR),
        ("UserName", wt.LPWSTR),
    ]


def _target(config):
    endpoint = config["base_url"].strip().rstrip("/")
    return "L4Visual/AI/" + config["provider"] + "/" + hashlib.sha256(endpoint.encode()).hexdigest()


def _vault():
    api = ct.WinDLL("advapi32", use_last_error=True)
    ptr = ct.POINTER(_Credential)
    api.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.POINTER(ptr)]
    api.CredWriteW.argtypes = [ptr, wt.DWORD]
    api.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
    api.CredFree.argtypes = [ct.c_void_p]
    api.CredFree.restype = None
    return api


def get_api_key(config):
    if sys.platform != "win32":
        return ""
    api = _vault()
    ptr = ct.POINTER(_Credential)()
    if not api.CredReadW(_target(config), 1, 0, ct.byref(ptr)):
        if ct.get_last_error() == 1168:  # ERROR_NOT_FOUND
            return ""
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(ptr.contents.CredentialBlob, ptr.contents.CredentialBlobSize).decode("utf-16-le")
    finally:
        api.CredFree(ptr)


def set_api_key(config, key):
    if sys.platform != "win32":
        raise OSError("Windows Credential Manager is required to save API keys.")
    api = _vault()
    target = _target(config)
    if not key:
        if not api.CredDeleteW(target, 1, 0) and ct.get_last_error() != 1168:
            raise ct.WinError(ct.get_last_error())
        return
    data = key.encode("utf-16-le")
    buffer = ct.create_string_buffer(data)
    credential = _Credential(
        Type=1,
        TargetName=target,
        CredentialBlobSize=len(data),
        CredentialBlob=ct.addressof(buffer),
        Persist=2,
        UserName=config["provider"],
    )
    if not api.CredWriteW(ct.byref(credential), 0):
        raise ct.WinError(ct.get_last_error())
