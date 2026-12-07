import argparse, sys
from pathlib import Path
from PySide6.QtCore import QStandardPaths, QLockFile, QTimer
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from zoneinfo import ZoneInfo
from .core import Store
from .ui import Window


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path)
    p.add_argument("--no-grab-bag-password", action="store_true")
    p.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    app = QApplication(sys.argv)
    app.setOrganizationName("ShopTools")
    app.setApplicationName("ShopTaskManager")
    directory = args.data_dir or Path(
        QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
    )
    directory.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(directory / "application.lock"))
    if not lock.tryLock(100):
        QMessageBox.warning(
            None,
            "Already running",
            "Shop Task Manager is already open for this data folder.",
        )
        return 1
    zone = "UTC"
    if not (directory / "shop_tasks.sqlite3").exists() and not args.smoke_test:
        zone, ok = QInputDialog.getText(
            None,
            "Shop setup",
            "IANA shop timezone (for example Asia/Tokyo or America/Chicago)",
            text="UTC",
        )
        if not ok:
            return 0
        try:
            ZoneInfo(zone)
        except Exception:
            QMessageBox.warning(
                None, "Invalid timezone", "Use a valid IANA timezone name."
            )
            return 1
    try:
        store = Store(
            directory / "shop_tasks.sqlite3",
            zone,
            grab_password_required=not args.no_grab_bag_password,
        )
        window = Window(store)
        window.show()
        if args.smoke_test:

            def verified_exit():
                print(f"SMOKE_OK screens={window.tabs.count()}", flush=True)
                app.quit()

            QTimer.singleShot(200, verified_exit)
        result = app.exec()
        store.close()
        return result
    except Exception as e:
        QMessageBox.critical(None, "Startup failed", str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
