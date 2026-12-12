"""Firmware-level erase on Windows.

NVMe: IOCTL_STORAGE_REINITIALIZE_MEDIA (Windows 10 1903+) asks the drive's own
controller to sanitize every cell, including the spare area that software can
never reach. CryptoErase destroys the internal encryption key (instant);
BlockErase physically erases every block (slower).

SATA SSDs: Windows' storage stack blocks ATA SECURITY ERASE commands from user
mode, so this module does not attempt them. The engine falls back to a full
overwrite and labels the result honestly.

NOTE: needs testing on real hardware before release. It is never used in demo mode.
"""
from __future__ import annotations

import ctypes
import struct

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
OPEN_EXISTING = 3
INVALID_HANDLE = ctypes.c_void_p(-1).value

# CTL_CODE(IOCTL_STORAGE_BASE=0x2D, 0x0590, METHOD_BUFFERED, FILE_WRITE_ACCESS)
IOCTL_STORAGE_REINITIALIZE_MEDIA = (0x2D << 16) | (0x2 << 14) | (0x0590 << 2) | 0

SANITIZE_BLOCK_ERASE = 1
SANITIZE_CRYPTO_ERASE = 2


class FirmwareEraseError(RuntimeError):
    pass


def sanitize_nvme(path: str, method: int, timeout_s: int = 3600) -> None:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    handle = k32.CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                             None, OPEN_EXISTING, 0, None)
    if handle in (None, INVALID_HANDLE):
        raise FirmwareEraseError(f"Cannot open drive (error {ctypes.get_last_error()}). Run as administrator.")
    try:
        # STORAGE_REINITIALIZE_MEDIA { ULONG Version; ULONG Size; ULONG TimeoutInSeconds; ULONG SanitizeOption bits }
        buf = ctypes.create_string_buffer(struct.pack("<IIII", 16, 16, timeout_s, method & 0xF))
        returned = ctypes.c_ulong(0)
        ok = k32.DeviceIoControl(ctypes.c_void_p(handle), IOCTL_STORAGE_REINITIALIZE_MEDIA,
                                 buf, 16, None, 0, ctypes.byref(returned), None)
        if not ok:
            code = ctypes.get_last_error()
            raise FirmwareEraseError(f"Drive refused the sanitize command (error {code})")
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))
