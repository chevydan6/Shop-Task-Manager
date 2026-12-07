# Fedora GUI Installer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce one Fedora x86_64 `.run` file that opens a Qt installer, embeds Shop Task Manager's RPM, and installs it through DNF and PolicyKit.

**Architecture:** Build the existing PyInstaller onedir application, package it with a desktop entry and SVG icon into an RPM, then embed that RPM in a second PyInstaller one-file Qt GUI. The GUI copies the embedded RPM into a private temporary directory and launches `/usr/bin/pkexec /usr/bin/dnf install --assumeyes <rpm>` through `QProcess`, leaving password entry to Fedora's PolicyKit agent.

**Tech Stack:** Python 3.12+, PySide6/Qt 6, PyInstaller 6.22.3, RPM spec/macros, Fedora DNF, PolicyKit, Bash, desktop-entry file, SVG.

**Spec:** `docs/superpowers/specs/2026-11-30-fedora-rpm-installer-design.md`

## Global Constraints

- “Produce one executable x86_64 GUI installer file for Fedora 44 Workstation and LXQt desktops.”
- “Embed the app RPM in the installer so the distributed installer is self-contained.”
- “Let the installer use `pkexec` and the desktop's PolicyKit authentication agent to run DNF; the installer must not collect or store an administrator password itself.”
- “An RPM still depends on the host's ABI and declared system libraries. DNF/the graphical installer can obtain those dependencies from enabled repositories; the downloaded RPM is not a copy of the entire operating system.”
- “Keep application data, settings, and backups in per-user writable locations, outside RPM-managed files, so upgrades and removal do not overwrite shop data.”
- “The shared source tree has existing staged, unstaged, and untracked work. Packaging changes must avoid resetting or rewriting unrelated files.”
- Use Fedora 44 x86_64 as the only claimed build/validation target. The downloaded `.run` may require enabling execution in file properties.

## Review Focus

- User cancels the PolicyKit prompt — installer reports cancellation, does not show success, and leaves no installed app package (inspect QProcess exit handling and transaction output).
- DNF cannot resolve a host dependency — installer shows DNF's failure output and never reports success (inspect nonzero-exit handling).
- The embedded RPM is read by the root DNF process — temporary file and parent directory have permissions that permit root access while preventing unprivileged path replacement (inspect extraction and cleanup code).
- Installer starts with no `pkexec` or active PolicyKit agent — show a clear actionable error; never fall back to collecting the password directly (inspect prerequisite and failed-start handling).
- RPM is upgraded or erased — user databases and backups remain outside the RPM payload (inspect RPM file list and scriptlets).

---

### Task 1: Create the Fedora RPM payload definition

**Files:**
- Create: `packaging/shop-task-manager.desktop`
- Create: `packaging/icons/shop-task-manager.svg`
- Create: `packaging/shop-task-manager.spec`

**Interfaces:**
- Produces: RPM package name `shop-task-manager`; version `1.0.0`; executable path `/opt/shop-task-manager/ShopTaskManager`; desktop ID `shop-task-manager.desktop`; icon name `shop-task-manager`.
- Consumes: PyInstaller onedir folder `ShopTaskManager/` in the RPM source archive `shop-task-manager-1.0.0.tar.gz`.

- [x] **Step 1: Create the desktop entry** with `Name=Shop Task Manager`, `Exec=/opt/shop-task-manager/ShopTaskManager`, `Icon=shop-task-manager`, `Terminal=false`, `Type=Application`, and `Categories=Office;Utility;`.
- [x] **Step 2: Create a scalable SVG icon** named `shop-task-manager.svg`, with a simple checklist/tool motif and no external resources.
- [x] **Step 3: Create the RPM spec** with `Name: shop-task-manager`, `Version: 1.0.0`, `Release: 1%{?dist}`, `License: NOASSERTION` (no repository license file exists), and `BuildArch: x86_64`; install app files under `/opt/shop-task-manager`, desktop entry under `%{_datadir}/applications`, and SVG under `%{_datadir}/icons/hicolor/scalable/apps`.
- [x] **Step 4: Keep RPM payload limited** to the app bundle and desktop integration. Do not create or remove user directories or include databases, backups, logs, build tools, or scriptlets that delete data. Use RPM automatic shared-library requirements; filter all shared-library Provides from `/opt/shop-task-manager` and matching Requires for every bundled ELF SONAME, while retaining unmatched host-library requirements.

### Task 2: Implement the GUI installer and build the one-file artifact

**Files:**
- Create: `packaging/installer_gui.py`
- Create: `packaging/build-installer.sh`
- Modify: `README.md`
- Modify: `.gitignore` only if temporary files must live inside the repository.

**Interfaces:**
- Consumes: RPM spec and desktop assets from Task 1; PyInstaller onedir output from `ShopTaskManager.spec`.
- Produces: `dist/ShopTaskManager-Fedora-Installer-1.0.0-x86_64.run`, executable and containing both the Qt GUI bootstrapper and the RPM as PyInstaller data.
- GUI behavior: initial app description with Install and Cancel buttons; indeterminate progress plus DNF output while installing; success only on DNF exit status 0; clear error on cancellation, missing prerequisites, failed process start, or nonzero exit.

- [x] **Step 1: Implement the Qt installer window** in `packaging/installer_gui.py`. Use PySide6 widgets and `QProcess`; provide an Install action, Cancel before the transaction starts, a progress indicator, and an output/status area.
- [x] **Step 2: Extract the RPM safely** from `sys._MEIPASS/payload/` to a private temporary directory under root-owned, sticky `/tmp`; confirm the parent mode before creating the directory. Set the staged RPM to root-readable mode, retain it while DNF runs, then remove it. Do not use a shell or interpolate the RPM path into a command string.
- [x] **Step 3: Start the system package transaction** with program `/usr/bin/pkexec` and arguments `--disable-internal-agent`, `/usr/bin/dnf`, `install`, `--assumeyes`, `--setopt=skip_broken=False`, `--setopt=skip_unavailable=False`, and the temporary RPM path. Stream output to the GUI. Handle `QProcess` start failure, PolicyKit cancellation, and every nonzero exit as failures; never collect the administrator password in the installer. After DNF exits zero, query the RPM database and report success only when `shop-task-manager 1.0.0-1.fc44.x86_64` is installed.
- [x] **Step 4: Add `packaging/build-installer.sh`** with strict shell error handling. Check for `rpmbuild`, `readelf`, `.venv/bin/python`, and PyInstaller; build the existing onedir app; derive bundled ELF SONAMEs and pass an exact matching RPM `Requires` exclusion; create the RPM source archive; build the RPM in an isolated temporary rpmbuild tree; inspect RPM metadata and contents; invoke PyInstaller `--onefile --windowed --name ShopTaskManager-Fedora-Installer` with the RPM as `payload` data; copy only the final `.run` file to `dist/`; set mode `0755`; print its absolute path.
- [x] **Step 5: Add clear prerequisite errors** if `rpm-build`, PolicyKit (`pkexec` on the runtime host), or the build environment is missing. The build helper may instruct the developer to install `rpm-build`, but it must not install packages automatically.
- [x] **Step 6: Add a README section titled “Fedora graphical installation”** explaining download, enabling “Allow executing as a program” if prompted, double-click, click Install, approve the system authentication prompt, then launch from the app menu. State that enabled Fedora repositories/network may be needed for system-library dependencies and that the installer itself does not collect passwords.
- [x] **Step 7: Document build invocation** as `packaging/build-installer.sh` and output path under `dist/`. Do not claim GUI installation has been validated unless it is actually exercised.

### Task 3: Build and inspect the single-file installer

**Files:**
- Generated (ignored): `dist/ShopTaskManager-Fedora-Installer-1.0.0-x86_64.run`
- Modify only if needed: files from Tasks 1–2.

**Interfaces:**
- Consumes: Fedora RPM payload and Qt installer/build helper from Tasks 1–2.
- Produces: one executable installer artifact containing a valid x86_64 RPM and a runnable GUI bootstrapper.

- [x] **Step 1: Install Fedora `rpm-build`** if absent as a local build prerequisite; do not add it to application runtime dependencies.
- [x] **Step 2: Run `packaging/build-installer.sh`** and confirm it creates the single `.run` artifact with mode 0755.
- [x] **Step 3: Inspect the embedded RPM before bundling** with `rpm -qpi`, `rpm -qpl`, `rpm -qp --requires`, and `rpm -qp --provides`; confirm package/version/architecture, executable, desktop entry and icon, no user-data paths, no shared-library Provides from the private app tree, no remaining Requires matching bundled SONAMEs, and retained unmatched host-library requirements.
- [x] **Step 4: Inspect the final installer** with `file`, `stat`, and `pyi-archive_viewer` (or PyInstaller's archive API); confirm executable permissions, Qt bootstrap code, and embedded RPM payload are present.
- [x] **Step 5: Update README/build notes** only with observed results; do not claim a real privileged install or post-install launch was exercised unless it was.

## Self-review

- Spec coverage: one-file GUI, embedded RPM, Qt/PyInstaller runtime, DNF via PolicyKit, cancellation/failure output, desktop menu integration, system-repository dependency limits, per-user data preservation, Fedora 44 x86_64 scope, and build/install instructions map to Tasks 1–3.
- No task manager behavior or database changes are in scope. Review Focus conditions map to RPM content and installer process-flow inspection.
- User authorized Native execution. The repository has no commits and contains unrelated staged work, so implementation will remain in place, only the named packaging/README/ignore files will be changed, and broad staging or commits will be avoided.
