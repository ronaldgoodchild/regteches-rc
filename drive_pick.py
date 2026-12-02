"""Small Map and Disconnect windows for the desktop shortcut's right-click menu.

show(engine, "map" | "disconnect") lists the drives without opening the whole app;
`engine` is the module that does the work. install_menu() adds the two right-click
items to one shortcut (this user only), remove_menu() takes them away.
"""
import ctypes
import os
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk

NIGHT, PANEL, TEXT, MUTED, BLUE = "#0d1422", "#172238", "#e8eef7", "#93a4c0", "#3385ff"
MENU_ROOT = r"Software\Classes\lnkfile\shell"
VERBS = (("map", "Map a drive…"), ("disconnect", "Disconnect a drive…"))


def mappable(engine):
    """(rows, mappings) for everything saved that isn't connected yet. A row is a dict."""
    mappings = engine.get_current_mappings()
    if mappings is None:
        raise OSError("Could not read the current drive mappings.")
    connected = {engine._remote_key(m["remote"]) for m in mappings if m.get("status", "").upper() == "OK"}
    rows = []
    for name, info in engine.load_servers().items():
        for share in info["shares"]:
            path, label = share if isinstance(share, tuple) else (share, share)
            if engine._remote_key(fr"\\{info['ip']}\{path}") not in connected:
                rows.append({"kind": "share", "group": f"{name}   ({info['ip']})", "label": label,
                             "ip": info["ip"], "path": path})
    mounted = {entry.get("name") for entry in engine.load_mounts().values() if engine.mount_alive(entry)}
    for name, config in engine.load_remotes().items():
        if name not in mounted:
            rows.append({"kind": "remote", "group": "FTP / SFTP", "label": name, "name": name})
    return rows, mappings


def connected(engine):
    """(rows, mappings) for every mapped drive."""
    mappings = engine.get_current_mappings()
    if mappings is None:
        raise OSError("Could not read the current drive mappings.")
    names = engine.friendly_names(engine.load_servers())
    rows = []
    for m in mappings:
        name = m.get("name") or names.get(engine._remote_key(m["remote"]), "")
        rows.append({"letter": m["letter"], "name": name, "remote": m["remote"],
                     "state": "Connected" if m.get("status", "").upper() == "OK" else m.get("status") or "?"})
    return rows, mappings


def map_rows(engine, rows, wanted):
    """Map the picked rows. A chosen letter goes to the first one. Returns (ok, lines)."""
    vault = engine.load_vault()
    wanted = [wanted] + [engine.AUTO_LETTER] * (len(rows) - 1)
    lines, good = [], 0
    shares = [(r["ip"], r["path"], letter) for r, letter in zip(rows, wanted) if r["kind"] == "share"]
    if shares:
        for result in engine.map_selected_shares(shares, vault, engine.write_history):
            ok = result["state"] in engine.SUCCESS_STATES
            good += ok
            lines.append(f"✅ {result['letter']}  {result['share']}" if ok
                         else f"❌ {result['share']}: {result['reason']}")
        mappings = engine.get_current_mappings()
        if mappings:
            engine.apply_labels(mappings, engine.friendly_names(engine.load_servers()))
    for row, letter in zip(rows, wanted):
        if row["kind"] == "remote":
            ok, message, _ = engine.connect_saved(row["name"], vault,
                                                  None if letter == engine.AUTO_LETTER else letter)
            engine.write_history(("✅ " if ok else "❌ ") + f"{row['name']}: {message}")
            good += ok
            lines.append(f"✅ {message}" if ok else f"❌ {row['name']}: {message}")
    engine.notify_explorer()
    return good == len(rows), lines


def unmap_letters(engine, letters, force=False):
    """Returns ([(letter, ok, message)])."""
    results = []
    for letter in letters:
        ok, message = engine.unmap_drive(letter, force=force)
        engine.write_history(("✅ " if ok else "❌ ") + message)
        results.append((letter, ok, message))
    engine.notify_explorer()
    return results


class Picker:
    def __init__(self, window, engine, mode, app_command=None):
        self.window, self.engine, self.mode, self.app_command = window, engine, mode, app_command
        self.rows, self.busy, self.jobs = {}, False, queue.Queue()
        mapping = mode == "map"
        window.title("REGTeches · " + ("Map a drive" if mapping else "Disconnect a drive"))
        window.configure(bg=NIGHT)
        scale = window.winfo_fpixels("1i") / 96
        window.geometry(f"{int(620 * scale)}x{int(440 * scale)}")
        window.minsize(int(520 * scale), int(320 * scale))
        style = ttk.Style(window)
        style.theme_use("clam")
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                        rowheight=int(26 * scale), borderwidth=0)
        style.configure("Treeview.Heading", background=NIGHT, foreground=MUTED, relief="flat")
        style.map("Treeview", background=[("selected", BLUE)], foreground=[("selected", "#ffffff")])
        style.configure("Vertical.TScrollbar", background=PANEL, troughcolor=NIGHT, bordercolor=NIGHT,
                        arrowcolor=TEXT, lightcolor=PANEL, darkcolor=PANEL)
        style.map("Vertical.TScrollbar", background=[("active", "#243456")])
        style.configure("TButton", background=PANEL, foreground=TEXT, borderwidth=0, padding=(12, 6))
        style.map("TButton", background=[("disabled", PANEL), ("active", "#243456")],
                  foreground=[("disabled", MUTED)])
        style.configure("Go.TButton", background=BLUE, foreground="#ffffff")
        style.map("Go.TButton", background=[("disabled", PANEL), ("active", "#1f6fe0")],
                  foreground=[("disabled", MUTED)])
        style.configure("TCombobox", fieldbackground=PANEL, background=PANEL, foreground=TEXT, arrowcolor=TEXT)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", TEXT)])

        tk.Label(window, text="➕ Map a drive" if mapping else "⏏ Disconnect a drive", bg=NIGHT, fg=TEXT,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", padx=14, pady=(12, 0))
        tk.Label(window, text="Double-click one, or pick several with Ctrl or Shift.", bg=NIGHT, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", padx=14, pady=(0, 8))

        bar = tk.Frame(window, bg=NIGHT)
        bar.pack(side="bottom", fill="x", padx=14, pady=(8, 12))
        self.go = ttk.Button(bar, text="Map" if mapping else "Disconnect", style="Go.TButton", command=self.act)
        self.go.pack(side="right")
        ttk.Button(bar, text="Close", command=self.close).pack(side="right", padx=(0, 8))
        self.refresh_button = ttk.Button(bar, text="⟳ Refresh", command=self.load)
        self.refresh_button.pack(side="left")
        if app_command:
            ttk.Button(bar, text="Open the app", command=self.open_app).pack(side="left", padx=(8, 0))
        self.letter = tk.StringVar()
        if mapping:
            self.letter.set(engine.AUTO_LETTER)
            tk.Label(bar, text="Letter:", bg=NIGHT, fg=MUTED).pack(side="left", padx=(16, 4))
            self.letters = ttk.Combobox(bar, textvariable=self.letter, state="readonly", width=6)
            self.letters.pack(side="left")
        self.message = tk.StringVar()
        label = tk.Label(window, textvariable=self.message, bg=NIGHT, fg=TEXT, anchor="w", justify="left",
                         font=("Segoe UI", 9, "bold"))
        label.pack(side="bottom", fill="x", padx=14, pady=(6, 0))
        label.bind("<Configure>", lambda e: label.configure(wraplength=e.width))

        wrap = tk.Frame(window, bg=NIGHT)
        wrap.pack(fill="both", expand=True, padx=14)
        columns = ("detail",) if mapping else ("name", "remote", "state")
        self.tree = ttk.Treeview(wrap, columns=columns, selectmode="extended")
        if mapping:
            heads = (("#0", "Server / share", 360), ("detail", "Type", 120))
        else:
            heads = (("#0", "Drive", 60), ("name", "Name", 150), ("remote", "Goes to", 240), ("state", "State", 110))
        for key, text, width in heads:
            self.tree.heading(key, text=text, anchor="w")
            self.tree.column(key, width=int(width * scale), anchor="w", stretch=key in ("#0", "remote") if mapping
                             else key == "remote")
        scroll = ttk.Scrollbar(wrap, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", self.double)
        self.tree.bind("<Return>", lambda e: self.act())
        window.bind("<Escape>", lambda e: self.close())
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.poll()
        self.load()

    # background work, one job at a time; results come back through a queue
    def run(self, text, work, done):
        if self.busy:
            return
        self.busy = True
        self.message.set(text)
        self.go.state(["disabled"])
        self.refresh_button.state(["disabled"])

        def thread():
            try:
                self.jobs.put((done, work(), None))
            except Exception as e:  # shown to the user, never swallowed
                self.jobs.put((done, None, e))

        threading.Thread(target=thread, daemon=True).start()

    def poll(self):
        try:
            done, result, error = self.jobs.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.go.state(["!disabled"])
            self.refresh_button.state(["!disabled"])
            if error:
                self.message.set(f"❌ {error}")
            else:
                done(result)
        self.timer = self.window.after(100, self.poll)

    def load(self, then=""):
        read = mappable if self.mode == "map" else connected

        def done(result):
            rows, mappings = result
            self.tree.delete(*self.tree.get_children())
            self.rows = {}
            if self.mode == "map":
                used = self.engine.used_drive_letters(mappings)
                free = [x for x in self.engine.DRIVE_LETTERS_AVAILABLE if x not in used]
                self.letters.configure(values=[self.engine.AUTO_LETTER] + free)
                if self.letter.get() not in free:
                    self.letter.set(self.engine.AUTO_LETTER)
                groups = {}
                for n, row in enumerate(rows):
                    group = groups.get(row["group"])
                    if group is None:
                        group = groups[row["group"]] = self.tree.insert("", "end", text=row["group"], open=True)
                    iid = self.tree.insert(group, "end", iid=f"r{n}", text=f"  {row['label']}",
                                           values=("Network share" if row["kind"] == "share" else "FTP / SFTP",))
                    self.rows[iid] = row
                empty = "Every saved drive is already connected." if not rows else f"{len(rows)} drive(s) to choose from."
            else:
                for row in rows:
                    iid = self.tree.insert("", "end", iid=row["letter"], text=row["letter"],
                                           values=(row["name"], row["remote"], row["state"]))
                    self.rows[iid] = row
                empty = "No drives are mapped." if not rows else f"{len(rows)} drive(s) mapped."
            self.message.set(then or empty)

        self.run("Reading the drives…", lambda: read(self.engine), done)

    def picked(self):
        """Selected rows; selecting a server heading means all of its shares."""
        keys = []
        for iid in self.tree.selection():
            keys += [k for k in (self.tree.get_children(iid) or (iid,)) if k in self.rows and k not in keys]
        return [self.rows[k] for k in keys]

    def double(self, event):
        if self.tree.identify_row(event.y) in self.rows:
            self.act()
            return "break"
        return None

    def act(self):
        rows = self.picked()
        if self.busy:
            return
        if not rows:
            self.message.set("⚠ Pick a drive first.")
            return
        if self.mode == "map":
            wanted = self.letter.get()
            self.run(f"Mapping {len(rows)} drive(s)…", lambda: map_rows(self.engine, rows, wanted),
                     lambda result: self.load("\n".join(result[1])))
            return
        letters = [r["letter"] for r in rows]
        if not messagebox.askyesno("Disconnect", f"Disconnect {', '.join(letters)}?\n"
                                   "Open files on the drive(s) will be closed.", parent=self.window):
            return
        self.disconnect(letters, False)

    def disconnect(self, letters, force):
        def done(results):
            waiting = [x for x, ok, msg in results if not ok and self.engine.UPLOADING in msg]
            if waiting and not force and messagebox.askyesno(
                    "Files are still uploading",
                    f"Files on {', '.join(waiting)} are still being sent to the server.\n\nDisconnect anyway? "
                    "Unsent files stay on this PC and go the next time that server is mounted.",
                    icon="warning", default="no", parent=self.window):
                self.disconnect(waiting, True)
                return
            self.load("\n".join(("✅ " if ok else "❌ ") + msg for _, ok, msg in results))

        self.run("Disconnecting…", lambda: unmap_letters(self.engine, letters, force), done)

    def open_app(self):
        try:
            subprocess.Popen(self.app_command, close_fds=True)
        except OSError as e:
            self.message.set(f"❌ Could not open the app: {e}")
            return
        self.close()

    def close(self):
        if self.busy and not messagebox.askyesno(
                "Still working", "A drive is still being changed. Close anyway?", default="no", parent=self.window):
            return
        self.window.after_cancel(self.timer)
        self.window.destroy()


def show(engine, mode, icon=None, app_command=None):
    """Open the Map or Disconnect window and wait until it is closed."""
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    window = tk.Tk()
    if icon and os.path.isfile(icon):
        window.iconbitmap(default=str(icon))
    Picker(window, engine, mode, app_command)
    window.lift()
    window.focus_force()
    window.mainloop()


# ── The shortcut's right-click items ─────────────────────────────────────────

def _key(shortcut, mode):
    return rf"{MENU_ROOT}\REGTeches.{os.path.splitext(shortcut)[0].replace(' ', '')}.{mode}"


def install_menu(shortcut, commands, icon=None):
    """Add "Map a drive…" and "Disconnect a drive…" to the shortcut named `shortcut`
    (a file name such as "My App.lnk"). commands: {"map": [...], "disconnect": [...]}."""
    import winreg
    for mode, label in VERBS:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _key(shortcut, mode)) as key:
            winreg.SetValueEx(key, "MUIVerb", 0, winreg.REG_SZ, label)
            winreg.SetValueEx(key, "AppliesTo", 0, winreg.REG_SZ, f'System.FileName:="{shortcut}"')
            if icon:
                winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, str(icon))
            winreg.SetValue(key, "command", winreg.REG_SZ,
                            subprocess.list2cmdline([str(part) for part in commands[mode]]))


def remove_menu(shortcut):
    import winreg
    for mode, _ in VERBS:
        for path in (_key(shortcut, mode) + r"\command", _key(shortcut, mode)):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
            except FileNotFoundError:
                pass
