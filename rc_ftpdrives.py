"""FTP, FTPS and SFTP servers as drive letters.

Every file connection on RC's server list can be mounted: RC supplies the address
and login, rc_drive_engine runs rclone (with WinFsp) to make the drive. No second
server list, and passwords stay where RC already keeps them.
"""
import json
import os
import subprocess
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import rc_drive_engine as engine
import rc_drives
import rc_manager as core

PROTOCOLS = {"SFTP": "sftp", "FTP": "ftp", "FTPS": "ftps"}  # WebDAV and S3 are not offered
DEFAULT_KEYS = ("id_ed25519", "id_ecdsa", "id_rsa")


def options_file():
    return os.path.join(rc_drives.DATA, "ftp_drives.json")


def load_options():
    """Per connection: {"folder", "letter", "any_cert", "plain_ok"}."""
    try:
        with open(options_file(), encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def save_option(key, **changes):
    data = load_options()
    data[key] = dict(data.get(key, {}), **changes)
    try:
        os.makedirs(os.path.dirname(options_file()), exist_ok=True)
        with open(options_file(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError as e:
        core.log.warning("Could not save the drive options: %s", e)


def clean_name(text):
    """A drive name Windows accepts."""
    return "".join("-" if c in '\\/:*?"<>|' or c < " " else c for c in text).strip() or "server"


def connections(hosts):
    """Every file connection that can be a drive, as dicts with a unique key and name."""
    found, names = [], set()
    for h in hosts:
        for c in core.connection_list(h):
            if c["action"] != "files":
                continue
            view = core.variant(h, c["over"]) if c["over"] else h
            if view.get("file_mode") not in PROTOCOLS:
                continue
            extra = bool(c.get("extra"))
            label = c["label"] if extra else view["file_mode"]
            name = clean_name(h.get("name") or h["address"]) + (f" - {clean_name(label)}" if extra else "")
            base, n = name, 2
            while name.lower() in names:
                name, n = f"{base} ({n})", n + 1
            names.add(name.lower())
            found.append({"key": f"{h['id']}|{label}", "name": name, "host": h, "over": c["over"],
                          "label": label, "mode": view["file_mode"],
                          "port": int(view.get("file_port") or core.DEFAULT_FILE_PORT[view["file_mode"]])})
    return found


def cannot_mount(view):
    """Why rclone can't use this server's settings, or None."""
    if view.get("jump_host"):
        return "it is reached through a jump server, which drives can't use yet"
    if view.get("proxy"):
        return "it is reached through a proxy, which drives can't use yet"
    if view.get("totp_secret_enc"):
        return "it asks for a one-time code, which drives can't supply"
    if str(view.get("key_file") or "").lower().endswith(".ppk"):
        return "PuTTY .ppk keys aren't supported for drives: export the key in OpenSSH format"
    return None


def default_key():
    folder = os.path.join(os.path.expanduser("~"), ".ssh")
    return next((os.path.join(folder, k) for k in DEFAULT_KEYS if os.path.isfile(os.path.join(folder, k))), "")


def drive_config(view, conn, password, options):
    """(engine connection settings, password) for one RC connection."""
    protocol = PROTOCOLS[conn["mode"]]
    user = view.get("user") or ""
    key = view.get("key_file") or ""
    if protocol == "sftp" and not key and not password:
        key = default_key()  # RC's terminal would try these too
    if protocol != "sftp":
        key = ""
        if not user:
            user, password = "anonymous", password or "anonymous@"
    return {"protocol": protocol, "host": view["address"], "port": conn["port"], "user": user,
            "path": options.get("folder", ""), "letter": options.get("letter") or engine.AUTO_LETTER,
            "key_file": os.path.expandvars(os.path.expanduser(key)) if key else "",
            "any_cert": bool(options.get("any_cert")),
            "implicit_tls": protocol == "ftps" and conn["port"] == engine.IMPLICIT_TLS_PORT,
            "at_sign_in": False}, password


def rc_trusted(host, port):
    """The keys RC's own trusted list holds for a server, as (type, key) pairs."""
    field = (host if port == 22 else f"[{host}]:{port}").lower()
    try:
        with open(core.KNOWN_HOSTS, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return set()
    return {tuple(x.split()[1:3]) for x in lines
            if len(x.split()) >= 3 and field in x.split()[0].lower().split(",")}


def check_server_key(app, config):
    """Called from a worker thread before an SFTP mount. Returns None or why not."""
    host, port = config["host"], config["port"]
    scanned = engine.scan_host_key(host, port)
    state = engine.host_key_state(host, port, scanned)
    if state == "unreachable":
        return "the server didn't answer (check the address, port and that SFTP is on)"
    if state == "trusted":
        return None
    known = rc_trusted(host, port)
    if not known & {tuple(x.split()[1:3]) for x in scanned}:  # RC hasn't already trusted it
        changed = state == "changed" or bool(known)
        prints = "\n".join(engine.fingerprint(x) for x in scanned)
        question = (f"{host} is not showing the key trusted before. That happens when a server is "
                    "reinstalled, but it can also mean something is pretending to be it." if changed
                    else f"First connection to {host}, port {port}.")
        agreed = core.ui_call(app, lambda: messagebox.askyesno(
            "The server's key has changed" if changed else "New server",
            f"{question}\n\n{prints}\n\nTrust this key?", icon="warning" if changed else "question",
            default="no" if changed else "yes", parent=app.root))
        if not agreed:
            return "the server was not trusted"
    return engine.trust_host(host, port, scanned)


class FtpTab(rc_drives._Page):
    def __init__(self, app):
        super().__init__(app, "📂 FTP and SFTP drives",
                         "Right-click a server to give it a drive letter. Drives stay when RC is closed.")
        self.mappings, self.conns, self.space = [], {}, {}
        self.session_logins = {}  # drive name -> password typed this session but not saved
        self.button("Mount drive", self.mount_selected, "ssh")
        ttk.Label(self.bar, text="Drive letter:").pack(side="left", padx=(8, 4))
        self.letter = tk.StringVar(value=engine.AUTO_LETTER)
        ttk.Combobox(self.bar, textvariable=self.letter, state="readonly", width=6,
                     values=[engine.AUTO_LETTER] + engine.DRIVE_LETTERS_AVAILABLE).pack(side="left", padx=(0, 10))
        self.button("📂 Open", self.open_selected, "files")
        self.button("Disconnect", self.disconnect_selected, "verify")
        self.button("⟳", self.refresh, side="right", width=3)
        self.install = ttk.Button(self.bar, text="Install rclone / WinFsp…", command=self.install_tools)
        self.list = self.tree((("name", "Server", 230), ("goes", "Goes to", 330),
                               ("drive", "Drive", 60), ("state", "State", 220)))
        self.list.bind("<Button-3>", self.menu_for)
        self.list.bind("<Double-1>", self.double)
        engine.connect_saved = self.reconnect_by_name  # used by "Reconnect"
        self.draw()
        self.refresh()

    # ── list ──
    def draw(self):
        selected = self.list.selection()
        self.list.delete(*self.list.get_children())
        self.conns = {c["key"]: c for c in connections(self.app.hosts)}
        live = {m.get("name"): m for m in self.mappings if m.get("kind") == "remote"}
        options = load_options()
        for key, c in sorted(self.conns.items(), key=lambda kv: kv[1]["name"].lower()):
            mapping = live.get(c["name"])
            view = core.effective_host(core.variant(c["host"], c["over"]) if c["over"] else c["host"])
            goes = f"{PROTOCOLS[c['mode']]}://{view.get('user') or 'anonymous'}@{view['address']}:{c['port']}"
            folder = options.get(key, {}).get("folder", "")
            if folder:
                goes += "/" + folder.lstrip("/")
            letter, state, tag = "", "", ""
            if mapping:
                up = mapping["status"] == "OK"
                letter, state, tag = mapping["letter"], "● Connected" if up else "● Disconnected", "running" if up else "error"
            elif cannot_mount(view):
                state, tag = "Can't be a drive", "warn"
            self.list.insert("", "end", iid=key, text=c["name"], values=(goes, letter, state), tags=(tag,))
        self.list.selection_set([k for k in selected if self.list.exists(k)])

    def refresh(self, then=""):
        def work():
            mappings = engine.get_current_mappings()
            if mappings is None:
                raise OSError("Could not read the current drive mappings.")
            return mappings, engine.missing_tools()

        def done(result):
            self.mappings, missing = result
            self.draw()
            if missing:
                self.install.pack(side="right", padx=(6, 0))
                self.message.set("⚠ Install " + " and ".join(n for n, _ in missing) + " to use these drives.")
            else:
                self.install.pack_forget()
                self.message.set(then or ("No server here offers SFTP or FTP yet." if not self.conns else
                                          f"{sum(m.get('kind') == 'remote' for m in self.mappings)} FTP/SFTP drive(s) mounted."))

        self.run("Reading the drives…", work, done)

    def drive_of(self, key):
        return self.list.set(key, "drive")

    def selected(self):
        return [self.conns[k] for k in self.list.selection() if k in self.conns]

    # ── right-click ──
    def menu_for(self, event):
        if self.right_clicked(event):
            self.popup(event, self.menu_entries())
        else:
            self.popup(event, [("Refresh", self.refresh)])
        return "break"

    def menu_entries(self):
        picked = self.selected()
        if not picked:
            return [("Refresh", self.refresh)]
        c = picked[0]
        letter = self.drive_of(c["key"])
        up = "Connected" in self.list.set(c["key"], "state")
        entries = []
        if not up:
            entries.append(("Reconnect" if letter else "Mount drive", lambda: self.mount(c)))
            used = engine.used_drive_letters(self.mappings)
            free = [(x, lambda x=x: self.mount(c, x)) for x in engine.DRIVE_LETTERS_AVAILABLE if x not in used]
            if free:
                entries.append(("Mount as drive letter", free))
            entries.append(("Mount a folder on the server…", lambda: self.choose_folder(c)))
        if letter:
            entries += [("Open", self.open_selected), (f"Disconnect {letter}", self.disconnect_selected)]
        entries += [None, ("Copy address", lambda: self.copy(self.list.set(c["key"], "goes"))),
                    ("Edit server…", lambda: self.edit(c)), ("Refresh", self.refresh)]
        return entries

    def double(self, event):
        key = self.list.identify_row(event.y)
        if not key:
            return None
        self.list.selection_set(key)
        self.open_selected() if "Connected" in self.list.set(key, "state") else self.mount_selected()
        return "break"

    def edit(self, c):
        self.app.select_host(c["host"]["id"])
        self.app.edit_host()

    def choose_folder(self, c):
        current = load_options().get(c["key"], {}).get("folder", "")
        folder = simpledialog.askstring(
            "Folder on the server", f"Folder of {c['name']} to show as the drive\n"
            "(empty: the login's own folder; start with / for a full path)",
            initialvalue=current, parent=self.app.root)
        if folder is None:
            return
        save_option(c["key"], folder=folder.strip())
        self.draw()
        self.mount(c)

    # ── mounting ──
    def mount_selected(self):
        picked = self.selected()
        if not picked:
            self.message.set("⚠ Pick a server first.")
            return
        wanted = self.letter.get()
        self.mount(picked[0], None if wanted == engine.AUTO_LETTER else wanted)

    def mount(self, c, letter=None):
        """Ask for anything needed (on the window's thread), then mount in the background."""
        if self.working:
            self.message.set("⚠ Still working on the last request.")
            return
        h = core.variant(c["host"], c["over"]) if c["over"] else c["host"]
        view = core.effective_host(h)
        problem = cannot_mount(view)
        if problem:
            self.message.set(f"❌ {c['name']}: {problem}.")
            return
        missing = engine.missing_tools()
        if missing:
            self.message.set("⚠ Install " + " and ".join(n for n, _ in missing) + " first.")
            return
        options = load_options().get(c["key"], {})
        if c["mode"] == "FTP" and not options.get("plain_ok"):
            if not messagebox.askyesno(
                    "Plain FTP", f"{c['name']} uses plain FTP: the password and files travel unencrypted.\n\n"
                    "Mount it anyway?", icon="warning", default="no", parent=self.app.root):
                return
            save_option(c["key"], plain_ok=True)
        if c["mode"] == "SFTP" and (view.get("key_file") or default_key()) and not view.get("password_enc"):
            login = (view.get("user") or self.app.ask_user(view), "")  # a key: nothing to type
        else:
            login = self.app.credentials(h, allow_anonymous=c["mode"] != "SFTP")
        if not login or (c["mode"] == "SFTP" and not login[0]):
            return
        view = self.app.live_address(dict(view, user=login[0] or ""))
        config, password = drive_config(view, c, login[1], load_options().get(c["key"], {}))
        self.session_logins[c["name"]] = (config, password)

        def done(result):
            ok, message, drive = result
            if ok:
                self.app.mark_connected(c["host"])
            self.finish(f"✅ {c['name']}: {message}" if ok else f"❌ {c['name']}: {message}")

        self.run(f"Mounting {c['name']}…", lambda: self.connect(c, config, password, letter), done)

    def connect(self, c, config, password, letter):
        """Worker thread: trust the server, mount, and offer to accept a self-signed certificate."""
        if config["protocol"] == "sftp":
            problem = check_server_key(self.app, config)
            if problem:
                return False, problem, ""
        result = engine.connect_remote(c["name"], config, password, letter)
        if not result[0] and config["protocol"] == "ftps" and "certificate" in result[1] and not config["any_cert"]:
            if core.ui_call(self.app, lambda: messagebox.askyesno(
                    "Certificate not trusted",
                    f"{c['name']} presents a certificate Windows doesn't trust. That is normal for a home "
                    "server with a self-signed certificate.\n\nAccept it for this server?", icon="warning",
                    default="no", parent=self.app.root)):
                config["any_cert"] = True
                save_option(c["key"], any_cert=True)
                result = engine.connect_remote(c["name"], config, password, letter)
        self.log(("✅ " if result[0] else "❌ ") + f"{c['name']}: {result[1]}")
        return result

    def reconnect_by_name(self, name, vault=None, letter=None):
        """Reconnect a drive that stopped, using this session's login or RC's saved one."""
        c = next((x for x in connections(self.app.hosts) if x["name"] == name), None)
        if c is None:
            return False, "that server is no longer in the list", letter or ""
        if name in self.session_logins:
            config, password = self.session_logins[name]
        else:
            view = core.effective_host(core.variant(c["host"], c["over"]) if c["over"] else c["host"])
            saved = core.unprotect_password(view["password_enc"]) if view.get("password_enc") else ""
            problem = cannot_mount(view)
            if problem:
                return False, problem, letter or ""
            config, password = drive_config(view, c, saved, load_options().get(c["key"], {}))
        return engine.connect_remote(name, config, password, letter)

    def finish(self, text):
        self.refresh(text)
        self.app.status.set(text)

    # ── open, disconnect, install ──
    def open_selected(self):
        letters = [self.drive_of(c["key"]) for c in self.selected() if self.drive_of(c["key"])]
        if not letters:
            self.message.set("⚠ Pick a mounted server first.")
        rc_drives.open_letters(letters)

    def disconnect_selected(self):
        letters = [self.drive_of(c["key"]) for c in self.selected() if self.drive_of(c["key"])]
        if not letters:
            self.message.set("⚠ Pick a mounted server first.")
            return
        if messagebox.askyesno("Disconnect", f"Disconnect {', '.join(letters)}?\n"
                               "Open files on the drive(s) will be closed.", parent=self.app.root):
            self.unmap(letters, self.finish)

    def install_tools(self):
        missing = engine.missing_tools()
        if not missing:
            self.refresh()
            return
        names = " and ".join(n for n, _ in missing)
        if messagebox.askyesno(
                "Install helper programs", f"A window will open and use winget to install {names} from their "
                "official releases. Answer its questions; Windows may ask for permission. Press ⟳ when it "
                "has finished.", parent=self.app.root):
            try:
                subprocess.Popen(["powershell.exe", "-NoProfile", "-NoExit", "-Command",
                                  engine.install_command(missing)], creationflags=core.CREATE_NEW_CONSOLE)
            except OSError as e:
                self.message.set(f"❌ Could not start the installer: {e}")


def open_tab(app):
    tab = getattr(app, "ftp_tab", None)
    already = tab is not None and str(tab) in app.nb.tabs()
    tab = app.open_singleton("ftp_tab", lambda: FtpTab(app), "📂 FTP / SFTP")
    if already:
        tab.refresh()
    return tab


def mount_server(app, host=None):
    """Show the selected server's file connections; mount it straight away if it has just one."""
    host = host or app.current()
    tab = open_tab(app)
    if not host:
        return tab

    def pick():
        if not tab.winfo_exists():
            return
        if tab.working:
            tab.after(150, pick)
            return
        keys = [k for k, c in tab.conns.items() if c["host"]["id"] == host["id"]]
        if not keys:
            tab.message.set(f"⚠ {host.get('name')} has no SFTP or FTP connection.")
            return
        tab.list.selection_set(keys)
        tab.list.see(keys[0])
        if len(keys) == 1 and not tab.drive_of(keys[0]):
            tab.mount(tab.conns[keys[0]])
        elif len(keys) > 1:
            tab.message.set("Right-click the connection you want to mount.")

    pick()
    return tab
