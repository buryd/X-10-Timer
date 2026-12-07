"""Windows helpers: stay awake, and start the timer when the shack PC logs on."""

from __future__ import annotations

import os
import sys

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ERROR_ALREADY_EXISTS = 183


def already_running() -> bool:
    """One scheduler per PC. Two copies would both try to own the COM port."""
    if sys.platform != "win32":
        return False
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel.CreateMutexW(None, False, "Local\\X10ShackTimer")
    if not handle:
        return False
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return True
    # The handle has to stay open for the life of the process. Stash it on the function.
    already_running.handle = handle  # type: ignore[attr-defined]
    return False


def set_keep_awake(enabled: bool) -> None:
    """Keep the PC from sleeping. The monitor may still turn off."""
    if sys.platform != "win32":
        return
    import ctypes
    flag = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if enabled else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(flag)


def pythonw_executable() -> str:
    exe = sys.executable
    candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(candidate):
        return candidate
    return exe


def project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def startup_cmd_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup", "X10 Shack Timer.cmd")


def set_run_at_logon(enabled: bool) -> None:
    path = startup_cmd_path()
    if not enabled:
        if os.path.exists(path):
            os.remove(path)
        return
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    root = project_root()
    vendor = os.path.join(root, "vendor")
    command = (
        "@echo off\r\n"
        f"cd /d \"{root}\"\r\n"
        f"set PYTHONPATH={vendor};%PYTHONPATH%\r\n"
        f"start \"\" \"{pythonw_executable()}\" -m x10timer\r\n"
    )
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(command)
