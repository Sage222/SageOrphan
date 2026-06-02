"""
Orphaned App Cleaner
────────────────────
Scans Windows registry for installed apps, checks if their install paths
still exist, and lets you selectively remove the dead registry entries.

Run as Administrator for full HKLM access.
  python orphaned-app-cleaner.py
"""

import os
import re
import sys
import winreg
import tkinter as tk
from tkinter import ttk, messagebox, font as tkfont
from datetime import datetime
from pathlib import Path

# ── Colours (dark theme) ────────────────────────────────────────────────────
C = {
    "bg":           "#17161400",  # will be replaced below
    "BG":           "#171614",
    "SURFACE":      "#1c1b19",
    "SURFACE2":     "#222120",
    "BORDER":       "#393836",
    "TEXT":         "#cdccc8",
    "MUTED":        "#797876",
    "FAINT":        "#5a5957",
    "ACCENT":       "#4f98a3",
    "ACCENT_DARK":  "#01696f",
    "DANGER":       "#d163a7",
    "DANGER_BG":    "#2a1e28",
    "SUCCESS":      "#6daa45",
    "SUCCESS_BG":   "#1e2a1a",
    "WARN":         "#fdab43",
    "ROW_ALT":      "#1f1e1c",
}

# ── Registry helpers ─────────────────────────────────────────────────────────
REG_HIVES = [
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",          "HKLM"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall","HKLM (32-bit)"),
    (winreg.HKEY_CURRENT_USER,  r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",          "HKCU"),
]

def _qval(key, name):
    try:
        return winreg.QueryValueEx(key, name)[0] or ""
    except OSError:
        return ""

def _path_from_uninstall(uninstall_str):
    """Try to extract a directory path from an UninstallString."""
    if not uninstall_str:
        return ""
    # Quoted exe: "C:\...\uninstall.exe"
    m = re.search(r'"([^"]+\.exe)"', uninstall_str, re.IGNORECASE)
    if m:
        return str(Path(m.group(1)).parent)
    # Bare exe path
    m = re.search(r'([A-Za-z]:\\[^\s,;"\']+\.exe)', uninstall_str, re.IGNORECASE)
    if m:
        return str(Path(m.group(1)).parent)
    # Bare directory
    m = re.search(r'([A-Za-z]:\\[^\s,;"\']+)', uninstall_str)
    if m:
        p = m.group(1).rstrip("\\")
        if not p.lower().endswith(".exe"):
            return p
    return ""

def scan_registry():
    """Return list of dicts for every named uninstall entry."""
    seen = set()
    apps = []
    for hive, path, hive_label in REG_HIVES:
        try:
            root = winreg.OpenKey(hive, path, 0, winreg.KEY_READ)
        except OSError:
            continue
        i = 0
        while True:
            try:
                subkey_name = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                sub = winreg.OpenKey(root, subkey_name, 0, winreg.KEY_READ)
            except OSError:
                continue
            display_name = _qval(sub, "DisplayName").strip()
            if not display_name:
                winreg.CloseKey(sub)
                continue

            install_loc   = _qval(sub, "InstallLocation").strip().rstrip("\\")
            uninstall_str = _qval(sub, "UninstallString").strip()
            version       = _qval(sub, "DisplayVersion").strip()
            publisher     = _qval(sub, "Publisher").strip()
            winreg.CloseKey(sub)

            # Determine path to check
            if install_loc:
                check_path = install_loc
            else:
                check_path = _path_from_uninstall(uninstall_str)

            # Determine status
            if check_path:
                exists = os.path.exists(check_path)
                status = "OK" if exists else "ORPHANED"
            else:
                check_path = "(no path recorded)"
                status = "UNKNOWN"

            # Deduplicate: same name + same path
            dedup_key = (display_name.lower(), check_path.lower())
            if dedup_key in seen:
                continue
            seen.add(dedup_key)

            apps.append({
                "name":       display_name,
                "version":    version,
                "publisher":  publisher,
                "path":       check_path,
                "status":     status,
                "hive":       hive_label,
                "hive_const": hive,
                "reg_path":   path,
                "subkey":     subkey_name,
                "selected":   status == "ORPHANED",
            })

    return sorted(apps, key=lambda a: a["name"].lower())


def remove_entry(app):
    """Delete the registry key for this app. Returns (success, error_msg)."""
    try:
        key = winreg.OpenKey(app["hive_const"], app["reg_path"], 0,
                             winreg.KEY_ALL_ACCESS)
        winreg.DeleteKey(key, app["subkey"])
        winreg.CloseKey(key)
        return True, ""
    except Exception as e:
        return False, str(e)


# ── GUI ──────────────────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Orphaned App Cleaner")
        self.geometry("1120x780")
        self.minsize(860, 580)
        self.configure(bg=C["BG"])
        self._apps = []
        self._vars = {}        # item_id -> BooleanVar (checkbox)
        self._after_id = None  # for filter debounce

        self._setup_styles()
        self._build_ui()
        self.after(100, self._do_scan)

    # ── Style setup ──────────────────────────────────────────────────────────
    def _setup_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        style.configure(".",
            background=C["BG"], foreground=C["TEXT"],
            troughcolor=C["SURFACE2"], fieldbackground=C["SURFACE2"],
            selectbackground=C["ACCENT_DARK"], selectforeground="white",
            font=("Segoe UI", 9))

        style.configure("Treeview",
            background=C["SURFACE"], foreground=C["TEXT"],
            fieldbackground=C["SURFACE"], rowheight=26,
            borderwidth=0, relief="flat")
        style.configure("Treeview.Heading",
            background=C["SURFACE2"], foreground=C["MUTED"],
            relief="flat", borderwidth=0, font=("Segoe UI", 8, "bold"))
        style.map("Treeview",
            background=[("selected", C["ACCENT_DARK"])],
            foreground=[("selected", "white")])
        style.map("Treeview.Heading",
            background=[("active", C["BORDER"])])

        style.configure("Vertical.TScrollbar",
            background=C["SURFACE2"], troughcolor=C["BG"],
            arrowcolor=C["MUTED"], borderwidth=0)

        style.configure("TEntry",
            fieldbackground=C["SURFACE2"], foreground=C["TEXT"],
            insertcolor=C["TEXT"], relief="flat", borderwidth=1)

        style.configure("TCheckbutton",
            background=C["SURFACE"], foreground=C["MUTED"])
        style.map("TCheckbutton",
            background=[("active", C["SURFACE2"])],
            foreground=[("active", C["TEXT"])])

    # ── UI construction ───────────────────────────────────────────────────────
    def _build_ui(self):
        # Header
        hdr = tk.Frame(self, bg=C["SURFACE"], height=64)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)

        tk.Label(hdr, text="🧹  Orphaned App Cleaner",
                 bg=C["SURFACE"], fg=C["ACCENT"],
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=16, pady=(10,0))
        tk.Label(hdr, text="Finds installed app registry entries whose folders no longer exist — safe to remove.",
                 bg=C["SURFACE"], fg=C["MUTED"],
                 font=("Segoe UI", 8)).pack(anchor="w", padx=16)

        # Divider
        tk.Frame(self, bg=C["BORDER"], height=1).pack(fill="x")

        # Toolbar
        toolbar = tk.Frame(self, bg=C["SURFACE2"], height=44)
        toolbar.pack(fill="x")
        toolbar.pack_propagate(False)

        tk.Label(toolbar, text="Filter:", bg=C["SURFACE2"], fg=C["MUTED"],
                 font=("Segoe UI", 9)).pack(side="left", padx=(14,4), pady=10)

        self._filter_var = tk.StringVar()
        self._filter_var.trace_add("write", self._on_filter_change)
        filter_entry = tk.Entry(toolbar, textvariable=self._filter_var,
                                bg=C["SURFACE"], fg=C["TEXT"],
                                insertbackground=C["TEXT"],
                                relief="flat", bd=4, width=22,
                                font=("Segoe UI", 9))
        filter_entry.pack(side="left", pady=10)

        self._show_all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(toolbar, text="Show all apps (including OK)",
                        variable=self._show_all_var,
                        command=self._refresh_list).pack(side="left", padx=14)

        for text, cmd in [
            ("Select All Orphaned", self._select_all_orphaned),
            ("Deselect All",        self._deselect_all),
            ("⟳  Rescan",           self._do_scan),
        ]:
            fg = C["ACCENT"] if "Rescan" in text else C["TEXT"]
            btn = tk.Button(toolbar, text=text, command=cmd,
                            bg=C["SURFACE"], fg=fg,
                            activebackground=C["BORDER"], activeforeground=fg,
                            relief="flat", bd=0, padx=12, pady=6,
                            font=("Segoe UI", 9), cursor="hand2")
            btn.pack(side="left", padx=4)

        # Stat bar
        self._stat_var = tk.StringVar(value="  Scanning…")
        stat_bar = tk.Frame(self, bg=C["BG"], height=28)
        stat_bar.pack(fill="x")
        stat_bar.pack_propagate(False)
        tk.Label(stat_bar, textvariable=self._stat_var,
                 bg=C["BG"], fg=C["MUTED"],
                 font=("Segoe UI", 8)).pack(side="left", padx=10, pady=4)

        # Treeview frame
        tree_frame = tk.Frame(self, bg=C["BG"])
        tree_frame.pack(fill="both", expand=True, padx=8, pady=(0,4))

        cols = ("selected", "name", "status", "version", "publisher", "path")
        self._tree = ttk.Treeview(tree_frame, columns=cols, show="headings",
                                   selectmode="extended")
        self._tree.heading("selected",  text="")
        self._tree.heading("name",      text="Application Name",
                           command=lambda: self._sort_by("name"))
        self._tree.heading("status",    text="Status",
                           command=lambda: self._sort_by("status"))
        self._tree.heading("version",   text="Version")
        self._tree.heading("publisher", text="Publisher",
                           command=lambda: self._sort_by("publisher"))
        self._tree.heading("path",      text="Install Path")

        self._tree.column("selected",  width=36,  minwidth=36,  stretch=False, anchor="center")
        self._tree.column("name",      width=260, minwidth=120, stretch=True)
        self._tree.column("status",    width=90,  minwidth=80,  stretch=False, anchor="center")
        self._tree.column("version",   width=90,  minwidth=60,  stretch=False)
        self._tree.column("publisher", width=160, minwidth=80,  stretch=True)
        self._tree.column("path",      width=360, minwidth=100, stretch=True)

        # Tags for row colours
        self._tree.tag_configure("orphaned", background=C["DANGER_BG"],  foreground=C["DANGER"])
        self._tree.tag_configure("ok",       background=C["SUCCESS_BG"], foreground=C["SUCCESS"])
        self._tree.tag_configure("unknown",  background=C["SURFACE"],    foreground=C["MUTED"])
        self._tree.tag_configure("alt",      background=C["ROW_ALT"])

        vsb = ttk.Scrollbar(tree_frame, orient="vertical",   command=self._tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        # Click row to toggle checkbox
        self._tree.bind("<Button-1>",        self._on_tree_click)
        self._tree.bind("<space>",           self._on_space_key)
        self._tree.bind("<Double-Button-1>", self._on_tree_click)

        # ── Bottom panel ──
        tk.Frame(self, bg=C["BORDER"], height=1).pack(fill="x")
        bottom = tk.Frame(self, bg=C["SURFACE2"])
        bottom.pack(fill="x", side="bottom")

        log_frame = tk.Frame(bottom, bg=C["SURFACE2"])
        log_frame.pack(side="left", fill="both", expand=True, padx=(10,4), pady=8)

        tk.Label(log_frame, text="Output Log", bg=C["SURFACE2"], fg=C["ACCENT"],
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")

        log_text_frame = tk.Frame(log_frame, bg=C["BORDER"], bd=1)
        log_text_frame.pack(fill="both", expand=True)

        self._log = tk.Text(log_text_frame, height=7,
                            bg=C["SURFACE"], fg=C["TEXT"],
                            font=("Consolas", 8), relief="flat", bd=6,
                            insertbackground=C["TEXT"], state="disabled",
                            wrap="none")
        log_sb = ttk.Scrollbar(log_text_frame, command=self._log.yview)
        self._log.configure(yscrollcommand=log_sb.set)
        self._log.pack(side="left", fill="both", expand=True)
        log_sb.pack(side="right", fill="y")

        # Colour tags for log
        self._log.tag_configure("ok",      foreground=C["SUCCESS"])
        self._log.tag_configure("fail",    foreground=C["DANGER"])
        self._log.tag_configure("warn",    foreground=C["WARN"])
        self._log.tag_configure("heading", foreground=C["ACCENT"], font=("Consolas", 8, "bold"))
        self._log.tag_configure("muted",   foreground=C["MUTED"])

        # Action buttons
        btn_frame = tk.Frame(bottom, bg=C["SURFACE2"])
        btn_frame.pack(side="right", padx=10, pady=10, anchor="n")

        remove_btn = tk.Button(btn_frame,
            text="Remove Selected\nRegistry Entries",
            command=self._do_remove,
            bg="#7d1e5e", fg="white",
            activebackground="#a12c7b", activeforeground="white",
            relief="flat", bd=0, padx=14, pady=10,
            font=("Segoe UI", 9, "bold"), cursor="hand2", width=20)
        remove_btn.pack(pady=(0,6))

        export_btn = tk.Button(btn_frame,
            text="Export Log to Desktop",
            command=self._export_log,
            bg=C["SURFACE"], fg=C["TEXT"],
            activebackground=C["BORDER"], activeforeground=C["TEXT"],
            relief="flat", bd=0, padx=14, pady=8,
            font=("Segoe UI", 9), cursor="hand2", width=20)
        export_btn.pack()

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _log_write(self, msg, tag=""):
        ts = datetime.now().strftime("%H:%M:%S")
        self._log.configure(state="normal")
        self._log.insert("end", f"[{ts}] {msg}\n", tag)
        self._log.see("end")
        self._log.configure(state="disabled")

    def _checkbox_char(self, checked):
        return "☑" if checked else "☐"

    def _on_filter_change(self, *_):
        if self._after_id:
            self.after_cancel(self._after_id)
        self._after_id = self.after(180, self._refresh_list)

    def _sort_by(self, col):
        self._apps.sort(key=lambda a: (a[col] or "").lower())
        self._refresh_list()

    # ── Scan ─────────────────────────────────────────────────────────────────
    def _do_scan(self):
        self._stat_var.set("  Scanning registry — please wait…")
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        self._log.configure(state="disabled")
        self._log_write("Starting registry scan…", "heading")
        self.update()

        self._apps = scan_registry()
        orphaned = [a for a in self._apps if a["status"] == "ORPHANED"]
        total    = len(self._apps)

        self._log_write(
            f"Scan complete — {total} total entries, {len(orphaned)} orphaned.",
            "heading")

        if orphaned:
            self._log_write("── Orphaned entries found ──", "warn")
            for a in orphaned:
                self._log_write(f"  ✗  {a['name']}  →  {a['path']}", "fail")
        else:
            self._log_write("No orphaned entries found. Registry looks clean! ✓", "ok")

        self._refresh_list()

    # ── List population ───────────────────────────────────────────────────────
    def _refresh_list(self):
        self._tree.delete(*self._tree.get_children())
        self._vars.clear()

        filter_text = self._filter_var.get().strip().lower()
        show_all    = self._show_all_var.get()

        shown = orphan_shown = 0
        for idx, app in enumerate(self._apps):
            if not show_all and app["status"] != "ORPHANED":
                continue
            if filter_text and filter_text not in app["name"].lower() \
                           and filter_text not in app["path"].lower() \
                           and filter_text not in (app["publisher"] or "").lower():
                continue

            tag = {"ORPHANED": "orphaned", "OK": "ok"}.get(app["status"], "unknown")
            check = self._checkbox_char(app["selected"])
            iid = self._tree.insert("", "end",
                values=(
                    check,
                    app["name"],
                    app["status"],
                    app["version"] or "—",
                    app["publisher"] or "—",
                    app["path"],
                ),
                tags=(tag,))
            # store index into _apps for toggle
            self._tree.item(iid, tags=(tag,))
            self._vars[iid] = idx  # map tree item → _apps index

            shown += 1
            if app["status"] == "ORPHANED":
                orphan_shown += 1

        total    = len(self._apps)
        orphaned = sum(1 for a in self._apps if a["status"] == "ORPHANED")
        self._stat_var.set(
            f"  Total: {total}   |   🔴 Orphaned: {orphaned}   |   Showing: {shown}")

    # ── Click to toggle checkbox ──────────────────────────────────────────────
    def _toggle_item(self, iid):
        if iid not in self._vars:
            return
        idx = self._vars[iid]
        app = self._apps[idx]
        app["selected"] = not app["selected"]
        check = self._checkbox_char(app["selected"])
        vals = list(self._tree.item(iid, "values"))
        vals[0] = check
        self._tree.item(iid, values=vals)

    def _on_tree_click(self, event):
        region = self._tree.identify("region", event.x, event.y)
        if region == "cell":
            iid = self._tree.identify_row(event.y)
            if iid:
                self._toggle_item(iid)

    def _on_space_key(self, event):
        for iid in self._tree.selection():
            self._toggle_item(iid)

    # ── Bulk select ───────────────────────────────────────────────────────────
    def _select_all_orphaned(self):
        for app in self._apps:
            if app["status"] == "ORPHANED":
                app["selected"] = True
        self._refresh_list()

    def _deselect_all(self):
        for app in self._apps:
            app["selected"] = False
        self._refresh_list()

    # ── Remove ────────────────────────────────────────────────────────────────
    def _do_remove(self):
        to_remove = [a for a in self._apps if a["selected"]]
        if not to_remove:
            messagebox.showinfo("Nothing Selected",
                "Tick the checkboxes next to the entries you want to remove.")
            return

        names_list = "\n".join(f"  • {a['name']}" for a in to_remove)
        confirm = messagebox.askyesno(
            "Confirm Removal",
            f"Remove {len(to_remove)} registry entry/entries?\n\n{names_list}\n\n"
            "This cannot be undone. Proceed?",
            icon="warning")
        if not confirm:
            self._log_write("Removal cancelled by user.", "muted")
            return

        self._log_write(f"── Removing {len(to_remove)} entries ──", "heading")
        ok_count = fail_count = 0
        for app in to_remove:
            success, err = remove_entry(app)
            if success:
                self._log_write(f"  ✓  Removed: {app['name']}", "ok")
                ok_count += 1
            else:
                self._log_write(f"  ✗  Failed: {app['name']}  ({err})", "fail")
                fail_count += 1

        self._log_write(
            f"Done — {ok_count} removed, {fail_count} failed.", "heading")
        if fail_count:
            self._log_write(
                "  Tip: HKLM entries need Administrator privileges. "
                "Right-click Python / this script → Run as Administrator.", "warn")

        self._do_scan()

    # ── Export log ────────────────────────────────────────────────────────────
    def _export_log(self):
        desktop = Path.home() / "Desktop"
        fname = desktop / f"orphaned-apps-{datetime.now():%Y%m%d-%H%M%S}.txt"
        content = self._log.get("1.0", "end")
        fname.write_text(content, encoding="utf-8")
        self._log_write(f"Log exported → {fname}", "ok")


if __name__ == "__main__":
    app = App()
    app.mainloop()
