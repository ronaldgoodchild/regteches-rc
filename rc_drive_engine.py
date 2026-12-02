"""Drive mapping engine for RC.

Copied unchanged from REGTeches Quick Drive Mapper 2.9.1 (everything above its
interface code). rc_drives.py points its file paths at RC's own data.
"""
import base64
import ctypes
import hashlib
import json
import os
import platform
import queue
import shutil
import socket
import string
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

# ─── Config ───────────────────────────────────────────────────────────────

APP_VERSION = "2.9.1"  # history in CHANGELOG.md
COMPANY = "REGTeches"
AUTHOR = "Ronald Goodchild"
APP_TITLE = "REGTeches Quick Drive Mapper"
# Next to the script, or next to the .exe when built as a single file.
SCRIPT_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
SERVERS_FILE = SCRIPT_DIR / "drivemapper_servers.json"
PROFILES_FILE = SCRIPT_DIR / "drivemapper_profiles.json"
SETTINGS_FILE = SCRIPT_DIR / "drivemapper_settings.json"  # collapsed groups, auto-reconnect
# Outside the code folder on purpose: it is never synced to other PCs.
VAULT_FILE = (Path(os.environ.get("LOCALAPPDATA") or Path.home())
              / "REGTeches" / "QuickDriveMapper" / "vault.json")
HISTORY_FILE = VAULT_FILE.parent / "history.log"
HISTORY_LIMIT = 1_000_000  # bytes; the oldest half is dropped beyond this
# The old plain-text vault, imported once if the new one doesn't exist yet.
LEGACY_VAULT_FILE = SCRIPT_DIR / "drivemapper_vault.json"
STATUS_INTERVAL_MS = 30_000
RETRY_SECONDS = 300      # auto-reconnect waits this long before retrying a failure
REG_NETWORK = "Network"  # HKCU key where Windows remembers persistent drives
# Where Explorer keeps the name shown for a network drive.
MOUNT_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "REGTechesDriveReconnect"

# No servers are built in: a new install starts empty, and each person adds
# their own (Tools → Servers and shares, or Find servers). After that
# drivemapper_servers.json is the source of truth.
DEFAULT_SERVERS = {}

# No credentials are shipped in source. A fresh install starts with an empty
# vault (Windows' own cached credentials are used); add per-server logins
# via the "🔑 Credentials" button.
DEFAULT_VAULT = {}

DRIVE_LETTERS_AVAILABLE = [f"{c}:" for c in string.ascii_uppercase if c not in ("A", "B", "C")]
AUTO_LETTER = "Auto"  # pick the first free letter at the moment of mapping
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

# Problems found while loading config files, shown to the user once the window is up.
LOAD_WARNINGS = []
# Set when passwords were just imported from the old plain-text vault.
MIGRATED_FROM = []


# ─── Servers/shares ─────────────────────────────────────────────────────────
# A share is either a plain string (share name doubles as its label) or a
# [path, label] pair for a custom display name / nested path. JSON has no
# tuple type, so pairs round-trip as 2-item lists on disk and get turned
# back into tuples in memory to match what the rest of the app expects.

def _share_from_json(entry):
    if isinstance(entry, list) and len(entry) == 2:
        return (entry[0], entry[1])
    return entry


def _share_to_json(entry):
    return list(entry) if isinstance(entry, tuple) else entry


def _read_json(path):
    # utf-8-sig: Notepad / PowerShell 5.1 may add a BOM, which plain utf-8 rejects.
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _write_json(path, data):
    """Write via a temp file so a crash mid-write can't leave a half file."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _keep_bad_file(path, error):
    """An unreadable config is never overwritten on load: copy it aside and warn."""
    copy = path.with_name(f"{path.name}.unreadable-{time.strftime('%Y%m%d_%H%M%S')}")
    try:
        shutil.copy2(path, copy)
        saved = f"A copy was saved as {copy.name}."
    except OSError as e:
        saved = f"Could not make a copy of it ({e})."
    LOAD_WARNINGS.append(
        f"Could not read {path.name}: {error}\n{saved}\n"
        "Fix the file and restart. Saving from inside the app will replace it."
    )


def _copy_servers(servers):
    return {name: {"ip": info["ip"], "shares": list(info["shares"])} for name, info in servers.items()}


def load_servers():
    if not SERVERS_FILE.exists():
        servers = _copy_servers(DEFAULT_SERVERS)
        error = save_servers(servers)
        if error:
            LOAD_WARNINGS.append(error)
        return servers
    try:
        data = _read_json(SERVERS_FILE)
        return {
            name: {"ip": info["ip"], "shares": [_share_from_json(s) for s in info.get("shares", [])]}
            for name, info in data.items()
        }
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as e:
        _keep_bad_file(SERVERS_FILE, e)
        return _copy_servers(DEFAULT_SERVERS)


def save_servers(servers):
    """Return None on success, otherwise the error text."""
    try:
        _write_json(SERVERS_FILE, {
            name: {"ip": info["ip"], "shares": [_share_to_json(s) for s in info["shares"]]}
            for name, info in servers.items()
        })
    except OSError as e:
        return f"Could not save servers: {e}"
    return None


# ─── Vault (credentials) ────────────────────────────────────────────────────
# In memory: {ip: {"user": ..., "pass": ...}}. On disk the password is stored
# only as "pass_dpapi". An entry that can't be decrypted keeps its "pass_dpapi"
# so saving never destroys it.

class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(function_name, data):
    """Run CryptProtectData / CryptUnprotectData for the current Windows user."""
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _BLOB()
    ok = getattr(crypt32, function_name)(
        ctypes.byref(source), None, None, None, None,
        1,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(result),
    )
    if not ok:
        raise OSError(ctypes.FormatError(ctypes.get_last_error()).strip())
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(result.pbData)


def protect_password(text):
    return base64.b64encode(_dpapi("CryptProtectData", text.encode("utf-8"))).decode("ascii")


def unprotect_password(blob):
    return _dpapi("CryptUnprotectData", base64.b64decode(blob)).decode("utf-8")


def usable_creds(creds):
    """The login to use, or {} if its password can't be read on this PC."""
    if "pass_dpapi" in creds and "pass" not in creds:
        return {}
    return creds


def _read_vault_file(path):
    data = _read_json(path)
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise ValueError("unexpected layout")
    return data


def load_vault():
    source = VAULT_FILE if VAULT_FILE.exists() else LEGACY_VAULT_FILE
    if not source.exists():
        return dict(DEFAULT_VAULT)
    try:
        data = _read_vault_file(source)
    except (ValueError, OSError) as e:
        _keep_bad_file(source, e)
        return {}

    vault, unreadable, plain_found = {}, [], False
    for ip, entry in data.items():
        creds = {"user": entry.get("user", "")}
        if "pass" in entry:
            creds["pass"] = entry["pass"]
            plain_found = True
        elif "pass_dpapi" in entry:
            try:
                creds["pass"] = unprotect_password(entry["pass_dpapi"])
            except (OSError, ValueError, TypeError):
                creds["pass_dpapi"] = entry["pass_dpapi"]
                unreadable.append(ip)
        vault[ip] = creds

    if unreadable:
        LOAD_WARNINGS.append(
            "These saved passwords were encrypted by another Windows account or PC. "
            "Enter them again under Credentials:\n" + ", ".join(unreadable))
    if source == LEGACY_VAULT_FILE or plain_found:
        error = save_vault(vault)
        if error:
            LOAD_WARNINGS.append(error)
        elif source == LEGACY_VAULT_FILE and plain_found:
            MIGRATED_FROM.append(LEGACY_VAULT_FILE)
    return vault


def save_vault(vault):
    """Encrypt and save. Return None on success, otherwise the error text."""
    try:
        data = {}
        for ip, creds in vault.items():
            entry = {"user": creds.get("user", "")}
            if "pass" in creds:
                entry["pass_dpapi"] = protect_password(creds["pass"])
            elif "pass_dpapi" in creds:
                entry["pass_dpapi"] = creds["pass_dpapi"]
            data[ip] = entry
        VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        _write_json(VAULT_FILE, data)
    except (OSError, ValueError, AttributeError) as e:
        return f"Could not save vault: {e}"
    return None


# ─── Profiles ───────────────────────────────────────────────────────────────
# {"Daily": [{"ip": ..., "share": ..., "letter": "M:" or "Auto"}, ...]}

def load_profiles():
    if not PROFILES_FILE.exists():
        return {}
    try:
        return {
            name: [{"ip": i["ip"], "share": i["share"], "letter": i.get("letter", AUTO_LETTER)}
                   for i in items]
            for name, items in _read_json(PROFILES_FILE).items()
        }
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as e:
        _keep_bad_file(PROFILES_FILE, e)
        return {}


def save_profiles(profiles):
    """Return None on success, otherwise the error text."""
    try:
        _write_json(PROFILES_FILE, profiles)
    except OSError as e:
        return f"Could not save profiles: {e}"
    return None


# ─── View settings and search ───────────────────────────────────────────────

def load_settings():
    """View and behaviour settings. A missing or bad file just means defaults."""
    try:
        data = _read_json(SETTINGS_FILE)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def save_setting(key, value):
    """Change one setting. Return None on success, otherwise the error text."""
    try:
        _write_json(SETTINGS_FILE, dict(load_settings(), **{key: value}))
    except OSError as e:
        return f"Could not save the settings: {e}"
    return None


def load_collapsed():
    """Names of the server groups left collapsed."""
    names = load_settings().get("collapsed")
    return {str(name) for name in names} if isinstance(names, list) else set()


def save_collapsed(names):
    return save_setting("collapsed", sorted(names))


def matches_search(query, *fields):
    """True if every word of the query appears somewhere in the fields."""
    text = " ".join(str(f) for f in fields if f).lower()
    return all(word in text for word in query.lower().split())


# ─── Server status ──────────────────────────────────────────────────────────

def server_online(ip, port=445, timeout=1.5):
    """True if the server answers on the Windows file-sharing port."""
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


# ─── PowerShell helpers ─────────────────────────────────────────────────────

def _run_ps(command, timeout=30):
    """Run a PowerShell command, return (success, stdout, stderr)."""
    try:
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=timeout,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
        return r.returncode == 0, r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return False, "", "Timed out"
    except Exception as e:
        return False, "", str(e)


def remembered_drives():
    """{"M:": "\\\\server\\share"} for the persistent drives saved in the registry."""
    drives = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_NETWORK) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                letter = winreg.EnumKey(key, i)
                try:
                    with winreg.OpenKey(key, letter) as drive:
                        drives[f"{letter.upper()}:"] = winreg.QueryValueEx(drive, "RemotePath")[0]
                except OSError:
                    continue
    except (ImportError, OSError):
        pass
    return drives


def merge_remembered(live, remembered):
    """Add saved drives that aren't in the live list, shown as Disconnected."""
    listed = {m["letter"].upper() for m in live}
    return live + [{"letter": letter, "remote": remote, "status": "Disconnected"}
                   for letter, remote in sorted(remembered.items()) if letter not in listed]


def get_current_mappings():
    """Return list of {letter, remote, status} for every currently mapped
    drive, or None if Windows could not be asked."""
    ok, out, err = _run_ps(
        "Get-SmbMapping | Select-Object LocalPath,RemotePath,"
        "@{N='Status';E={$_.Status.ToString()}} | ConvertTo-Json -Compress"
    )
    if not ok:
        return None
    if not out:
        return _with_remotes(merge_remembered([], remembered_drives()))
    try:
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        live = [
            {"letter": d.get("LocalPath", ""), "remote": d.get("RemotePath", ""),
             "status": str(d.get("Status", ""))}
            for d in data if d.get("LocalPath")  # skip the unnamed IPC$-style entries
        ]
        return _with_remotes(merge_remembered(live, remembered_drives()))
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None


def _with_remotes(mappings):
    ours = remote_mappings()
    letters = {m["letter"] for m in ours}
    return [m for m in mappings if m["letter"].upper() not in letters] + ours


def _remembered_letters():
    """Persistent mappings saved in the registry, including disconnected ones."""
    letters = set()
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Network") as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                letters.add(f"{winreg.EnumKey(key, i).upper()}:")
    except (ImportError, OSError):
        pass
    return letters


def used_drive_letters(mappings=()):
    """Every letter that is taken: local/removable drives, live mappings and
    remembered (possibly disconnected) ones. No external process needed."""
    used = _remembered_letters()
    used.update(m["letter"].upper() for m in mappings)
    if os.name == "nt":
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        used.update(f"{c}:" for i, c in enumerate(string.ascii_uppercase) if mask & (1 << i))
    return used


def next_free_letter(used):
    """First letter not in `used`."""
    for letter in DRIVE_LETTERS_AVAILABLE:
        if letter not in used:
            return letter
    return None


def _remote_key(remote):
    return remote.strip("\\").lower()


# ─── Share scanning ─────────────────────────────────────────────────────────
# Uses the Windows share-list API (NetShareEnum) rather than parsing `net view`
# text, which cut names at the first space and depended on the display language.

class _SHARE_INFO_1(ctypes.Structure):
    _fields_ = [("netname", wintypes.LPWSTR), ("type", wintypes.DWORD), ("remark", wintypes.LPWSTR)]


class _NETRESOURCE(ctypes.Structure):
    _fields_ = [
        ("dwScope", wintypes.DWORD), ("dwType", wintypes.DWORD),
        ("dwDisplayType", wintypes.DWORD), ("dwUsage", wintypes.DWORD),
        ("lpLocalName", wintypes.LPWSTR), ("lpRemoteName", wintypes.LPWSTR),
        ("lpComment", wintypes.LPWSTR), ("lpProvider", wintypes.LPWSTR),
    ]


def _enum_shares(ip):
    """Return (status, [disk share names]). Hidden shares (name$) are skipped."""
    netapi = ctypes.WinDLL("netapi32")
    netapi.NetShareEnum.argtypes = [
        wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    netapi.NetShareEnum.restype = wintypes.DWORD
    netapi.NetApiBufferFree.argtypes = [ctypes.c_void_p]

    buf = ctypes.c_void_p()
    read, total, resume = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD(0)
    status = netapi.NetShareEnum(
        fr"\\{ip}", 1, ctypes.byref(buf), 0xFFFFFFFF,
        ctypes.byref(read), ctypes.byref(total), ctypes.byref(resume),
    )
    names = []
    if buf:
        if status == 0:
            items = ctypes.cast(buf, ctypes.POINTER(_SHARE_INFO_1))
            for i in range(read.value):
                item = items[i]
                # low byte 0 = disk share; skips printers, IPC$ and devices
                if item.type & 0xFF == 0 and not item.netname.endswith("$"):
                    names.append(item.netname)
        netapi.NetApiBufferFree(buf)
    return status, names


def _scan_blocking(ip, user, password):
    connect = None
    if user:
        # Sign in with the saved login first (an anonymous attempt can hang),
        # then drop only the connection made here. Done through the API so the
        # password is never on a command line.
        mpr = ctypes.WinDLL("mpr")
        target = fr"\\{ip}\IPC$"
        resource = _NETRESOURCE(dwType=0, lpRemoteName=target)
        connect = mpr.WNetAddConnection2W(ctypes.byref(resource), password or "", user, 0)
    try:
        # If the sign-in failed, an existing Windows session may still work.
        status, names = _enum_shares(ip)
    finally:
        if connect == 0:
            mpr.WNetCancelConnection2W(target, 0, False)
    if status != 0:
        if connect:
            return None, f"sign-in failed: {ctypes.FormatError(connect).strip()} ({connect})"
        hint = "" if user else " Add a login under Credentials."
        return None, f"{ctypes.FormatError(status).strip()} ({status}).{hint}"
    return names, None


def scan_shares(ip, user=None, password=None, timeout=30):
    """List a server's shares. Returns (shares, None) on success or
    (None, error_text) on failure."""
    result = []

    def work():
        try:
            result.append(_scan_blocking(ip, user, password))
        except Exception as e:
            result.append((None, str(e)))

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    return result[0] if result else (None, "timed out")


# ─── Mapping ────────────────────────────────────────────────────────────────

def _run_tool(cmd, timeout):
    """Run net/cmdkey. Return (success, message). stdin is closed so a
    password prompt fails at once instead of hanging until the timeout."""
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return False, "timed out"
    except OSError as e:
        return False, str(e)
    text = (r.stdout if r.returncode == 0 else (r.stderr or r.stdout)).strip()
    return r.returncode == 0, " ".join(text.split())


def map_share(letter, remote_path, user=None, password=None, persistent=True):
    """Map one share via `net use` — the same primitive Explorer's own "Map
    Network Drive" uses. New-SmbMapping (the WMI/CIM-based cmdlet) maps the
    share fine but does not reliably tell Explorer's 'This PC' view a drive
    appeared — only killing/restarting Explorer picked it up. `net use`
    triggers that notification correctly on its own. Credentials go through
    subprocess's argv list rather than a shell string, so special characters
    in the password need no escaping."""
    letter_clean = letter.rstrip(":")
    base = ["net", "use", f"{letter_clean}:", remote_path]
    cmd = list(base)
    if user:
        cmd += [password or "", f"/user:{user}"]
    keep = ["/persistent:yes" if persistent else "/persistent:no"]
    ok, err = _run_tool(cmd + keep, 20)
    if ok:
        return True, f"{letter_clean}: → {remote_path}"
    if user and "1219" in err:
        # Windows already has a session to this server under another login.
        # Try that session instead of disconnecting anything.
        ok, retry_err = _run_tool(base + keep, 20)
        if ok:
            return True, (f"{letter_clean}: → {remote_path} (used the connection Windows already "
                          "had to this server, not the saved login)")
        err = (f"{err} Windows is already connected to this server with a different login. "
               "Remove its other mappings (or sign out of Windows) and try again.")
    return False, f"{letter_clean}: FAILED — {err or 'unknown error'}"


def add_cred_to_manager(ip, user, password):
    """Persist a credential to Windows Credential Manager (cmdkey) as extra
    insurance for a persistent mapping's reconnect at boot even if this app
    never runs."""
    return _run_tool(["cmdkey", f"/add:{ip}", f"/user:{user}", f"/pass:{password}"], 10)


def unmap_drive(letter, force=False):
    """Unmap via `net use ... /delete` for the same reason map_share uses
    `net use` instead of Remove-SmbMapping — it's what actually tells
    Explorer the drive is gone."""
    letter_clean = letter.rstrip(":")
    if f"{letter_clean.upper()}:" in load_mounts():
        return disconnect_remote(f"{letter_clean.upper()}:", force)
    ok, err = _run_tool(["net", "use", f"{letter_clean}:", "/delete", "/y"], 15)
    if ok:
        return True, f"{letter_clean}: disconnected"
    return False, f"{letter_clean}: FAILED to disconnect — {err or 'unknown error'}"


# ─── FTP and SFTP drives ────────────────────────────────────────────────────
# Windows can't give an FTP or SFTP server a drive letter by itself. rclone does
# the file transfer and WinFsp turns it into a drive. Each connected drive is one
# hidden rclone process, which keeps running after this app is closed.
# Passwords go to rclone through its environment, never on a command line.

PROTOCOLS = {"sftp": 22, "ftp": 21, "ftps": 21}  # name -> usual port
IMPLICIT_TLS_PORT = 990
UPLOADING = "still uploading"  # in the message when a disconnect is held back
MOUNT_WAIT = 25  # seconds for a new drive to appear
_MOUNTS_LOCK = threading.RLock()


def data_path(name):
    """A file in this PC's private data folder."""
    return VAULT_FILE.parent / name


def remote_secret_key(name):
    return f"remote:{name}"


def parse_address(text):
    """Split a pasted address such as sftp://user@host:2222/path into its parts."""
    parts = {}
    text = text.strip()
    if "://" in text:
        scheme, text = text.split("://", 1)
        if scheme.lower() in PROTOCOLS:
            parts["protocol"] = scheme.lower()
        if "/" in text:
            text, path = text.split("/", 1)
            parts["path"] = path
    if "@" in text:
        parts["user"], text = text.rsplit("@", 1)
    if text.startswith("[") and "]" in text:  # [IPv6]:port
        host, rest = text[1:].split("]", 1)
        if rest.startswith(":") and rest[1:].isdigit():
            parts["port"] = int(rest[1:])
        text = host
    elif text.count(":") == 1:
        host, port = text.split(":")
        if port.isdigit():
            parts["port"], text = int(port), host
    parts["host"] = text.strip("/ ")
    return parts


def check_remote(name, config):
    """What is wrong with a connection, or None if it can be saved."""
    if not name.strip():
        return "Give the connection a name."
    if any(c in name for c in '\\/:*?"<>|') or name != name.strip():
        return "The name can't contain \\ / : * ? \" < > |"
    if config.get("protocol") not in PROTOCOLS:
        return "Choose SFTP, FTP or FTPS."
    host = config.get("host", "")
    if not host or host.startswith("-") or any(c in host for c in " /\\@'\"\t\r\n"):
        return "Enter the server's name or IP address."
    port = config.get("port")
    if not isinstance(port, int) or not 0 < port < 65536:
        return "The port must be a number from 1 to 65535."
    if config.get("letter") not in [AUTO_LETTER] + DRIVE_LETTERS_AVAILABLE:
        return "Choose a drive letter."
    if config.get("protocol") == "sftp" and config.get("key_file"):
        if not Path(config["key_file"]).is_file():
            return "The key file doesn't exist."
    elif not config.get("user"):
        return "Enter a user name (FTP servers that allow guests use: anonymous)."
    return None


def _clean_remote(info):
    protocol = str(info["protocol"])
    return {
        "protocol": protocol, "host": str(info["host"]),
        "port": int(info.get("port") or PROTOCOLS.get(protocol, 22)),
        "user": str(info.get("user", "")), "path": str(info.get("path", "")),
        "letter": str(info.get("letter") or AUTO_LETTER),
        "key_file": str(info.get("key_file", "")),
        "any_cert": info.get("any_cert") is True,
        "implicit_tls": info.get("implicit_tls") is True,
        "at_sign_in": info.get("at_sign_in") is True,
    }


def remotes_file():
    return SERVERS_FILE.with_name("drivemapper_remotes.json")


def load_remotes():
    path = remotes_file()
    if not path.exists():
        return {}
    try:
        return {name: _clean_remote(info) for name, info in _read_json(path).items()}
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as e:
        _keep_bad_file(path, e)
        return {}


def save_remotes(remotes):
    """Return None on success, otherwise the error text."""
    try:
        _write_json(remotes_file(), remotes)
    except OSError as e:
        return f"Could not save the connections: {e}"
    return None


def remote_url(config):
    host = f"[{config['host']}]" if ":" in config["host"] else config["host"]
    user = f"{config['user']}@" if config.get("user") else ""
    return f"{config['protocol']}://{user}{host}:{config['port']}/{config.get('path', '').lstrip('/')}"


# ── The two helper programs ──

def find_rclone():
    """Where rclone.exe is, or None."""
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    candidates = [SCRIPT_DIR / "rclone.exe", shutil.which("rclone"),
                  local / "Microsoft" / "WinGet" / "Links" / "rclone.exe",  # before PATH updates
                  Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "rclone" / "rclone.exe"]
    for path in candidates:
        if path and Path(path).is_file():
            return os.path.realpath(path)
    return None


def winfsp_installed():
    try:
        import winreg
        for key_name in (r"SOFTWARE\WOW6432Node\WinFsp", r"SOFTWARE\WinFsp"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_name) as key:
                    if Path(winreg.QueryValueEx(key, "InstallDir")[0]).is_dir():
                        return True
            except OSError:
                continue
    except ImportError:
        pass
    return False


def missing_tools():
    """[(name, winget id)] for what still has to be installed."""
    missing = []
    if not find_rclone():
        missing.append(("rclone", "Rclone.Rclone"))
    if not winfsp_installed():
        missing.append(("WinFsp", "WinFsp.WinFsp"))
    return missing


def install_command(missing):
    return "; ".join(f"winget install --id {package} --exact" for _, package in missing)


# ── SFTP server keys ──
# Like ssh, the app remembers each SFTP server's key the first time and refuses
# to send a password if it ever changes without the person agreeing.

def _host_field(host, port):
    return host if port == 22 else f"[{host}]:{port}"


def scan_host_key(host, port, timeout=10):
    """The server's public keys as known_hosts lines ([] if it didn't answer)."""
    tool = shutil.which("ssh-keyscan") or str(
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh-keyscan.exe")
    try:
        r = subprocess.run([tool, "-T", str(timeout), "-p", str(port), host], capture_output=True,
                           text=True, errors="replace", timeout=timeout * 3,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return []
    keys = []
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and not line.startswith("#"):
            keys.append(f"{_host_field(host, port)} {parts[1]} {parts[2]}")
    return sorted(set(keys))


def fingerprint(line):
    """The SHA256 fingerprint of a known_hosts line, as ssh shows it."""
    _, kind, key = line.split()[:3]
    digest = hashlib.sha256(base64.b64decode(key)).digest()
    return f"{kind}  SHA256:{base64.b64encode(digest).decode('ascii').rstrip('=')}"


def trusted_keys(host, port):
    try:
        lines = data_path("known_hosts").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    field = _host_field(host, port).lower()
    return [line for line in lines if line.split(" ", 1)[0].lower() == field]


def host_key_state(host, port, scanned):
    """"trusted", "new", "changed" or "unreachable"."""
    if not scanned:
        return "unreachable"
    known = {tuple(line.split()[1:3]) for line in trusted_keys(host, port)}
    if not known:
        return "new"
    return "trusted" if known & {tuple(line.split()[1:3]) for line in scanned} else "changed"


def trust_host(host, port, lines):
    """Remember these keys for the server, replacing older ones. None or error text."""
    path = data_path("known_hosts")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        field = _host_field(host, port).lower()
        kept = [x for x in old if x.split(" ", 1)[0].lower() != field]
        path.write_text("\n".join(kept + list(lines)) + "\n", encoding="utf-8", newline="\n")
    except OSError as e:
        return f"Could not remember the server's key: {e}"
    return None


# ── Running rclone ──

def rclone_name(config):
    """A name unique to one server login, so cached uploads never cross servers."""
    identity = f"{config['protocol']}|{config['host']}|{config['port']}|{config.get('user', '')}"
    return "QDM" + hashlib.sha256(identity.lower().encode("utf-8")).hexdigest()[:10].upper()


def rclone_env(config, obscured):
    """The environment that describes one connection to rclone."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RCLONE_")}
    values = {"TYPE": "sftp" if config["protocol"] == "sftp" else "ftp",
              "HOST": config["host"], "PORT": str(config["port"]), "USER": config.get("user", "")}
    if config["protocol"] == "sftp":
        values["KNOWN_HOSTS_FILE"] = str(data_path("known_hosts"))
        if config.get("key_file"):
            values["KEY_FILE"] = config["key_file"]
            if obscured:
                values["KEY_FILE_PASS"] = obscured
        else:
            values["PASS"] = obscured
    else:
        values["PASS"] = obscured
        if config["protocol"] == "ftps":
            implicit = config.get("implicit_tls") or config["port"] == IMPLICIT_TLS_PORT
            values["TLS" if implicit else "EXPLICIT_TLS"] = "true"
            if config.get("any_cert"):
                values["NO_CHECK_CERTIFICATE"] = "true"
    prefix = f"RCLONE_CONFIG_{rclone_name(config)}_"
    env.update({prefix + key: value for key, value in values.items()})
    return env


def obscure(rclone, password):
    """rclone wants passwords in its own scrambled form. Passed on stdin."""
    if not password:
        return ""
    r = subprocess.run([rclone, "obscure", "-"], input=password + "\n", capture_output=True,
                       text=True, encoding="utf-8", timeout=15, creationflags=NO_WINDOW)
    if r.returncode:
        raise OSError("rclone could not prepare the password")
    return r.stdout.strip()


def rclone_error(text):
    """A plain explanation of rclone's error output."""
    low = text.lower()
    for needles, meaning in (
            (("key mismatch",), "the server's key has changed since you trusted it"),
            (("key is unknown",), "the server's key hasn't been trusted yet"),
            (("unable to authenticate", "530 ", "login incorrect", "login authentication failed"),
             "the user name, password or key was not accepted"),
            (("x509", "certificate"), "the server's certificate isn't trusted (for your own "
             "server, tick \"Accept a self-signed certificate\")"),
            (("no such host",), "no server has that name"),
            (("actively refused", "connection refused"), "the server refused the connection "
             "(check the port and that the service is running)"),
            (("i/o timeout", "timed out", "did not properly respond", "unreachable"),
             "the server didn't answer"),
            (("directory not found", "object not found"), "that folder doesn't exist on the server"),
            (("passphrase",), "the key file's passphrase is wrong or missing"),
            (("cannot find winfsp",), "WinFsp isn't installed")):
        if any(n in low for n in needles):
            return meaning
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not lines:
        return "rclone stopped without saying why"
    last = lines[-1]
    for mark in ("ERROR : ", "CRITICAL: ", "NOTICE: "):
        if mark in last:
            last = last.split(mark, 1)[1]
    return last[:200]


def _quick_options():
    return ["--config", "", "--contimeout", "15s", "--timeout", "30s",
            "--retries", "1", "--low-level-retries", "1"]


def test_connection(config, password):
    """(works?, message): sign in and read the folder, without mapping anything."""
    rclone = find_rclone()
    if not rclone:
        return False, "rclone isn't installed"
    if config["protocol"] == "sftp" and not trusted_keys(config["host"], config["port"]):
        return False, "the server's key hasn't been trusted yet"
    try:
        env = rclone_env(config, obscure(rclone, password))
        r = subprocess.run(
            [rclone, "lsf", f"{rclone_name(config)}:{config.get('path', '')}", "--max-depth", "1"]
            + _quick_options(), env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=60, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return False, "the server didn't answer"
    except OSError as e:
        return False, str(e)
    if r.returncode:
        return False, rclone_error(r.stderr)
    count = len(r.stdout.splitlines())
    return True, f"signed in, {count} item{'s' if count != 1 else ''} in the folder"


# ── Keeping track of connected drives ──

def process_info(pid):
    """(start time, program name) of a running process, or None."""
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, int(pid))  # query limited information
    if not handle:
        return None
    handle = wintypes.HANDLE(handle)
    try:
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:
            return None  # 259: still running
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        name = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
            return None
        started = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        return started, Path(name.value).name.lower()
    finally:
        kernel.CloseHandle(handle)


def kill_process(pid):
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x0001, False, int(pid))  # terminate
    if handle:
        kernel.TerminateProcess(wintypes.HANDLE(handle), 1)
        kernel.CloseHandle(wintypes.HANDLE(handle))


def load_mounts():
    """{"M:": {"name", "url", "pid", "started", "port", "secret"}} for our drives."""
    try:
        data = _read_json(data_path("mounts.json"))
        return {k: v for k, v in data.items() if isinstance(v, dict)}
    except (ValueError, OSError, AttributeError):
        return {}


def save_mount(letter, entry):
    """Remember a drive, or forget it when entry is None."""
    with _MOUNTS_LOCK:
        mounts = load_mounts()
        if entry is None:
            mounts.pop(letter, None)
        else:
            mounts[letter] = entry
        path = data_path("mounts.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, mounts)


def mount_alive(entry):
    info = process_info(entry.get("pid", 0))
    return bool(info and info[0] == entry.get("started") and info[1].startswith("rclone"))


def drive_exists(letter):
    if os.name != "nt":
        return False
    return bool(ctypes.windll.kernel32.GetLogicalDrives() >> (ord(letter[0].upper()) - 65) & 1)


def remote_mappings(taken=()):
    """Our FTP/SFTP drives in the same shape as Windows mappings. A drive whose
    rclone has stopped (for example after a restart) shows as Disconnected."""
    found = []
    taken = {x.upper() for x in taken}
    for letter, entry in sorted(load_mounts().items()):
        alive = mount_alive(entry)
        if not alive and (letter in taken or drive_exists(letter)):
            try:
                save_mount(letter, None)  # something else uses the letter now
            except OSError:
                pass
            continue
        found.append({"letter": letter, "remote": entry.get("url", ""), "kind": "remote",
                      "name": entry.get("name", ""),
                      "status": "OK" if alive and drive_exists(letter) else "Disconnected"})
    return found


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def rclone_control(entry, command, timeout=5):
    """Ask a running rclone something over its password-protected local port."""
    secret = unprotect_password(entry["secret"])
    request = urllib.request.Request(
        f"http://127.0.0.1:{entry['port']}/{command}", data=b"{}", method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Basic "
                 + base64.b64encode(f"qdm:{secret}".encode("ascii")).decode("ascii")})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.load(response)


def pending_uploads(entry):
    """Files rclone has accepted but not yet sent to the server."""
    try:
        cache = rclone_control(entry, "vfs/stats").get("diskCache") or {}
        return int(cache.get("uploadsInProgress", 0)) + int(cache.get("uploadsQueued", 0))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0


def connect_remote(name, config, password, letter=None):
    """Give a connection a drive letter. Return (ok, message, letter)."""
    problem = check_remote(name, config)
    if problem:
        return False, problem, ""
    missing = missing_tools()
    if missing:
        return False, f"{' and '.join(n for n, _ in missing)} must be installed first", ""
    mounts = load_mounts()
    for used_letter, entry in mounts.items():
        if entry.get("name") == name:
            if mount_alive(entry) and drive_exists(used_letter):
                return True, f"{name} is already connected as {used_letter}", used_letter
            letter = letter or used_letter
            if mount_alive(entry):
                kill_process(entry["pid"])
            save_mount(used_letter, None)

    mappings = get_current_mappings() or []
    used = used_drive_letters(mappings)
    wanted = letter or config["letter"]
    if wanted == AUTO_LETTER or wanted in used:
        letter = next_free_letter(used)
    else:
        letter = wanted
    if not letter:
        return False, "no free drive letter", ""

    works, message = test_connection(config, password)
    if not works:
        return False, message, letter

    rclone = find_rclone()
    log_file = data_path(f"mount-{letter[0]}.log")
    secret = base64.urlsafe_b64encode(os.urandom(24)).decode("ascii")
    port = free_port()
    try:
        log_file.unlink(missing_ok=True)
        env = rclone_env(config, obscure(rclone, password))
        env.update(RCLONE_RC_USER="qdm", RCLONE_RC_PASS=secret)
        process = subprocess.Popen(
            [rclone, "mount", f"{rclone_name(config)}:{config.get('path', '')}", letter,
             "--network-mode", "--volname", f"\\\\{COMPANY}\\{name}",
             "--vfs-cache-mode", "writes", "--dir-cache-time", "30s",
             "--rc", "--rc-addr", f"127.0.0.1:{port}",
             "--log-file", str(log_file), "--log-level", "NOTICE",
             "--config", "", "--contimeout", "15s"],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, cwd=str(log_file.parent),
            creationflags=NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e), letter

    end = time.time() + MOUNT_WAIT
    while time.time() < end and process.poll() is None and not drive_exists(letter):
        time.sleep(0.3)
    info = process_info(process.pid)
    if process.poll() is not None or not drive_exists(letter) or not info:
        if process.poll() is None:
            process.kill()
            reason = "the drive didn't appear in time"
        else:
            try:
                reason = rclone_error(log_file.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                reason = "rclone stopped without saying why"
        return False, reason, letter
    try:
        save_mount(letter, {"name": name, "url": remote_url(config), "pid": process.pid,
                            "started": info[0], "port": port, "secret": protect_password(secret)})
    except OSError as e:
        process.kill()
        return False, f"could not record the drive: {e}", letter
    return True, f"{letter} → {remote_url(config)}", letter


def connect_saved(name, vault, letter=None):
    """Connect a saved connection with its saved password."""
    config = load_remotes().get(name)
    if config is None:
        return False, f"the connection '{name}' no longer exists", letter or ""
    creds = usable_creds(vault.get(remote_secret_key(name), {}))
    return connect_remote(name, config, creds.get("pass", ""), letter)


def forget_in_explorer(letter):
    """File Explorer goes on showing a WinFsp drive after it has gone, and ignores
    a plain "drive removed" notice. Giving the empty letter to a folder for a moment
    and taking it away again (what `subst` does) makes Explorer drop it."""
    if os.name != "nt" or drive_exists(letter):
        return
    kernel, shell = ctypes.windll.kernel32, ctypes.windll.shell32
    folder = str(data_path(""))
    root = ctypes.c_wchar_p(f"{letter}\\")
    flags = 0x0005 | 0x1000  # the item is a path; deliver before returning
    if not kernel.DefineDosDeviceW(0, letter, folder):
        return
    try:
        shell.SHChangeNotify(0x00000100, flags, root, None)  # drive added
        time.sleep(1.2)
    finally:
        kernel.DefineDosDeviceW(0x2 | 0x4, letter, folder)  # remove exactly what was added
        shell.SHChangeNotify(0x00000080, flags, root, None)  # drive removed


def disconnect_remote(letter, force=False):
    """Remove one of our drives. Held back while files are uploading, unless forced."""
    entry = load_mounts().get(letter)
    if entry is None:
        return False, f"{letter} FAILED to disconnect — not one of this app's drives"
    try:
        if mount_alive(entry):
            waiting = pending_uploads(entry)
            if waiting and not force:
                return False, (f"{letter} not disconnected — {waiting} file(s) {UPLOADING}. "
                               "Try again in a moment.")
            try:
                rclone_control(entry, "core/quit")
            except (OSError, ValueError, KeyError):
                pass  # stopped below
            end = time.time() + 8
            while time.time() < end and mount_alive(entry):
                time.sleep(0.2)
            if mount_alive(entry):
                kill_process(entry["pid"])
                time.sleep(0.5)
            if mount_alive(entry):
                return False, f"{letter} FAILED to disconnect — rclone would not stop"
        save_mount(letter, None)
    except OSError as e:
        return False, f"{letter} FAILED to disconnect — {e}"
    forget_in_explorer(letter)
    return True, f"{letter} disconnected"


def remotes_at_sign_in():
    return sorted(name for name, c in load_remotes().items() if c["at_sign_in"])


# ─── Results ────────────────────────────────────────────────────────────────
# What happened to one share. state: "verified" (mapped and readable), "already"
# (was connected), "unresponsive" (mapped, can't be read) or "failed".

SUCCESS_STATES = ("verified", "already")


def make_result(share, remote, letter, state, reason=""):
    return {"share": share, "remote": remote, "letter": letter, "state": state, "reason": reason}


def error_reason(message):
    """The useful part of a "J: FAILED — ..." message."""
    return message.split("— ", 1)[-1].strip() or "unknown error"


def summarize(results, verb="mapped"):
    """(headline, level) for a run, where level is "good", "warn" or "bad"."""
    total = len(results)
    good = sum(r["state"] in SUCCESS_STATES for r in results)
    unsure = sum(r["state"] == "unresponsive" for r in results)
    failed = total - good - unsure
    title = f"{good} of {total} drive{'s' if total != 1 else ''} {verb}"
    if unsure:
        title += f"  ·  {unsure} not responding"
    if failed:
        title += f"  ·  {failed} failed"
    level = "good" if good == total else "bad" if failed == total else "warn"
    return title, level


def map_selected_shares(selected, vault, log, skip_connected=False):
    """Map [(ip, share, wanted_letter)]. A drive that already works is never
    lost: a move maps the new letter before removing the old one, and a failed
    same-letter remap puts the old mapping back. Offline servers are skipped.
    With skip_connected (profiles), drives already working as asked are left alone.
    Return one result per share (see make_result); a new drive is only called
    "verified" after it has actually been read."""
    results = []
    mappings = get_current_mappings()
    if mappings is None:
        log("❌ Could not read the current drive mappings, nothing was changed.")
        return [make_result(share, fr"\\{ip}\{share}", "", "failed",
                            "could not read the current drive mappings")
                for ip, share, _ in selected]
    current = {_remote_key(m["remote"]): m["letter"].upper() for m in mappings}
    used = used_drive_letters(mappings)
    healthy = {_remote_key(m["remote"]) for m in mappings if m.get("status", "").upper() == "OK"}
    registered_creds = set()
    online = {}

    # Explicit letter choices go first so "Auto" can't take them.
    for ip, share, wanted in sorted(selected, key=lambda item: item[2] == AUTO_LETTER):
        remote = fr"\\{ip}\{share}"
        old = current.get(_remote_key(remote))

        def done(state, letter="", reason=""):
            results.append(make_result(share, remote, letter, state, reason))

        if skip_connected and old and wanted in (AUTO_LETTER, old) and _remote_key(remote) in healthy:
            log(f"✔ {share} @ {ip} is already mapped as {old}")
            done("already", old)
            continue
        if ip not in online:
            online[ip] = server_online(ip)
        if not online[ip]:
            log(f"⚠ {share} @ {ip}: server is offline, skipped")
            done("failed", old or "", "server is offline")
            continue
        if wanted == AUTO_LETTER:
            letter = old or next_free_letter(used)
        elif wanted == old or wanted not in used:
            letter = wanted
        else:
            letter = old or next_free_letter(used)
            if letter:
                log(f"⚠ {wanted} is in use — {share} @ {ip} will use {letter}")
        if not letter:
            log(f"⚠ {share} @ {ip}: no free drive letter, skipped")
            done("failed", "", "no free drive letter")
            continue

        if old and letter == old:
            removed, msg = unmap_drive(old)
            log(("✅ " if removed else "❌ ") + f"(remap) {msg}")
            if not removed:
                done("failed", old, error_reason(msg))
                continue

        creds = usable_creds(vault.get(ip, {}))
        ok, msg = map_share(letter, remote, creds.get("user"), creds.get("pass"))
        if not ok:
            log(f"❌ {msg}")
            reason = error_reason(msg)
            if old and letter == old:
                restored, restore_msg = map_share(old, remote)
                log(f"↩ restored {old}" if restored else f"❌ could not restore {old}: {restore_msg}")
                reason += f" (the previous {old} was {'restored' if restored else 'not restored'})"
            elif old:
                log(f"↩ {share} @ {ip} is still mapped as {old}")
                reason += f" (still mapped as {old})"
            done("failed", letter, reason)
            continue

        readable = drive_responds(letter)
        log(f"✅ {msg} (verified)" if readable else f"⚠ {msg} — mapped, but not responding")
        done("verified" if readable else "unresponsive", letter,
             "" if readable else "mapped, but the drive can't be read")

        used.add(letter)
        current[_remote_key(remote)] = letter
        if old and old != letter:
            removed, msg = unmap_drive(old)
            log(("✅ " if removed else "⚠ ") + f"(old letter) {msg}")
            if removed:
                used.discard(old)
        # Saved only after the login worked, so a wrong one never replaces a good one.
        if creds.get("user") and ip not in registered_creds:
            cred_ok, cred_msg = add_cred_to_manager(ip, creds["user"], creds.get("pass", ""))
            log(("✅ " if cred_ok else "⚠ ") + f"Credential Manager ({ip}): {cred_msg or 'saved'}")
            registered_creds.add(ip)
    return results


# ─── Reconnecting ───────────────────────────────────────────────────────────

def mapping_server_online(m):
    """Does the server behind a mapping answer?"""
    if m.get("kind") == "remote":
        config = load_remotes().get(m.get("name", ""))
        return bool(config) and server_online(config["host"], config["port"])
    return server_online(server_of(m["remote"]))


def broken_drives(mappings):
    return [m for m in mappings if m.get("status", "").upper() != "OK"]


def server_of(remote):
    r"""The server part of \\server\share."""
    return remote.strip("\\").split("\\")[0]


def drive_responds(letter, timeout=8):
    """Try to read the drive. Windows often shows an idle drive as disconnected
    and brings it back as soon as something touches it."""
    result = []

    def work():
        try:
            with os.scandir(f"{letter}\\") as entries:
                next(entries, None)
            result.append(True)
        except OSError:
            result.append(False)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    return bool(result and result[0])


def read_remembered(letter):
    """The saved registry values of a persistent drive, or None."""
    try:
        import winreg
        path = f"{REG_NETWORK}\\{letter.rstrip(':')}"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return [winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1])]
    except (ImportError, OSError):
        return None


def restore_remembered(letter, values):
    """Put a saved drive back so a failed reconnect never forgets it."""
    try:
        import winreg
        path = f"{REG_NETWORK}\\{letter.rstrip(':')}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            for name, value, kind in values:
                winreg.SetValueEx(key, name, 0, kind, value)
        return True
    except (ImportError, OSError):
        return False


def reconnect_drives(drives, vault, log, details=None):
    """Reconnect broken drives on the same letters. Return {letter: True/False}.
    A drive whose server is offline is not touched. Pass a list as `details` to
    also get a result (see make_result) for each drive."""
    results, online = {}, {}

    def done(m, state, reason=""):
        results[m["letter"].upper()] = state != "failed"
        if details is not None:
            share = m["remote"].rstrip("\\").split("\\")[-1]
            details.append(make_result(share, m["remote"], m["letter"].upper(), state, reason))

    for m in drives:
        letter, remote = m["letter"].upper(), m["remote"]
        if m.get("kind") == "remote":
            ok, msg, _ = connect_saved(m.get("name", ""), vault, letter)
            log(f"✅ {letter} reconnected → {remote}" if ok else f"❌ {letter} {remote}: {msg}")
            done(m, "verified" if ok else "failed", "" if ok else msg)
            continue
        server = server_of(remote)
        if server not in online:
            online[server] = server_online(server)
        if not online[server]:
            log(f"⚠ {letter} {remote}: server is offline, left as it is")
            done(m, "failed", "server is offline")
            continue
        if drive_responds(letter):
            log(f"✅ {letter} reconnected")
            done(m, "verified")
            continue

        saved = read_remembered(letter)
        removed, msg = unmap_drive(letter)
        if not removed:
            log(f"❌ {msg}")
            done(m, "failed", error_reason(msg))
            continue
        creds = usable_creds(vault.get(server, {}))
        keep = saved is not None
        ok, msg = map_share(letter, remote, creds.get("user"), creds.get("pass"), persistent=keep)
        if not ok and creds:
            # The saved login failed; Windows may still have a working one.
            ok, msg = map_share(letter, remote, persistent=keep)
        if not ok:
            log(f"❌ {msg}")
            done(m, "failed", error_reason(msg))
        elif drive_responds(letter):
            log(f"✅ {letter} reconnected → {remote} (verified)")
            done(m, "verified")
        else:
            log(f"⚠ {letter} reconnected → {remote}, but not responding")
            done(m, "unresponsive", "mapped, but the drive can't be read")
        if not ok:
            if saved and restore_remembered(letter, saved):
                log(f"↩ {letter} is still saved in Windows, to try again later")
            else:
                log(f"❌ {letter} could not be kept. Map {remote} again when the problem is fixed.")
    return results


# ─── History ────────────────────────────────────────────────────────────────

def write_history(text):
    """Keep a dated record of what happened. Never raises."""
    if not text or text.startswith("—") or text == "Ready.":
        return None
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}"
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        if HISTORY_FILE.exists() and HISTORY_FILE.stat().st_size > HISTORY_LIMIT:
            lines = HISTORY_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            HISTORY_FILE.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        return None
    return line


def read_history(limit=300):
    try:
        return HISTORY_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    except OSError:
        return []


# ─── Sign-in tasks ──────────────────────────────────────────────────────────

def sign_in_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --sign-in'
    python = Path(sys.executable).with_name("pythonw.exe")
    if not python.exists():
        python = Path(sys.executable)
    return f'"{python}" "{Path(__file__).resolve()}" --sign-in'


def sign_in_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
        return True
    except (ImportError, OSError):
        return False


def set_sign_in(enabled):
    """Add or remove the Windows sign-in entry. Return None or the error text."""
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, sign_in_command())
            elif sign_in_enabled():
                winreg.DeleteValue(key, RUN_VALUE)
    except (ImportError, OSError) as e:
        return f"Could not change the sign-in setting: {e}"
    return None


def sign_in_choices():
    """(reconnect broken drives?, profile to map or "") for Windows sign-in."""
    settings = load_settings()
    reconnect = settings.get("sign_in_reconnect")
    if reconnect is None:  # set up by an older version: the entry meant "reconnect"
        reconnect = sign_in_enabled()
    return bool(reconnect), str(settings.get("sign_in_profile") or "")


def update_sign_in(reconnect, profile):
    """Save both choices and add or remove the sign-in entry to match."""
    error = (save_setting("sign_in_reconnect", bool(reconnect))
             or save_setting("sign_in_profile", profile))
    return error or set_sign_in(bool(reconnect or profile or remotes_at_sign_in()))


def run_sign_in(reconnect, profile, attempts=6, wait=20):
    """Run without a window (--sign-in). Retries while the network comes up."""
    lines = []

    def log(text):
        lines.append(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}")
        write_history(f"[sign-in] {text}")

    vault = load_vault()
    items = []
    if profile:
        found = load_profiles().get(profile)
        if found is None:
            log(f"⚠ Profile '{profile}' no longer exists.")
        else:
            items = [(i["ip"], i["share"], i["letter"]) for i in found]
    waiting = remotes_at_sign_in()
    success = False
    for attempt in range(attempts):
        if attempt:
            time.sleep(wait)
        for name in list(waiting):
            ok, msg, _ = connect_saved(name, vault)
            log(f"✅ {name}: {msg}" if ok else f"❌ {name}: {msg}")
            if ok:
                waiting.remove(name)
        mappings = get_current_mappings()
        if mappings is None:
            log("❌ Could not read the drive mappings.")
            continue
        done = not waiting
        broken = broken_drives(mappings) if reconnect else []
        if broken:
            done = all(reconnect_drives(broken, vault, log).values()) and done
        if items:
            map_selected_shares(items, vault, log, skip_connected=True)
            healthy = {_remote_key(m["remote"]) for m in get_current_mappings() or []
                       if m["status"].upper() == "OK"}
            done = done and all(_remote_key(fr"\\{ip}\{share}") in healthy for ip, share, _ in items)
        if done:
            log("✅ Sign-in tasks finished.")
            success = True
            break
    try:
        VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        (VAULT_FILE.parent / "sign-in.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass
    return success


# ─── Free space ─────────────────────────────────────────────────────────────

def drive_space(letter, timeout=8):
    """(free, total) bytes, or None if the drive doesn't answer in time."""
    result = []

    def work():
        try:
            usage = shutil.disk_usage(f"{letter}\\")
            if usage.total < 2 ** 50:  # FTP servers can't tell: rclone then says 1 PB
                result.append((usage.free, usage.total))
        except OSError:
            pass

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    return result[0] if result else None


def format_size(size):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024


def space_text(space):
    """(description, is it nearly full?) for a drive_space result."""
    if not space or not space[1]:
        return "", False
    free, total = space
    percent = 100 * free / total
    low = percent < 10
    return (f"{'⚠ ' if low else ''}{format_size(free)} free of {format_size(total)} "
            f"({percent:.0f}% free)", low)


# ─── Export and import ──────────────────────────────────────────────────────

EXPORT_FORMAT = 1


def export_setup(path, servers, profiles, remotes=None):
    """Write servers, profiles and connections to one file. Logins are never included."""
    try:
        _write_json(Path(path), {
            "app": "REGTeches Quick Drive Mapper", "format": EXPORT_FORMAT,
            "servers": {name: {"ip": i["ip"], "shares": [_share_to_json(x) for x in i["shares"]]}
                        for name, i in servers.items()},
            "profiles": profiles,
            "remotes": remotes or {},
        })
    except OSError as e:
        return f"Could not export: {e}"
    return None


def read_setup_remotes(path):
    """The FTP/SFTP connections in an exported file ({} for older files)."""
    try:
        found = _read_json(Path(path)).get("remotes", {})
        remotes = {str(name): _clean_remote(info) for name, info in found.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"The connections in the file can't be read: {e}") from e
    for name, config in remotes.items():
        problem = check_remote(name, dict(config, key_file=""))  # the key may be elsewhere
        if problem and not (config["key_file"] and not config["user"]):
            raise ValueError(f"Connection '{name}': {problem}")
    return remotes


def read_setup(path):
    """Return (servers, profiles) from an export file, or raise ValueError."""
    try:
        data = _read_json(Path(path))
        if data.get("format") != EXPORT_FORMAT:
            raise ValueError("not a Quick Drive Mapper export")
        servers = {}
        for name, info in data["servers"].items():
            shares = [_share_from_json(x) for x in info.get("shares", [])]
            if not all(isinstance(x, (str, tuple)) for x in shares):
                raise ValueError("bad share list")
            servers[str(name)] = {"ip": str(info["ip"]), "shares": shares}
        profiles = {
            str(name): [{"ip": str(i["ip"]), "share": str(i["share"]),
                         "letter": str(i.get("letter", AUTO_LETTER))} for i in items]
            for name, items in data.get("profiles", {}).items()
        }
    except (OSError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"not a usable export file ({e})") from e
    return servers, profiles


def merge_setup(servers, profiles, new_servers, new_profiles):
    """Imported entries win; everything else you already have is kept."""
    incoming = {info["ip"] for info in new_servers.values()}
    merged = {name: info for name, info in servers.items()
              if name not in new_servers and info["ip"] not in incoming}
    merged.update(new_servers)
    return merged, dict(profiles, **new_profiles)


# ─── Finding servers ────────────────────────────────────────────────────────

def local_address():
    """This PC's address on the network it uses by default. Nothing is sent."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
    except OSError:
        return None


def find_servers(address, probe=None, resolve=None):
    """Hosts on the same /24 network that answer on the file-sharing port,
    as [(ip, name or "")]."""
    probe = probe or (lambda ip: server_online(ip, timeout=0.7))
    resolve = resolve or socket.gethostbyaddr
    prefix = address.rsplit(".", 1)[0]
    hosts = [f"{prefix}.{n}" for n in range(1, 255)]

    def name_of(ip):
        try:
            return resolve(ip)[0].split(".")[0]
        except (OSError, UnicodeError):
            return ""

    with ThreadPoolExecutor(max_workers=64) as pool:
        found = [ip for ip, up in zip(hosts, pool.map(probe, hosts)) if up]
        return list(zip(found, pool.map(name_of, found)))


# ─── Friendly drive names ───────────────────────────────────────────────────

def friendly_names(servers):
    """{remote key: name}. A custom "path | label" wins; otherwise the server's
    name without any "(...)" part, followed by the share: "Plex D"."""
    names = {}
    for server_name, info in servers.items():
        short = server_name.split("(")[0].strip() or server_name
        for entry in info["shares"]:
            if isinstance(entry, tuple) and entry[1] != entry[0]:
                share, name = entry
            else:
                share = entry[0] if isinstance(entry, tuple) else entry
                name = f"{short} {share}"
            names[_remote_key(fr"\\{info['ip']}\{share}")] = name
    return names


def read_label(remote):
    try:
        import winreg
        path = MOUNT_KEY + "\\##" + remote.strip("\\").replace("\\", "#")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "_LabelFromReg")[0]
    except (ImportError, OSError):
        return None


def write_label(remote, name):
    try:
        import winreg
        path = MOUNT_KEY + "\\##" + remote.strip("\\").replace("\\", "#")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            winreg.SetValueEx(key, "_LabelFromReg", 0, winreg.REG_SZ, name)
        return True
    except (ImportError, OSError):
        return False


def apply_labels(mappings, names):
    """Name mapped drives in Explorer. A name you typed yourself is never
    replaced: only empty names, or ones this app wrote earlier, are changed.
    Return how many changed."""
    saved = load_settings().get("labels")
    ours = dict(saved) if isinstance(saved, dict) else {}
    changed = 0
    for m in mappings:
        key = _remote_key(m["remote"])
        name = names.get(key)
        if not name:
            continue
        current = read_label(m["remote"])
        if current == name or (current and current != ours.get(key)):
            continue
        if write_label(m["remote"], name):
            ours[key] = name
            changed += 1
    if changed:
        save_setting("labels", ours)
        notify_explorer()
    return changed


def notify_explorer():
    """Ask Explorer to redraw drive names."""
    if os.name == "nt":
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED


def open_drive(letter):
    """Open the drive in Explorer. Return None or the error text."""
    try:
        os.startfile(f"{letter}\\")
    except (OSError, AttributeError) as e:
        return f"Could not open {letter} — {e}"
    return None


# ─── Manual ─────────────────────────────────────────────────────────────────

def manual_path():
    """The HTML manual: bundled inside the .exe, otherwise next to the script."""
    return Path(getattr(sys, "_MEIPASS", SCRIPT_DIR)) / "manual.html"


def open_manual():
    """Show the manual in the web browser. Return None or the error text."""
    source = manual_path()
    if not source.exists():
        return f"The manual is missing: {source}"
    try:
        if getattr(sys, "frozen", False):
            # The bundled copy disappears when the app closes, so keep one that stays.
            VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
            source = Path(shutil.copy2(source, VAULT_FILE.parent / "manual.html"))
        os.startfile(source)
    except (OSError, AttributeError) as e:
        return f"Could not open the manual: {e}"
    return None
