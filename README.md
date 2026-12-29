# Dishonored Playthrough Manager

A lightweight Windows save-profile switcher for **Dishonored** (2012) that lets you run multiple isolated playthroughs (e.g., Ghost / Clean Hands, High Chaos, DLC runs) without manually shuffling save folders.

<img width="682" height="472" alt="image" src="https://github.com/user-attachments/assets/5136cd78-7a50-422d-bdbb-6afd1c4ef0c4" />


## Features
- **Instant, lossless switching:** Uses Windows NTFS Directory Junctions (`mklink /J`) so the game writes directly to your active playthrough folder—no file copying on switch.
- **Isolated runs:** Each playthrough gets its own autosaves, quicksaves, and manual saves while sharing your graphics settings and keybinds.
- **Safety guards:**
  - Automatically backs up your existing `SaveData` to a `.zip` before first-run migration.
  - Blocks switching, renaming, cloning, or deleting while `Dishonored.exe` is running.
  - Automatically saves a `.zip` backup before deleting any playthrough.
- **One-click launcher:** Auto-detects `Dishonored.exe` across Steam libraries, GOG, and Epic Games, launches it directly (compatible with `dinput8.dll` / `NativeMods` setups and UAC-elevated executables), and closes itself automatically.
- **Dark & Light mode:** Automatically follows your Windows system theme (including the native Windows title bar) with a live **Dark Mode / Light Mode** toggle persisted in `config.json`.

<img width="682" height="472" alt="image" src="https://github.com/user-attachments/assets/c9669f8c-d735-41f5-a851-c3c2e735b88e" />

## How It Works
On first launch, your existing `SaveData` folder is backed up and moved into `PlaythroughProfiles\Main Playthrough`, and `SaveData` becomes a Windows directory junction pointing to whichever playthrough is currently active:

```text
Documents\My Games\Dishonored\DishonoredGame\
├── Config\                 (shared settings)
├── SaveData ─────────────► (junction to active playthrough)
└── PlaythroughProfiles\
    ├── Main Playthrough\
    ├── Ghost Clean Hands\
    ├── _backups\           (automatic .zip backups)
    └── config.json         (saved exe path & theme preference)
```

## Installation & Usage

### Option A: Standalone Executable (Recommended)
1. Download `Dishonored-Playthrough-Manager.exe` from the [Releases](https://github.com/hxssain/dishonored-playthrough-manager/releases) page.
2. Run it—your existing saves will be backed up and migrated automatically.
3. Double-click any playthrough to set it active, then click **Launch Dishonored**.

*(Note: Because the executable is unsigned, Windows Defender SmartScreen may show a warning on first run. You can inspect the full single-file source code in `Dishonored-Playthrough-Manager.pyw` or run it directly with Python below.)*

### Option B: Run from Source (Python 3.10+)
No third-party packages required—uses only the Python standard library (`tkinter`, `ctypes`, `winreg`).

```powershell
pythonw Dishonored-Playthrough-Manager.pyw
```

## Uninstalling / Reverting to Vanilla
1. Close Dishonored and the Playthrough Manager.
2. Open `Documents\My Games\Dishonored\DishonoredGame\`.
3. Delete the `SaveData` shortcut/junction (this removes only the link, not the files inside `PlaythroughProfiles`).
4. Copy the contents of your preferred profile folder from `PlaythroughProfiles\` into a new normal folder named `SaveData`.

## License
MIT
