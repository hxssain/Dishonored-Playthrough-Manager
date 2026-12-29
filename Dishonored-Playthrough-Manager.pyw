import ctypes
import datetime
import json
import os
import re
import shutil
import subprocess
import tkinter as tk
import winreg
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
CREATE_NO_WINDOW = 0x08000000
COMMON_EXE_PATHS = [
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\Dishonored\Binaries\Win32\Dishonored.exe"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\Dishonored RHCP\Binaries\Win32\Dishonored.exe"),
    Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Dishonored - Definitive Edition\Binaries\Win32\Dishonored.exe"),
    Path(r"C:\GOG Games\Dishonored - Definitive Edition\Binaries\Win32\Dishonored.exe"),
    Path(r"C:\Program Files\Epic Games\Dishonored\Binaries\Win32\Dishonored.exe"),
]


def _steam_library_paths() -> list[Path]:
    libs: list[Path] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam_root = Path(winreg.QueryValueEx(key, "SteamPath")[0])
            libs.append(steam_root)
            vdf = steam_root / "steamapps" / "libraryfolders.vdf"
            if vdf.exists():
                text = vdf.read_text(encoding="utf-8", errors="ignore")
                for match in re.findall(r'"path"\s+"([^"]+)"', text):
                    libs.append(Path(match.replace("\\\\", "\\")))
    except OSError:
        pass
    return libs


def find_default_exe() -> str:
    candidates = list(COMMON_EXE_PATHS)
    for lib in _steam_library_paths():
        for folder in ("Dishonored", "Dishonored RHCP"):
            candidates.append(
                lib / "steamapps" / "common" / folder / "Binaries" / "Win32" / "Dishonored.exe"
            )

    for path in candidates:
        if path.exists():
            return str(path)
    return ""
RESERVED_NAMES = {"_backups", "config.json"}


def get_documents_dir() -> Path:
    """Query Windows directly for the real Documents path (handles OneDrive/custom drives)."""
    buf = ctypes.create_unicode_buffer(260)
    # CSIDL_PERSONAL = 5
    if ctypes.windll.shell32.SHGetFolderPathW(0, 5, 0, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return Path.home() / "Documents"


GAME_DIR = get_documents_dir() / "My Games" / "Dishonored" / "DishonoredGame"
SAVE_DATA_DIR = GAME_DIR / "SaveData"
PROFILES_DIR = GAME_DIR / "PlaythroughProfiles"
BACKUPS_DIR = PROFILES_DIR / "_backups"
CONFIG_FILE = PROFILES_DIR / "config.json"
DARK_THEME = {
    "bg": "#181a1f",
    "surface": "#22252c",
    "surface_alt": "#2b303a",
    "fg": "#e6e8ec",
    "muted": "#9aa0ab",
    "select_bg": "#364152",
    "select_fg": "#ffffff",
    "border": "#323742",
}


def system_prefers_dark() -> bool:
    """Read Windows 10/11 AppsUseLightTheme registry key (0 = dark, 1 = light)."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return value == 0
    except OSError:
        return True


def set_windows_titlebar_theme(window: tk.Misc, dark: bool) -> None:
    """Enable/disable Windows 10/11 native dark title bar via DWM."""
    try:
        window.update_idletasks()
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()

        value = ctypes.c_int(1 if dark else 0)
        # 20 = Windows 10 20H1+ & Windows 11; 19 = older Windows 10 builds
        for attr in (20, 19):
            res = dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_int(attr),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if res == 0:
                break

        # Force immediate title bar repaint when toggling live
        WM_NCACTIVATE = 0x0086
        user32.SendMessageW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_size_t,
            ctypes.c_ssize_t,
        ]
        user32.SendMessageW(hwnd, WM_NCACTIVATE, 0, 0)
        user32.SendMessageW(hwnd, WM_NCACTIVATE, 1, 0)
    except Exception:
        pass


def restyle_tk_widgets(widget: tk.Misc, dark: bool) -> None:
    """Recursively update background/foreground colors on classic tk widgets."""
    bg = DARK_THEME["bg"] if dark else "SystemButtonFace"
    surface = DARK_THEME["surface"] if dark else "SystemWindow"
    fg = DARK_THEME["fg"] if dark else "SystemWindowText"
    sel_bg = DARK_THEME["select_bg"] if dark else "SystemHighlight"
    sel_fg = DARK_THEME["select_fg"] if dark else "SystemHighlightText"

    if not isinstance(widget, ttk.Widget):
        if isinstance(widget, (tk.Tk, tk.Toplevel, tk.Frame)):
            widget.configure(bg=bg)
        elif isinstance(widget, tk.Label):
            widget.configure(bg=bg, fg=fg)
        elif isinstance(widget, tk.Listbox):
            widget.configure(
                bg=surface, fg=fg, selectbackground=sel_bg, selectforeground=sel_fg
            )
        elif isinstance(widget, (tk.Entry, tk.Text)):
            widget.configure(
                bg=surface,
                fg=fg,
                insertbackground=fg,
                selectbackground=sel_bg,
                selectforeground=sel_fg,
            )
        elif isinstance(widget, tk.Button):
            widget.configure(bg=surface if dark else bg, fg=fg)

    for child in widget.winfo_children():
        restyle_tk_widgets(child, dark)

def is_junction(path: Path) -> bool:
    attrs = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    return attrs != -1 and bool(attrs & FILE_ATTRIBUTE_REPARSE_POINT)


def is_game_running() -> bool:
    res = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Dishonored.exe", "/NH"],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    return "dishonored.exe" in res.stdout.lower()


def create_junction(link: Path, target: Path) -> None:
    res = subprocess.run(
        f'mklink /J "{link}" "{target}"',
        shell=True,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "mklink failed")


def remove_junction(link: Path) -> None:
    if not is_junction(link):
        raise RuntimeError(
            f"Safety abort: '{link}' is a real folder, not a junction. Refusing to remove."
        )
    os.rmdir(str(link))


def sanitize_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Profile name cannot be empty.")
    if cleaned.lower() in RESERVED_NAMES or cleaned.startswith("_"):
        raise ValueError("That name is reserved. Pick another name.")
    if re.search(r'[<>:"/\\|?*]', cleaned) or cleaned.endswith("."):
        raise ValueError('Name cannot contain <>:"/\\|?* or end with a period.')
    return cleaned


def backup_folder(src: Path, label: str) -> Path:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", label)
    archive_base = BACKUPS_DIR / f"{safe_label}_{stamp}"
    return Path(shutil.make_archive(str(archive_base), "zip", root_dir=str(src)))


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"exe_path": find_default_exe()}


def save_config(cfg: dict) -> None:
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def list_profiles() -> list[Path]:
    if not PROFILES_DIR.exists():
        return []
    return sorted(
        [p for p in PROFILES_DIR.iterdir() if p.is_dir() and not p.name.startswith("_")],
        key=lambda p: p.name.lower(),
    )


def get_active_profile() -> str | None:
    if not is_junction(SAVE_DATA_DIR):
        return None
    try:
        target = Path(os.path.realpath(str(SAVE_DATA_DIR)))
        if target.parent.resolve() == PROFILES_DIR.resolve():
            return target.name
    except OSError:
        pass
    return None


def profile_stats(profile_dir: Path) -> tuple[int, str]:
    sav_files = list(profile_dir.rglob("*.sav"))
    if not sav_files:
        return 0, "Empty (New Game)"
    latest_ts = max(f.stat().st_mtime for f in sav_files)
    latest_str = datetime.datetime.fromtimestamp(latest_ts).strftime("%Y-%m-%d %H:%M")
    return len(sav_files), latest_str


def ensure_initialized() -> str | None:
    """First-run migration: backs up existing SaveData and converts it into a profile junction."""
    GAME_DIR.mkdir(parents=True, exist_ok=True)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)

    if is_junction(SAVE_DATA_DIR):
        return None

    default_profile = PROFILES_DIR / "Main Playthrough"
    idx = 2
    while default_profile.exists():
        default_profile = PROFILES_DIR / f"Main Playthrough {idx}"
        idx += 1

    if SAVE_DATA_DIR.exists():
        if is_game_running():
            raise RuntimeError("Close Dishonored before running first-time setup.")
        backup_path = backup_folder(SAVE_DATA_DIR, "initial_SaveData_backup")
        shutil.move(str(SAVE_DATA_DIR), str(default_profile))
        create_junction(SAVE_DATA_DIR, default_profile)
        return (
            f"Migrated your existing saves to '{default_profile.name}'.\n"
            f"Safety backup saved to:\n{backup_path}"
        )

    default_profile.mkdir(parents=True, exist_ok=True)
    create_junction(SAVE_DATA_DIR, default_profile)
    return f"Created initial empty profile '{default_profile.name}'."


def switch_active_profile(profile_name: str) -> None:
    if is_game_running():
        raise RuntimeError("Close Dishonored before switching playthroughs.")
    target = PROFILES_DIR / profile_name
    if not target.is_dir():
        raise FileNotFoundError(f"Profile '{profile_name}' does not exist.")
    if is_junction(SAVE_DATA_DIR):
        remove_junction(SAVE_DATA_DIR)
    elif SAVE_DATA_DIR.exists():
        raise RuntimeError(
            "SaveData is currently a normal folder rather than a junction. Restart the app to migrate it."
        )
    create_junction(SAVE_DATA_DIR, target)


class ProfileManagerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Dishonored Playthrough Manager")
        self.geometry("680x440")
        self.minsize(600, 380)
        self.cfg = load_config()
        saved_theme = self.cfg.get("theme")
        self.dark_mode = (
            saved_theme == "dark" if saved_theme in ("dark", "light") else system_prefers_dark()
        )
        self.style = ttk.Style(self)
        self._light_theme = self.style.theme_use()

        self._build_ui()
        self.apply_theme()
        self.after_idle(lambda: set_windows_titlebar_theme(self, self.dark_mode))
        self._init_storage()

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}

        header = ttk.Frame(self)
        header.pack(fill="x", padx=12, pady=(12, 4))

        self.active_var = tk.StringVar(value="Active Playthrough: —")
        ttk.Label(header, textvariable=self.active_var, font=("Segoe UI", 11, "bold")).pack(
            side="left"
        )
        self.theme_btn = ttk.Button(header, command=self.toggle_theme)
        self.theme_btn.pack(side="right", padx=(6, 0))
        ttk.Button(header, text="Open Folder", command=self.open_profiles_folder).pack(
            side="right"
        )

        # Profile table
        table_frame = ttk.Frame(self)
        table_frame.pack(fill="both", expand=True, **pad)

        cols = ("status", "name", "saves", "modified")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("status", text="Status")
        self.tree.heading("name", text="Playthrough")
        self.tree.heading("saves", text=".sav Files")
        self.tree.heading("modified", text="Last Saved")

        self.tree.column("status", width=75, anchor="center", stretch=False)
        self.tree.column("name", width=260, anchor="w")
        self.tree.column("saves", width=85, anchor="center", stretch=False)
        self.tree.column("modified", width=155, anchor="center", stretch=False)

        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda _e: self.activate_selected())

        # Action buttons
        btn_row1 = ttk.Frame(self)
        btn_row1.pack(fill="x", padx=12, pady=4)

        ttk.Button(btn_row1, text="Set Active", command=self.activate_selected).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(btn_row1, text="New Playthrough", command=self.new_profile).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(btn_row1, text="Clone", command=self.clone_selected).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(btn_row1, text="Rename", command=self.rename_selected).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(btn_row1, text="Backup (.zip)", command=self.backup_selected).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(btn_row1, text="Delete", command=self.delete_selected).pack(side="left")
        ttk.Button(btn_row1, text="Refresh", command=self.refresh).pack(side="right")

        ttk.Separator(self, orient="horizontal").pack(fill="x", padx=12, pady=8)

        # Launch bar
        footer = ttk.Frame(self)
        footer.pack(fill="x", padx=12, pady=(0, 12))

        ttk.Button(footer, text="Launch Dishonored", command=self.launch_game).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(footer, text="Set Game .exe...", command=self.pick_exe).pack(side="left")

        self.status_var = tk.StringVar(value=f"SaveData: {SAVE_DATA_DIR}")
        self.status_label = ttk.Label(footer, textvariable=self.status_var, foreground="#555")
        self.status_label.pack(side="right")

    def apply_theme(self) -> None:
        if self.dark_mode:
            t = DARK_THEME
            s = self.style
            s.theme_use("clam")
            s.configure(
                ".",
                background=t["bg"],
                foreground=t["fg"],
                fieldbackground=t["surface"],
                troughcolor=t["surface"],
                bordercolor=t["border"],
                darkcolor=t["border"],
                lightcolor=t["border"],
                selectbackground=t["select_bg"],
                selectforeground=t["select_fg"],
            )
            s.configure("TFrame", background=t["bg"])
            s.configure("TLabel", background=t["bg"], foreground=t["fg"])
            s.configure(
                "TButton",
                background=t["surface"],
                foreground=t["fg"],
                bordercolor=t["border"],
                lightcolor=t["border"],
                darkcolor=t["border"],
                padding=(2, 2),
            )
            s.map(
                "TButton",
                background=[("pressed", t["select_bg"]), ("active", t["surface_alt"])],
                foreground=[("pressed", t["select_fg"]), ("disabled", t["muted"])],
            )
            s.configure(
                "TEntry",
                fieldbackground=t["surface"],
                foreground=t["fg"],
                insertcolor=t["fg"],
                bordercolor=t["border"],
            )
            s.configure(
                "Treeview",
                background=t["surface"],
                fieldbackground=t["surface"],
                foreground=t["fg"],
                bordercolor=t["border"],
            )
            s.map(
                "Treeview",
                background=[("selected", t["select_bg"])],
                foreground=[("selected", t["select_fg"])],
            )
            s.configure(
                "Treeview.Heading",
                background=t["surface_alt"],
                foreground=t["fg"],
                bordercolor=t["border"],
            )
            s.map("Treeview.Heading", background=[("active", t["border"])])
            s.configure(
                "Vertical.TScrollbar",
                background=t["surface_alt"],
                troughcolor=t["surface"],
                bordercolor=t["border"],
                arrowcolor=t["fg"],
            )
            s.configure("TSeparator", background=t["border"])
            self.status_label.configure(foreground=t["muted"])
        else:
            self.style.theme_use(self._light_theme)
            self.status_label.configure(foreground="#555")

        restyle_tk_widgets(self, self.dark_mode)
        self.theme_btn.configure(text="Light Mode" if self.dark_mode else "Dark Mode")
        set_windows_titlebar_theme(self, self.dark_mode)

    def toggle_theme(self) -> None:
        self.dark_mode = not self.dark_mode
        self.cfg["theme"] = "dark" if self.dark_mode else "light"
        save_config(self.cfg)
        self.apply_theme()

    def _init_storage(self) -> None:
        try:
            msg = ensure_initialized()
            self.refresh()
            if msg:
                messagebox.showinfo("Setup Complete", msg)
        except Exception as exc:
            messagebox.showerror("Initialization Error", str(exc))

    def selected_name(self) -> str | None:
        sel = self.tree.selection()
        if not sel:
            return None
        return self.tree.item(sel[0], "values")[1]

    def refresh(self) -> None:
        active = get_active_profile()
        self.active_var.set(f"Active Playthrough: {active or 'None'}")

        prev_selected = self.selected_name()
        self.tree.delete(*self.tree.get_children())

        for p in list_profiles():
            count, modified = profile_stats(p)
            status = "ACTIVE" if p.name == active else ""
            iid = self.tree.insert("", "end", values=(status, p.name, count, modified))
            if p.name == prev_selected or (prev_selected is None and p.name == active):
                self.tree.selection_set(iid)

    def activate_selected(self) -> None:
        name = self.selected_name()
        if not name:
            return
        try:
            switch_active_profile(name)
            self.refresh()
            self.status_var.set(f"Switched active playthrough to '{name}'.")
        except Exception as exc:
            messagebox.showerror("Switch Failed", str(exc))

    def new_profile(self) -> None:
        raw = simpledialog.askstring("New Playthrough", "Enter a name (e.g. Ghost Clean Hands):")
        if raw is None:
            return
        try:
            name = sanitize_name(raw)
            dest = PROFILES_DIR / name
            if dest.exists():
                raise FileExistsError(f"Profile '{name}' already exists.")
            dest.mkdir(parents=True)
            if messagebox.askyesno("Switch Now?", f"Make '{name}' your active playthrough now?"):
                switch_active_profile(name)
            self.refresh()
            self.status_var.set(f"Created playthrough '{name}'.")
        except Exception as exc:
            messagebox.showerror("Create Failed", str(exc))

    def clone_selected(self) -> None:
        src_name = self.selected_name()
        if not src_name:
            messagebox.showinfo("Select a Profile", "Select a playthrough to clone first.")
            return
        raw = simpledialog.askstring(
            "Clone Playthrough",
            f"Name for the copy of '{src_name}':",
            initialvalue=f"{src_name} (Branch)",
        )
        if raw is None:
            return
        try:
            if is_game_running():
                raise RuntimeError("Close Dishonored before cloning saves.")
            new_name = sanitize_name(raw)
            dest = PROFILES_DIR / new_name
            if dest.exists():
                raise FileExistsError(f"Profile '{new_name}' already exists.")
            shutil.copytree(PROFILES_DIR / src_name, dest)
            self.refresh()
            self.status_var.set(f"Cloned '{src_name}' -> '{new_name}'.")
        except Exception as exc:
            messagebox.showerror("Clone Failed", str(exc))

    def rename_selected(self) -> None:
        old_name = self.selected_name()
        if not old_name:
            return
        raw = simpledialog.askstring("Rename Playthrough", "New name:", initialvalue=old_name)
        if raw is None or raw.strip() == old_name:
            return
        try:
            if is_game_running():
                raise RuntimeError("Close Dishonored before renaming a playthrough.")
            new_name = sanitize_name(raw)
            old_dir = PROFILES_DIR / old_name
            new_dir = PROFILES_DIR / new_name
            if new_dir.exists():
                raise FileExistsError(f"Profile '{new_name}' already exists.")

            was_active = get_active_profile() == old_name
            if was_active:
                remove_junction(SAVE_DATA_DIR)
            old_dir.rename(new_dir)
            if was_active:
                create_junction(SAVE_DATA_DIR, new_dir)

            self.refresh()
            self.status_var.set(f"Renamed '{old_name}' -> '{new_name}'.")
        except Exception as exc:
            messagebox.showerror("Rename Failed", str(exc))

    def backup_selected(self) -> None:
        name = self.selected_name()
        if not name:
            return
        try:
            out = backup_folder(PROFILES_DIR / name, name)
            self.status_var.set(f"Backed up '{name}'.")
            messagebox.showinfo("Backup Saved", f"Saved backup zip to:\n{out}")
        except Exception as exc:
            messagebox.showerror("Backup Failed", str(exc))

    def delete_selected(self) -> None:
        name = self.selected_name()
        if not name:
            return
        if get_active_profile() == name:
            messagebox.showwarning(
                "Cannot Delete Active",
                "Switch to a different playthrough before deleting this one.",
            )
            return
        if not messagebox.askyesno(
            "Delete Playthrough",
            f"Delete '{name}'?\n(A safety .zip backup will be saved in _backups first.)",
        ):
            return
        try:
            if is_game_running():
                raise RuntimeError("Close Dishonored before deleting a playthrough.")
            target = PROFILES_DIR / name
            backup_folder(target, f"deleted_{name}")
            shutil.rmtree(target)
            self.refresh()
            self.status_var.set(f"Deleted '{name}' (backup saved).")
        except Exception as exc:
            messagebox.showerror("Delete Failed", str(exc))

    def pick_exe(self) -> None:
        path = filedialog.askopenfilename(
            title="Locate Dishonored.exe",
            filetypes=[("Dishonored Executable", "Dishonored.exe"), ("Executables", "*.exe")],
        )
        if path:
            self.cfg["exe_path"] = path
            save_config(self.cfg)
            self.status_var.set("Updated Dishonored.exe path.")

    def launch_game(self) -> None:
        exe_str = self.cfg.get("exe_path", "")
        exe = Path(exe_str) if exe_str else None
        if not exe or not exe.exists():
            self.pick_exe()
            exe_str = self.cfg.get("exe_path", "")
            exe = Path(exe_str) if exe_str else None
        if exe and exe.exists():
            try:
                os.startfile(str(exe), cwd=str(exe.parent))
                self.destroy()
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1223:
                    self.status_var.set("Launch canceled at UAC prompt.")
                else:
                    messagebox.showerror("Launch Failed", str(exc))
                    
    def open_profiles_folder(self) -> None:
        os.startfile(str(PROFILES_DIR))


if __name__ == "__main__":
    app = ProfileManagerApp()
    app.mainloop()