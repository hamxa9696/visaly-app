"""Keys and app passwords the candidate stored themselves, read only when they are needed.

macOS: the login Keychain (`security add-generic-password`).
Windows: Windows Credential Manager, a generic credential the candidate adds with `cmdkey`.
The credential's name is the service, or `service:account` when there is an account.
Linux: the desktop's Secret Service keyring (GNOME Keyring, KWallet), with `secret-tool`.
Without any of these, environment variables are the only source.

Visaly never asks for, types or stores these values; it only reads them.
"""

import shutil
import subprocess
import sys


def windows():
    return sys.platform == "win32"


def target(service, account=None):
    """The Credential Manager name for a service (and account)."""
    return f"{service}:{account}" if account else service


def _windows_read(name):
    """The secret of a generic credential in Windows Credential Manager, or None."""
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes  # noqa: PLC0415

    class FILETIME(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                    ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                    ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                    ("UserName", wintypes.LPWSTR)]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    found = ctypes.POINTER(CREDENTIAL)()
    if not advapi.CredReadW(name, 1, 0, ctypes.byref(found)):  # 1: CRED_TYPE_GENERIC
        return None
    try:
        size = found.contents.CredentialBlobSize
        raw = ctypes.string_at(found.contents.CredentialBlob, size) if size else b""
    finally:
        advapi.CredFree(found)
    # cmdkey and most tools store the password as UTF-16; a few store UTF-8
    for encoding in ("utf-16-le", "utf-8"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text.isprintable():
            return text.strip() or None
    return raw.decode("utf-8", "replace").strip() or None


def _keychain(service, account, reveal, timeout):
    if not shutil.which("security"):
        return None
    args = ["security", "find-generic-password", "-s", service]
    if account:
        args += ["-a", account]
    if reveal:
        args.append("-w")
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.strip() if reveal else "present"


def secret_service():
    """True on Linux (and other Unix desktops) with `secret-tool` for the desktop keyring."""
    return sys.platform not in ("darwin", "win32") and bool(shutil.which("secret-tool"))


def _secret_tool(service, account, timeout):
    args = ["secret-tool", "lookup", "service", service, "account", account or "rolecraft"]
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def get(service, account=None, *, timeout=20):
    """The stored value, or None when there is none."""
    if windows():
        try:
            return _windows_read(target(service, account))
        except Exception:  # noqa: BLE001 - Credential Manager missing, locked or refusing
            return None
    if secret_service():
        return _secret_tool(service, account, timeout)
    return _keychain(service, account, True, timeout) or None


def has(service, account=None, *, timeout=20):
    """True when a value is stored (on macOS the secret itself is not read)."""
    if windows() or secret_service():
        return get(service, account, timeout=timeout) is not None
    return _keychain(service, account, False, timeout) is not None


def store_command(service, account=None):
    """The command the candidate runs once to store the value themselves, or None when this
    computer has no store Visaly can read."""
    if windows():
        user = account or "rolecraft"
        return f'cmdkey /generic:"{target(service, account)}" /user:"{user}" /pass'
    if sys.platform == "darwin" or shutil.which("security"):
        return f'security add-generic-password -U -s {service} -a "{account or "rolecraft"}" -w'
    if secret_service():  # asks for the value itself
        return (f'secret-tool store --label="{target(service, account)}" service {service} '
                f'account "{account or "rolecraft"}"')
    return None


def store_name():
    """What the candidate's store is called on this computer."""
    if windows():
        return "Windows Credential Manager"
    if sys.platform == "darwin":
        return "your Mac's Keychain"
    if secret_service():
        return "your desktop keyring"
    return None
