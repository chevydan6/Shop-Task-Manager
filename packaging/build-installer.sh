#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
python="$repo_root/.venv/bin/python"
spec="$repo_root/packaging/shop-task-manager.spec"
version="1.0.0"
name="shop-task-manager"
installer_name="ShopTaskManager-Fedora-Installer-${version}-x86_64.run"

fail() {
    printf 'build-installer: %s\n' "$1" >&2
    exit 1
}

[[ "$(uname -m)" == "x86_64" ]] || fail "Fedora x86_64 is required (found $(uname -m))."
command -v rpmbuild >/dev/null 2>&1 || fail "rpmbuild is missing. Install Fedora's rpm-build package first."
command -v rpm >/dev/null 2>&1 || fail "rpm is missing."
command -v readelf >/dev/null 2>&1 || fail "readelf is missing. Install Fedora's binutils package first."
[[ -x "$python" ]] || fail "The repository build environment is missing: $python"
"$python" -c 'import PyInstaller, PySide6' >/dev/null 2>&1 || \
    fail "PyInstaller and PySide6 are missing from .venv; install requirements-build.txt first."
[[ -f "$repo_root/ShopTaskManager.spec" ]] || fail "ShopTaskManager.spec was not found."

work_root="$(mktemp -d "${TMPDIR:-/tmp}/shop-task-manager-build.XXXXXX")"
trap 'rm -rf -- "$work_root"' EXIT

rpm_topdir="$work_root/rpmbuild"
pyi_dist="$work_root/pyinstaller-dist"
pyi_work="$work_root/pyinstaller-work"
source_root="$work_root/source"
package_root="$source_root/${name}-${version}"
mkdir -p "$source_root" "$rpm_topdir"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS}

printf 'Building the Shop Task Manager application bundle...\n'
(
    cd "$repo_root"
    "$python" -m PyInstaller --noconfirm --clean \
        --distpath "$pyi_dist" --workpath "$pyi_work" \
        "$repo_root/ShopTaskManager.spec"
)
app_bundle="$pyi_dist/ShopTaskManager"
[[ -x "$app_bundle/ShopTaskManager" ]] || fail "PyInstaller did not create the expected application executable."

requires_exclude="$($python - "$app_bundle" <<'PY'
import os
import re
import subprocess
import sys

root = sys.argv[1]
sonames = set()
for directory, _, filenames in os.walk(root):
    for filename in filenames:
        if ".so" not in filename:
            continue
        path = os.path.join(directory, filename)
        result = subprocess.run(["readelf", "-d", path], capture_output=True, text=True)
        if result.returncode != 0:
            continue
        for line in result.stdout.splitlines():
            match = re.search(r"SONAME.*\[([^]]+)\]", line)
            if match:
                sonames.add(match.group(1))

if not sonames:
    raise SystemExit("No bundled ELF shared-library SONAMEs were found.")
escaped = [re.escape(name).replace(r"\-", "-") for name in sorted(sonames)]
print("^(" + "|".join(escaped) + ")([(]|$)")
PY
)"
[[ -n "$requires_exclude" ]] || fail "Could not determine bundled shared-library SONAMEs."

mkdir -p "$package_root/packaging/icons"
cp -a "$app_bundle" "$package_root/ShopTaskManager"
chmod -R go-w "$package_root/ShopTaskManager"
install -m 0644 "$repo_root/packaging/shop-task-manager.desktop" \
    "$package_root/packaging/shop-task-manager.desktop"
install -m 0644 "$repo_root/packaging/icons/shop-task-manager.svg" \
    "$package_root/packaging/icons/shop-task-manager.svg"

source_archive="$rpm_topdir/SOURCES/${name}-${version}.tar.gz"
tar --sort=name --mtime='@0' --owner=0 --group=0 --numeric-owner \
    -czf "$source_archive" -C "$source_root" "${name}-${version}"

printf 'Building the Fedora RPM payload...\n'
requires_exclude_spec="$(printf '%s' "$requires_exclude" | sed 's/\\/\\\\/g')"
filtered_spec="$rpm_topdir/SPECS/shop-task-manager.spec"
{
    printf '%%global __requires_exclude %s\n' "$requires_exclude_spec"
    cat "$spec"
} > "$filtered_spec"
rpmbuild -bb --define "_topdir $rpm_topdir" "$filtered_spec"

mapfile -t rpm_files < <(find "$rpm_topdir/RPMS" -type f -name "${name}-${version}-*.x86_64.rpm" -print)
[[ "${#rpm_files[@]}" -eq 1 ]] || fail "Expected one x86_64 app RPM; found ${#rpm_files[@]}."
rpm_file="${rpm_files[0]}"

rpm_identity="$(rpm -qp --qf '%{NAME} %{VERSION} %{ARCH}' "$rpm_file")"
[[ "$rpm_identity" == "$name $version x86_64" ]] || \
    fail "Unexpected RPM identity: $rpm_identity"
rpm_file_list="$work_root/rpm-file-list.txt"
rpm -qpl "$rpm_file" > "$rpm_file_list"
for required_path in \
    /opt/shop-task-manager/ShopTaskManager \
    /usr/share/applications/shop-task-manager.desktop \
    /usr/share/icons/hicolor/scalable/apps/shop-task-manager.svg; do
    grep -Fxq "$required_path" "$rpm_file_list" || fail "RPM is missing $required_path"
done
if grep -Eiq '(^|/)(backups?|logs?|data|.*\.sqlite3?)(/|$)' "$rpm_file_list"; then
    fail "RPM unexpectedly includes a user-data or backup path."
fi
rpm_provides="$work_root/rpm-provides.txt"
rpm_requires="$work_root/rpm-requires.txt"
rpm -qp --provides "$rpm_file" > "$rpm_provides"
rpm -qp --requires "$rpm_file" > "$rpm_requires"
if grep -Eq '^lib[^[:space:]]+\.so' "$rpm_provides"; then
    fail "RPM advertises a private shared library as a system-wide provider."
fi
if grep -Eq "$requires_exclude" "$rpm_requires"; then
    printf 'Unexpected bundled-library requirements:\n' >&2
    grep -E "$requires_exclude" "$rpm_requires" | head -30 >&2 || true
    fail "RPM still requires a bundled shared library from Fedora repositories."
fi

installer_dist="$work_root/installer-dist"
installer_work="$work_root/installer-work"
installer_spec="$work_root/installer-spec"
mkdir -p "$installer_dist" "$installer_work" "$installer_spec"
printf 'Building the single-file graphical installer...\n'
(
    cd "$repo_root"
    "$python" -m PyInstaller --noconfirm --clean --onefile --windowed \
        --name "${installer_name%.run}" \
        --distpath "$installer_dist" --workpath "$installer_work" --specpath "$installer_spec" \
        --add-data "$rpm_file:payload" "$repo_root/packaging/installer_gui.py"
)

mkdir -p "$repo_root/dist"
install -m 0755 "$installer_dist/${installer_name%.run}" "$repo_root/dist/$installer_name"
printf 'Installer created: %s\n' "$repo_root/dist/$installer_name"
