from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QTextCursor


APP_TITLE = "Shop Task Manager Installer"
PKEXEC = Path("/usr/bin/pkexec")
DNF = "/usr/bin/dnf"
RPM = "/usr/bin/rpm"
PACKAGE_NAME = "shop-task-manager"
PACKAGE_IDENTITY = "shop-task-manager 1.0.0-1.fc44.x86_64"


def embedded_payload_dir() -> Path:
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return bundle_root / "payload"


class InstallerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(520, 360)
        self._process: QProcess | None = None
        self._temporary_dir: Path | None = None
        self._finished_handled = False

        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)

        heading = QLabel("Install Shop Task Manager", body)
        heading.setStyleSheet("font-size: 20px; font-weight: 600;")
        layout.addWidget(heading)

        description = QLabel(
            "This installer will add Shop Task Manager to your Fedora applications. "
            "Fedora may ask you to authenticate before installing it.",
            body,
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        self.status = QLabel("Ready to install", body)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.progress = QProgressBar(body)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.output = QPlainTextEdit(body)
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Installation details will appear here.")
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self.output, 1)

        buttons = QWidget(body)
        button_layout = QVBoxLayout(buttons)
        button_layout.setContentsMargins(0, 0, 0, 0)
        self.install_button = QPushButton("Install", buttons)
        self.install_button.setDefault(True)
        self.install_button.clicked.connect(self.start_installation)
        self.cancel_button = QPushButton("Cancel", buttons)
        self.cancel_button.clicked.connect(self.close)
        button_layout.addWidget(self.install_button)
        button_layout.addWidget(self.cancel_button)
        layout.addWidget(buttons)

        self.setCentralWidget(body)

    def start_installation(self) -> None:
        if self._process is not None:
            return

        if not PKEXEC.is_file():
            self._show_error(
                "Fedora's PolicyKit authorization tool (pkexec) was not found. "
                "Ask your Fedora administrator to install or repair the polkit package."
            )
            return
        if not Path(DNF).is_file():
            self._show_error("Fedora's DNF package manager was not found.")
            return

        payload_files = sorted(embedded_payload_dir().glob("*.rpm"))
        if len(payload_files) != 1:
            self._show_error("The installer package is missing or invalid. Please download it again.")
            return

        try:
            temp_parent = Path("/tmp")
            parent_info = temp_parent.stat()
            required_parent_mode = stat.S_ISVTX | stat.S_IWOTH
            if (
                not stat.S_ISDIR(parent_info.st_mode)
                or parent_info.st_uid != 0
                or parent_info.st_mode & required_parent_mode != required_parent_mode
            ):
                raise OSError("/tmp must be a root-owned, world-writable sticky directory")
            self._temporary_dir = Path(
                tempfile.mkdtemp(prefix="shop-task-manager-install-", dir=str(temp_parent))
            )
            os.chmod(self._temporary_dir, 0o700)
            rpm_path = self._temporary_dir / payload_files[0].name
            shutil.copyfile(payload_files[0], rpm_path)
            os.chmod(rpm_path, 0o644)
        except OSError as exc:
            self._remove_temporary_files()
            self._show_error(f"Could not prepare the embedded package: {exc}")
            return

        self._finished_handled = False
        self.output.clear()
        self.status.setText("Waiting for Fedora authorization…")
        self.progress.show()
        self.install_button.setEnabled(False)
        self.cancel_button.setEnabled(False)

        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read_output)
        process.finished.connect(self._on_finished)
        process.errorOccurred.connect(self._on_process_error)
        self._process = process
        process.start(
            str(PKEXEC),
            [
                "--disable-internal-agent",
                DNF,
                "install",
                "--assumeyes",
                "--setopt=skip_broken=False",
                "--setopt=skip_unavailable=False",
                str(rpm_path),
            ],
        )

    def _read_output(self) -> None:
        if self._process is None:
            return
        text = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if text:
            cursor = self.output.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.output.setTextCursor(cursor)
            self.output.insertPlainText(text)
            self.output.ensureCursorVisible()

    def _on_process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            detail = self._process.errorString() if self._process is not None else ""
            self._finish_with_error(
                "Could not start Fedora's authorization command. Make sure you are using an "
                "active Fedora desktop session with a PolicyKit authentication agent. "
                f"{detail}"
            )

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self._finished_handled:
            return
        self._finished_handled = True
        self._read_output()
        self.progress.hide()
        self.install_button.setEnabled(True)
        self.cancel_button.setEnabled(True)
        self._process = None
        self._remove_temporary_files()

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0:
            try:
                installed = subprocess.run(
                    [RPM, "-q", "--qf", "%{NAME} %{VERSION}-%{RELEASE}.%{ARCH}", PACKAGE_NAME],
                    capture_output=True,
                    check=False,
                    text=True,
                )
            except OSError as exc:
                message = f"DNF finished, but the installed package could not be confirmed: {exc}"
                self.status.setText(message)
                self.output.appendPlainText("\n" + message)
                return
            if installed.returncode != 0 or installed.stdout.strip() != PACKAGE_IDENTITY:
                message = (
                    "DNF returned success, but the expected Shop Task Manager package was not "
                    "found. Check the DNF details above and try again."
                )
                self.status.setText(message)
                if installed.stderr.strip():
                    self.output.appendPlainText(installed.stderr.strip())
                self.output.appendPlainText("\n" + message)
                return
            self.status.setText("Shop Task Manager was installed successfully.")
            self.install_button.setText("Installed")
            self.install_button.setEnabled(False)
            self.cancel_button.setText("Close")
            return

        if exit_status == QProcess.ExitStatus.NormalExit and exit_code == 126:
            message = "Authorization was canceled or denied. Shop Task Manager was not installed."
        elif exit_status == QProcess.ExitStatus.NormalExit and exit_code == 127:
            message = (
                "Fedora could not start DNF or the PolicyKit authentication agent. "
                "Start an active Fedora desktop session with its PolicyKit agent and try again."
            )
        else:
            message = (
                f"DNF could not complete the installation (exit code {exit_code}). "
                "Check the details above and make sure Fedora's repositories are available."
            )
        self.status.setText(message)
        self.output.appendPlainText("\n" + message)

    def _finish_with_error(self, message: str) -> None:
        if self._finished_handled:
            return
        self._finished_handled = True
        self.progress.hide()
        self.install_button.setEnabled(True)
        self.cancel_button.setEnabled(True)
        self._process = None
        self._remove_temporary_files()
        self._show_error(message)

    def _show_error(self, message: str) -> None:
        self.status.setText(message)
        self.output.appendPlainText(message)

    def _remove_temporary_files(self) -> None:
        if self._temporary_dir is not None:
            shutil.rmtree(self._temporary_dir, ignore_errors=True)
            self._temporary_dir = None

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._process is not None:
            event.ignore()
            self.status.setText("Wait for the installation or authorization prompt to finish.")
            return
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    window = InstallerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
