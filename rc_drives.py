"""Drives: the Quick Drive Mapper inside RC.

A coloured menu bar and a left sidebar around RC's window, plus two tabs: Drives
(tick shares, map them) and Connected (open, disconnect, reconnect). The work is
done by rc_drive_engine, copied from Quick Drive Mapper; this file is only screens.
"""
import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import rc_drive_engine as engine
import rc_manager as core
import rc_theme

# RC's own copies, so the stand-alone Drive Mapper is never changed.
DATA = os.path.join(core.APP_DIR, "drives")
PRIVATE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "REGTeches", "RC-merged")


def use_prototype_folders(data=DATA, private=PRIVATE):
    from pathlib import Path
    os.makedirs(data, exist_ok=True)
    os.makedirs(private, exist_ok=True)
    engine.SERVERS_FILE = Path(data) / "drivemapper_servers.json"
    engine.PROFILES_FILE = Path(data) / "drivemapper_profiles.json"
    engine.SETTINGS_FILE = Path(data) / "drivemapper_settings.json"
    engine.VAULT_FILE = Path(private) / "vault.json"
    engine.HISTORY_FILE = Path(private) / "history.log"
    engine.LEGACY_VAULT_FILE = Path(data) / "drivemapper_vault.json"


# ── Window chrome ────────────────────────────────────────────────────────────

# (key, label, colour of its marker, app method)
NAV = (
    ("servers", "🖥  Servers", rc_theme.CONN["rdp"], "show_overview"),
    ("drives", "💽  Drives", rc_theme.CONN["smb"], "open_drives"),
    ("ftp", "📂  FTP / SFTP", rc_theme.CONN["files"], "open_ftp_drives"),
    ("connected", "🔗  Connected", rc_theme.CONN["ssh"], "open_connected"),
    ("quick", "⌕  Quick connect", rc_theme.CONN["web"], "quick_connect"),
    ("tunnels", "⇄  Tunnels", rc_theme.CONN["vnc"], "open_tunnels"),
    ("snippets", "▤  Snippets", rc_theme.CONN["files"], "open_snippets"),
    ("keys", "🔑  Keys", rc_theme.CONN["stats"], "open_keys"),
    ("settings", "⚙  Settings", rc_theme.CONN["ssh_ext"], "open_prefs"),
)
# which sidebar item lights up for the tab in front
TAB_KEYS = {"DrivesTab": "drives", "FtpTab": "ftp", "ConnectedTab": "connected", "TunnelsTab": "tunnels",
            "SnippetsTab": "snippets", "KeysTab": "keys", "PrefsTab": "settings"}


def chrome_colors(theme):
    """Colours for the bar and sidebar; Classic Light has only system names, so give it real ones."""
    if theme.name == "Classic Light":
        return dict(panel="#ececec", fg="#1a1a1a", active="#dcdcdc", tabsel="#1a63c9", btn="#33475b", bg="#f6f6f6")
    return theme.colors()


class MenuBar(tk.Frame):
    """RC's menus on a bar that can be coloured (Windows draws its own menu bar in plain colours)."""

    def __init__(self, parent, menus):
        super().__init__(parent)
        self.buttons = {}
        for label, menu in menus:
            button = tk.Button(self, text=label, relief="flat", bd=0, padx=12, pady=5,
                               font=("Segoe UI", 10), cursor="hand2")
            button.configure(command=lambda b=button, m=menu: self.drop(b, m))
            button.pack(side="left")
            self.buttons[label] = (button, menu)

    def drop(self, button, menu):
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def recolor(self, c):
        self.configure(bg=c["btn"])
        for button, _ in self.buttons.values():
            button.configure(bg=c["btn"], fg="#ffffff", activebackground=c["tabsel"], activeforeground="#ffffff")


class Sidebar(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app, self.current, self.colors = app, "servers", None
        self.items = {}
        for key, label, mark, method in NAV:
            row = tk.Frame(self)
            row.pack(fill="x", padx=8, pady=(8 if key == "servers" else 2, 0))
            strip = tk.Frame(row, bg=mark, width=6)
            strip.pack(side="left", fill="y")
            button = tk.Button(row, text=label, anchor="w", relief="flat", bd=0, padx=10, pady=7,
                               font=("Segoe UI", 10, "bold"), cursor="hand2",
                               command=lambda k=key, m=method: self.choose(k, m))
            button.pack(side="left", fill="x", expand=True)
            self.items[key] = (row, button)
        tk.Frame(self, width=1, height=1).pack()

    def choose(self, key, method):
        getattr(self.app, method)()
        self.follow()

    def follow(self):
        """Light up the item that matches the tab in front."""
        tab = self.app.cur_tab()
        if tab is None or tab is self.app.home:
            self.current = "servers"
        else:
            self.current = TAB_KEYS.get(type(tab).__name__, "")
        self.paint()

    def recolor(self, c):
        self.colors = c
        self.paint()

    def paint(self):
        c = self.colors
        if not c:
            return
        self.configure(bg=c["panel"])
        for key, (row, button) in self.items.items():
            on = key == self.current
            row.configure(bg=c["panel"])
            button.configure(bg=c["tabsel"] if on else c["panel"], fg="#ffffff" if on else c["fg"],
                             activebackground=c["tabsel"] if on else c["active"],
                             activeforeground="#ffffff" if on else c["fg"])


# ── Tabs ─────────────────────────────────────────────────────────────────────

def open_letters(letters):
    """Show up to four drives in File Explorer, without waiting on a slow one."""
    for letter in list(letters)[:4]:
        threading.Thread(target=engine.open_drive, args=(letter,), daemon=True).start()

class _Page(ttk.Frame):
    def __init__(self, app, title, hint):
        super().__init__(app.nb, padding=16)
        self.app = app
        ttk.Label(self, text=title, font=("Segoe UI", 18, "bold")).pack(anchor="w")
        ttk.Label(self, text=hint, foreground="#555").pack(anchor="w", pady=(0, 10))
        self.bar = ttk.Frame(self)
        self.bar.pack(fill="x", pady=(0, 8))
        self.message = tk.StringVar()
        ttk.Label(self, textvariable=self.message, font=("Segoe UI", 10, "bold")).pack(side="bottom", anchor="w", pady=(8, 0))
        self.working = False
        self.buttons = []

    def button(self, text, command, kind=None, side="left", busy_locks=True, **options):
        style = f"{kind}.Conn.TButton" if kind else "TButton"
        b = ttk.Button(self.bar, text=text, command=command, style=style, **options)
        b.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
        if busy_locks:
            self.buttons.append(b)
        return b

    def tree(self, columns):
        wrap = ttk.Frame(self)
        wrap.pack(fill="both", expand=True)
        tree = ttk.Treeview(wrap, columns=[c[0] for c in columns[1:]], selectmode="extended")
        for index, (key, text, width) in enumerate(columns):
            name = "#0" if index == 0 else key
            tree.heading(name, text=text, anchor="w")
            tree.column(name, width=width, anchor="w", stretch=index == 0)
        scroll = ttk.Scrollbar(wrap, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        for tag, color in (("running", "#1a7f37"), ("error", "#b3261e"), ("warn", "#b45309")):
            tree.tag_configure(tag, foreground=color)
        return tree

    def run(self, working_text, work, done):
        """Run work() in the background, one job at a time, then done(result) on the window."""
        if self.working:
            self.message.set("⚠ Still working on the last request.")
            return
        self.working = True
        self.message.set(working_text)
        for b in self.buttons:
            b.state(["disabled"])

        def finish(result, error):
            self.working = False
            if not self.winfo_exists():
                return
            for b in self.buttons:
                b.state(["!disabled"])
            if error:
                self.message.set(f"❌ {error}")
            else:
                done(result)

        def thread():
            try:
                result, error = work(), None
            except Exception as e:  # shown to the user, never swallowed
                core.log.exception("Drive job failed")
                result, error = None, str(e)
            self.app.post(lambda: finish(result, error))

        threading.Thread(target=thread, daemon=True).start()

    def log(self, text):
        engine.write_history(text)

    def unmap(self, letters, then):
        """Disconnect drives (already confirmed), then call then(summary)."""
        def done(results):
            waiting = [x for x, (ok, msg) in zip(letters, results) if not ok and engine.UPLOADING in msg]
            if waiting and messagebox.askyesno(
                    "Files are still uploading",
                    f"Files on {', '.join(waiting)} are still being sent to the server.\n\nDisconnect anyway? "
                    "Unsent files stay on this PC and go the next time that server is mounted.",
                    icon="warning", default="no", parent=self.app.root):
                self.run("Disconnecting…", lambda: [engine.unmap_drive(x, force=True) for x in waiting],
                         lambda forced: then("; ".join(m for _, m in forced)))
                return
            then("; ".join(m for _, m in results))

        self.run("Disconnecting…", lambda: [engine.unmap_drive(x) for x in letters], done)

    def right_clicked(self, event):
        """The row under the mouse, selected (a selection that includes it is kept)."""
        iid = self.list.identify_row(event.y)
        if not iid:
            return None
        if iid not in self.list.selection():
            self.list.selection_set(iid)
        self.list.focus(iid)
        return iid

    def popup(self, event, entries):
        """Show a right-click menu. Entries: None (a line), (label, command) or
        (label, [entries]) for a submenu. Anything that changes drives waits while busy."""
        self.menu = self.build_menu(self, entries)
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def build_menu(self, parent, entries):
        menu = tk.Menu(parent, tearoff=0)
        for entry in entries:
            if entry is None:
                menu.add_separator()
                continue
            label, action = entry
            state = "disabled" if self.working and label not in ("Open", "Copy address") else "normal"
            if isinstance(action, list):
                menu.add_cascade(label=label, menu=self.build_menu(menu, action), state=state)
            else:
                menu.add_command(label=label, command=action, state=state)
        return menu

    def copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.message.set(f"Copied {text}")


class DrivesTab(_Page):
    def __init__(self, app):
        super().__init__(app, "💽 Map network drives",
                         "Right-click a share to map or disconnect it. Ctrl or Shift picks several.")
        self.servers = engine.load_servers()
        self.vault = engine.load_vault()
        self.mappings = []
        self.results = {}
        self.button("Map selected", self.map_selected, "ssh")
        ttk.Label(self.bar, text="Drive letter:").pack(side="left", padx=(8, 4))
        self.letter = tk.StringVar(value=engine.AUTO_LETTER)
        ttk.Combobox(self.bar, textvariable=self.letter, state="readonly", width=6,
                     values=[engine.AUTO_LETTER] + engine.DRIVE_LETTERS_AVAILABLE).pack(side="left", padx=(0, 10))
        self.button("📂 Open", self.open_selected, "files")
        self.button("Disconnect", self.disconnect_selected, "verify")
        self.button("⟳", self.refresh, side="right", width=3)
        self.button("Scan", self.scan_selected, side="right", width=6)
        self.list = self.tree((("share", "Server / share", 220), ("drive", "Drive", 60),
                               ("state", "State", 170), ("space", "Free space", 330)))
        self.list.tag_configure("group", font=("Segoe UI", 10, "bold"))
        self.list.bind("<Double-1>", self.double)
        self.list.bind("<Button-3>", self.menu_for)
        self.draw()
        self.refresh()

    # rows are "g<n>" for a server and "s<n>.<m>" for a share
    def draw(self):
        opened = {i: self.list.item(i, "open") for i in self.list.get_children()}
        selected = self.list.selection()
        self.list.delete(*self.list.get_children())
        self.rows = {}
        by_remote = {engine._remote_key(m["remote"]): m for m in self.mappings}
        for n, (name, info) in enumerate(self.servers.items()):
            group = f"g{n}"
            mapped = 0
            self.list.insert("", "end", iid=group, tags=("group",))
            for k, share in enumerate(info["shares"]):
                path, label = share if isinstance(share, tuple) else (share, share)
                remote = fr"\\{info['ip']}\{path}"
                mapping = by_remote.get(engine._remote_key(remote))
                failed = self.results.get(engine._remote_key(remote))
                letter, state, tag, space = "", "", "", ""
                if mapping:
                    mapped += 1
                    up = mapping["status"].upper() == "OK"
                    letter, state, tag = mapping["letter"], "● Connected" if up else "● Disconnected", "running" if up else "error"
                    space = engine.space_text(self.space.get(letter))[0] if up else ""
                if failed and failed["state"] not in engine.SUCCESS_STATES:
                    state, tag = f"✕ {failed['reason']}", "error"
                iid = f"s{n}.{k}"
                self.list.insert(group, "end", iid=iid, text=f"  {label}", values=(letter, state, space), tags=(tag,))
                self.rows[iid] = (info["ip"], path, remote, letter)
            self.list.item(group, text=f"{name}   ({info['ip']})",
                           values=("", f"{mapped} of {len(info['shares'])} connected" if mapped else "", ""),
                           open=opened.get(group, bool(mapped)))
        self.list.selection_set([i for i in selected if self.list.exists(i)])
        if not self.servers:
            self.message.set("No servers yet: pick one on the left and press Map drives.")

    space = {}

    def refresh(self):
        def work():
            mappings = engine.get_current_mappings()
            if mappings is None:
                raise OSError("Could not read the current drive mappings.")
            space = {m["letter"]: engine.drive_space(m["letter"], 4) for m in mappings if m["status"].upper() == "OK"}
            return mappings, space

        def done(result):
            self.mappings, self.space = result
            engine.apply_labels(self.mappings, engine.friendly_names(self.servers))
            self.draw()
            self.message.set(f"{len(self.mappings)} drive(s) mapped on this PC.")

        self.run("Reading the drives…", work, done)

    def selected_shares(self):
        picked = []
        for iid in self.list.selection():
            children = self.list.get_children(iid) if iid.startswith("g") else (iid,)
            picked += [self.rows[c] for c in children if self.rows[c] not in picked]
        return picked

    def menu_for(self, event):
        iid = self.right_clicked(event)
        if iid:
            self.popup(event, self.menu_entries(iid))
        return "break"

    def menu_entries(self, iid):
        picked = self.selected_shares()
        mapped = [row for row in picked if row[3]]
        unmapped = [row for row in picked if not row[3]]
        used = engine.used_drive_letters(self.mappings)
        letters = [(x, lambda letter=x: self.map_selected(letter))
                   for x in engine.DRIVE_LETTERS_AVAILABLE if x not in used]
        several = len(picked) > 1
        entries = []
        if iid.startswith("g"):
            entries.append(("Map all shares on this server", lambda: self.map_selected(engine.AUTO_LETTER)))
        elif unmapped or not mapped:
            entries.append((f"Map {len(picked)} drives" if several else "Map drive",
                            lambda: self.map_selected(engine.AUTO_LETTER)))
        elif any(self.is_down(row) for row in mapped):
            entries.append(("Reconnect", lambda: self.map_selected(engine.AUTO_LETTER)))
        if letters and picked and not several:
            entries.append(("Move to drive letter" if mapped else "Map as drive letter", letters))
        if mapped:
            if entries:
                entries.append(None)
            entries.append(("Open", self.open_selected))
            entries.append(("Disconnect " + ", ".join(row[3] for row in mapped[:4])
                            + ("…" if len(mapped) > 4 else ""), self.disconnect_selected))
        entries.append(None)
        if iid.startswith("s"):
            entries.append(("Copy address", lambda address=self.rows[iid][2]: self.copy(address)))
        entries.append(("Scan server for shares", self.scan_selected))
        entries.append(("Refresh", self.refresh))
        return entries

    def is_down(self, row):
        return any(m["letter"] == row[3] and m["status"].upper() != "OK" for m in self.mappings)

    def map_selected(self, wanted=None):
        picked = self.selected_shares()
        if not picked:
            self.message.set("⚠ Pick a share first.")
            return
        wanted = wanted or self.letter.get()
        # a chosen letter goes to the first share; the rest get free letters
        items = [(ip, path, wanted if i == 0 else engine.AUTO_LETTER) for i, (ip, path, _, _) in enumerate(picked)]
        vault = {ip: dict(c) for ip, c in self.vault.items()}

        def done(results):
            self.results = {engine._remote_key(r["remote"]): r for r in results}
            summary = engine.summarize(results)[0]
            self.finish_then_refresh(summary)

        self.run(f"Mapping {len(items)} share(s)…",
                 lambda: engine.map_selected_shares(items, vault, self.log), done)

    def finish_then_refresh(self, summary):
        self.refresh()
        self.after(100, lambda: self._say_when_idle(summary))

    def _say_when_idle(self, text):
        if self.working:
            self.after(200, lambda: self._say_when_idle(text))
        else:
            self.message.set(text)
            self.app.status.set(text)

    def open_selected(self):
        letters = [row[3] for row in self.selected_shares() if row[3]]
        if not letters:
            self.message.set("⚠ Pick a connected share first.")
        open_letters(letters)

    def double(self, event):
        iid = self.list.identify_row(event.y)
        if not iid.startswith("s"):
            return None
        self.list.selection_set(iid)
        self.open_selected() if self.rows[iid][3] else self.map_selected()
        return "break"

    def disconnect_selected(self):
        letters = [row[3] for row in self.selected_shares() if row[3]]
        if not letters:
            self.message.set("⚠ Pick a connected share first.")
            return
        if not messagebox.askyesno("Disconnect", f"Disconnect {', '.join(letters)}?\n"
                                   "Open files on the drive(s) will be closed.", parent=self.app.root):
            return
        self.unmap(letters, self.finish_then_refresh)

    def scan_selected(self):
        selection = self.list.selection()
        if not selection:
            self.message.set("⚠ Pick a server (or one of its shares) first.")
            return
        group = selection[0] if selection[0].startswith("g") else self.list.parent(selection[0])
        name = list(self.servers)[int(group[1:])]
        self.scan(name, self.servers[name]["ip"])

    def scan(self, name, address):
        """Ask a server for its shares and add any new ones to the list."""
        creds = engine.usable_creds(self.vault.get(address, {}))

        def done(result):
            shares, error = result
            if error:
                self.message.set(f"❌ {name}: {error}")
                return
            info = self.servers.setdefault(name, {"ip": address, "shares": []})
            known = {(s[0] if isinstance(s, tuple) else s).lower() for s in info["shares"]}
            new = [s for s in shares if s.lower() not in known]
            info["shares"] += new
            problem = engine.save_servers(self.servers)
            self.draw()
            group = f"g{list(self.servers).index(name)}"
            self.list.item(group, open=True)
            self.list.selection_set(group)
            self.list.see(group)
            self.message.set(problem or f"✅ {name}: {len(new)} new share(s), {len(info['shares'])} in the list.")

        self.run(f"Scanning {name}…", lambda: engine.scan_shares(address, creds.get("user"), creds.get("pass")), done)

    def show_server(self, name, address):
        """Jump to the server RC has selected; scan it if the Drives list doesn't know it."""
        for n, info in enumerate(self.servers.values()):
            if info["ip"].lower() == address.lower():
                group = f"g{n}"
                self.list.item(group, open=True)
                self.list.selection_set(group)
                self.list.see(group)
                return
        if self.working:
            self.after(200, lambda: self.show_server(name, address))
        else:
            self.scan(name, address)


class ConnectedTab(_Page):
    def __init__(self, app):
        super().__init__(app, "🔗 Connected drives", "Nothing is disconnected until you confirm it.")
        self.mappings = []
        self.button("⟳ Refresh", self.refresh, "web")
        self.button("📂 Open", self.open_selected, "files")
        self.button("Reconnect broken", self.reconnect, "ssh")
        self.button("Disconnect all", lambda: self.disconnect(True), "verify", side="right")
        self.button("Disconnect selected", lambda: self.disconnect(False), side="right")
        self.list = self.tree((("name", "Drive", 200), ("remote", "Goes to", 230),
                               ("state", "State", 150), ("space", "Free space", 330)))
        self.list.bind("<Button-3>", self.menu_for)
        self.list.bind("<Double-1>", lambda e: self.list.identify_row(e.y) and self.open_selected())
        self.refresh()

    def menu_for(self, event):
        if self.right_clicked(event):
            self.popup(event, self.menu_entries())
        else:
            self.popup(event, [("Refresh", self.refresh)])
        return "break"

    def menu_entries(self):
        picked = [m for m in self.mappings if m["letter"] in self.list.selection()]
        entries = [("Open", self.open_selected),
                   ("Disconnect " + ", ".join(m["letter"] for m in picked[:4]) + ("…" if len(picked) > 4 else ""),
                    lambda: self.disconnect(False))]
        if engine.broken_drives(picked):
            entries.append(("Reconnect broken drives", self.reconnect))
        entries.append(None)
        if len(picked) == 1:
            entries.append(("Copy address", lambda: self.copy(picked[0]["remote"])))
        entries.append(("Refresh", self.refresh))
        return entries

    def refresh(self, then=""):
        def work():
            mappings = engine.get_current_mappings()
            if mappings is None:
                raise OSError("Could not read the current drive mappings.")
            return mappings, {m["letter"]: engine.drive_space(m["letter"], 4)
                              for m in mappings if m["status"].upper() == "OK"}

        def done(result):
            self.mappings, space = result
            names = engine.friendly_names(engine.load_servers())
            self.list.delete(*self.list.get_children())
            for m in self.mappings:
                up = m["status"].upper() == "OK"
                name = m.get("name") or engine.read_label(m["remote"]) or names.get(engine._remote_key(m["remote"]), "")
                self.list.insert("", "end", iid=m["letter"], text=f"{m['letter']}  {name}",
                                 values=(m["remote"], "● Connected" if up else "● " + m["status"],
                                         engine.space_text(space.get(m["letter"]))[0]),
                                 tags=("running" if up else "error",))
            self.message.set(then or (f"{len(self.mappings)} drive(s)." if self.mappings else "No drives are mapped."))

        self.run("Reading the drives…", work, done)

    def open_selected(self):
        open_letters(self.list.selection())

    def disconnect(self, everything):
        letters = [m["letter"] for m in self.mappings] if everything else list(self.list.selection())
        if not letters:
            self.message.set("⚠ Nothing to disconnect." if everything else "⚠ Pick a drive first.")
            return
        if not messagebox.askyesno("Disconnect", f"Disconnect {len(letters)} drive(s)?\n{', '.join(letters)}\n\n"
                                   "Open files on them will be closed.", icon="warning", parent=self.app.root):
            return

        self.unmap(letters, self.refresh)

    def reconnect(self):
        broken = engine.broken_drives(self.mappings)
        if any(m.get("kind") == "remote" for m in broken):
            import rc_ftpdrives  # FTP/SFTP drives reconnect with RC's logins
            rc_ftpdrives.open_tab(self.app)
            self.app.nb.select(self)
        if not broken:
            self.message.set("✅ No broken drives to reconnect.")
            return
        vault = engine.load_vault()

        def done(results):
            good = sum(results.values())
            self.refresh(f"{good} of {len(results)} drive(s) reconnected.")

        self.run("Reconnecting…", lambda: engine.reconnect_drives(broken, vault, self.log), done)


# ── Hooks used by rc_manager.App ─────────────────────────────────────────────

def open_drives(app):
    return app.open_singleton("drives_tab", lambda: DrivesTab(app), "💽 Drives")


def open_connected(app):
    tab = getattr(app, "connected_tab", None)
    already = tab is not None and str(tab) in app.nb.tabs()
    tab = app.open_singleton("connected_tab", lambda: ConnectedTab(app), "🔗 Connected")
    if already:
        tab.refresh()
    return tab


def map_server(app):
    """The Map drives button: show the selected server's shares."""
    host = app.current()
    tab = open_drives(app)
    if host:
        tab.show_server(host.get("name") or host["address"], host["address"])
    return tab


use_prototype_folders()
