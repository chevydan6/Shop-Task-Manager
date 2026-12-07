# Fedora RPM Installer Design

## Intent

Deliver Shop Task Manager as one downloadable Fedora installer file with its own graphical installer. The installer embeds the app RPM, displays an Install action, uses DNF with Fedora's system authorization prompt, and installs an application entry in the desktop launcher. The shop user does not need to install Python, Qt, a separate software center, or a package-manager UI first. This builds on the existing Linux PyInstaller distribution.

## Goals

- Produce one executable x86_64 GUI installer file for Fedora 44 Workstation and LXQt desktops.
- Embed the app RPM in the installer so the distributed installer is self-contained.
- Let the installer use `pkexec` and the desktop's PolicyKit authentication agent to run DNF; the installer must not collect or store an administrator password itself.
- Show installation progress and report DNF success, failure, or user cancellation clearly.
- Bundle the app's Python, PySide6/Qt, and timezone runtime using its existing PyInstaller build.
- Install an application launcher entry and icon so users can start the app from the desktop menu.
- Let RPM metadata declare remaining host-library requirements so DNF or the graphical installer can resolve them from configured Fedora repositories.
- Keep application data, settings, and backups in per-user writable locations, outside RPM-managed files, so upgrades and removal do not overwrite shop data.
- Provide straightforward build and installation instructions, including the graphical double-click flow and the Linux executable-permission step when needed.

## Non-goals

- Flatpak, AppImage, Windows installer, Fedora repository submission, code signing, or an online update service.
- Bundling core operating-system libraries such as glibc.
- Changing task manager behavior, database schema, or existing user data.
- Claiming compatibility with Fedora releases or architectures that have not been checked.

## Anti-goals

- Requiring users to install Python, PySide6, build tools, or a separate graphical software center manually.
- Installing or storing shop data under `/opt`, `/usr`, or another RPM-owned path.
- Silently deleting application data when the RPM is removed.

## Constraints

- The app is Python 3.12+, PySide6/Qt 6, SQLite, and timezone data; `ShopTaskManager.spec` already builds a PyInstaller onedir Linux bundle.
- The existing build output is a roughly 67 MB Linux x86_64 tarball; documentation says Linux has only been tested on the development host, not on a clean system.
- The current host is Fedora 44 LXQt and has `rpm`, `pkexec`, a PolicyKit authentication agent, and `lxqt-sudo`; `rpmbuild` is not currently installed.
- A downloaded Linux executable may need the user to enable “Allow executing as a program” in file properties before launching it.
- The shared source tree has existing staged, unstaged, and untracked work. Packaging changes must avoid resetting or rewriting unrelated files.
- An RPM still depends on the host's ABI and declared system libraries. DNF/the graphical installer can obtain those dependencies from enabled repositories; the downloaded RPM is not a copy of the entire operating system.

## Approaches

1. **Self-contained GUI installer embedding a bundled-runtime RPM (chosen).** A PyInstaller one-file Qt installer embeds the RPM, presents an Install button, and invokes DNF through `pkexec`. It adds one launcher layer and requires the user to mark the downloaded Linux file executable when the desktop requests it, but it does not depend on GNOME Software, Discover, or another package-manager UI being installed.
2. **Self-extracting shell installer embedding the RPM.** Smaller to build, but depends on terminal behavior and desktop authorization utilities and gives a less guided progress/error experience.
3. **RPM alone with a graphical package manager.** Most native, but Fedora LXQt in the current environment has no package-manager UI associated with RPM files, so double-click installation would fail the user's stated flow.

## Design

- Build the PyInstaller onedir application on Fedora x86_64, then stage it under `/opt/shop-task-manager/` in the RPM.
- Add an RPM spec/build recipe that installs the executable tree, a desktop-entry file, and an application icon. Keep all packaged files root-owned and not writable by the app at runtime.
- Declare required host libraries in RPM metadata. Prefer automatically discoverable ELF requirements where reliable; add explicit Fedora package requirements only for libraries or desktop integration not detected automatically. Suppress shared-library Provides from the private `/opt` bundle so the package cannot masquerade as the system provider, and filter Requires matching any shared-library SONAME bundled in the app while retaining real host requirements. Avoid bundling glibc or other core system components.
- Install a desktop entry that launches the packaged executable by absolute path and uses the installed icon. RPM scriptlets should be avoided unless a tested desktop database/icon cache update is needed; use Fedora packaging macros when available.
- Build a separate Qt installer GUI with PyInstaller `--onefile`; include the RPM as packaged data so the distributed `.run` contains the full app package. The GUI explains what will be installed, offers Install and Cancel, and streams DNF progress.
- On Install, the GUI copies/exposes the embedded RPM into a private directory under Fedora's root-owned sticky `/tmp`, then starts `/usr/bin/pkexec --disable-internal-agent /usr/bin/dnf install --assumeyes --setopt=skip_broken=False --setopt=skip_unavailable=False <local-rpm-path>` without a shell. The installer delegates authentication to the active desktop PolicyKit agent and never prompts for or records the password itself. Nonzero DNF exit, cancellation, unavailable PolicyKit support, or failure to find the exact installed RPM identity must leave a clear actionable error and must not report success.
- Set executable permissions on the generated `.run` build artifact and document how to enable execution if a browser/download location clears that bit. Do not claim all file managers launch untrusted downloads identically.
- Preserve the existing Qt-selected per-user data directory and custom `--data-dir` behavior. RPM upgrade and erase must not touch user databases or backups.
- Include a user-facing Fedora install section in the README explaining: download the `.run` file; if prompted, enable execution in file properties; double-click it; click Install and approve the system authentication dialog; then launch Shop Task Manager from the app menu. Explain that configured Fedora repositories and internet access may be needed for host dependencies.
- Keep generated RPM intermediate files and installer artifacts out of tracked source history using the existing `dist/` ignore rule; document how to build and where the single final installer is written.

## Acceptance

- A Fedora 44 x86_64 GUI installer can be built from the repository using documented build prerequisites.
- The installer is a single executable file that contains both the graphical bootstrapper and an RPM with the runnable PyInstaller tree, desktop entry, and icon.
- Launching the GUI installer offers an install action and calls DNF through PolicyKit without collecting an administrator password in the installer.
- Installing the RPM creates the app-menu entry; removing or upgrading it does not remove per-user application data.
- The README clearly describes the single-file graphical installation path, executable-permission requirement, and system-repository dependency limit.

## Builder decisions

- Choose the desktop layout and icon details based on the assets available in the repository.
- Decide whether Fedora RPM auto-requires cover all runtime libraries; inspect the built bundle and add explicit requirements only where justified.
- Keep implementation compatible with Fedora 44 x86_64 and active PolicyKit desktop sessions, while documenting that the download's repository dependencies require enabled Fedora repositories.
