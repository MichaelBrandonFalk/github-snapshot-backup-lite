from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSpinBox,
    QTextEdit,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from .backup import BackupRunner, is_backup_overdue, next_due_description
from . import __version__
from .config import AppConfig, logs_dir
from .google_drive import configure_remote_command, remote_exists
from .github import command_path, github_username, has_command, list_repositories
from .logging_utils import configure_logging
from .restore_help import RESTORE_HELP
from .scheduler import install_schedule, uninstall_schedule
from .platform_support import install_tools_command, open_terminal, package_manager, shell_command


class BackupSignals(QObject):
    progress = Signal(object, object, str, str)
    finished = Signal(dict)
    failed = Signal(str)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.config = AppConfig.load()
        self.logger = configure_logging()
        self.signals = BackupSignals()
        self.cancel_requested = False
        self.preflight_prompted = False
        self.drive_warning_shown = False
        self.setWindowTitle(f"GithubSnapshot V{__version__.removesuffix('.0')}")
        self.resize(640, 760)
        self._build_ui()
        self._connect_signals()
        self.refresh_status()
        QTimer.singleShot(500, self.run_preflight_checks)

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        title = QLabel(self.windowTitle())
        title.setStyleSheet("font-size: 24px; font-weight: 700;")
        layout.addWidget(title)

        grid = QGridLayout()
        self.github_label = QLabel("Checking...")
        self.repo_label = QLabel("Checking...")
        self.destination_label = QLabel(self.config.backup_destination or "No folder selected")
        self.last_backup_label = QLabel(self.config.last_successful_backup or "Never")
        self.schedule_label = QLabel(next_due_description(self.config))
        self.schedule_hint = QLabel("Choose a time when this computer is usually awake, signed in, and online.")
        self.schedule_hint.setWordWrap(True)

        grid.addWidget(QLabel("GitHub"), 0, 0)
        grid.addWidget(self.github_label, 0, 1)
        grid.addWidget(QLabel("Repositories"), 1, 0)
        grid.addWidget(self.repo_label, 1, 1)
        grid.addWidget(QLabel("Backup Destination"), 2, 0)
        grid.addWidget(self.destination_label, 2, 1)
        grid.addWidget(QLabel("Last Backup"), 3, 0)
        grid.addWidget(self.last_backup_label, 3, 1)
        grid.addWidget(QLabel("Automatic Backup"), 4, 0)
        grid.addWidget(self.schedule_label, 4, 1)
        layout.addLayout(grid)

        repo_row = QHBoxLayout()
        self.all_repos_check = QCheckBox("All Repositories (scan at backup time)")
        self.all_repos_check.setChecked(self.config.backup_scope != "selected")
        self.fill_repos_button = QPushButton("Fill With Found Repositories")
        repo_row.addWidget(self.all_repos_check)
        repo_row.addStretch(1)
        repo_row.addWidget(self.fill_repos_button)
        layout.addLayout(repo_row)

        self.repo_list_edit = QTextEdit()
        self.repo_list_edit.setPlaceholderText("Optional selected list: owner/repository, one per line.")
        self.repo_list_edit.setFixedHeight(110)
        self.repo_list_edit.setPlainText("\n".join(self.config.selected_repositories))
        self.repo_list_edit.setEnabled(self.config.backup_scope == "selected")
        self.fill_repos_button.setEnabled(self.config.backup_scope == "selected")
        layout.addWidget(self.repo_list_edit)

        buttons = QHBoxLayout()
        self.choose_button = QPushButton("Choose Folder")
        self.destination_mode = QComboBox()
        self.destination_mode.addItems([
            "Local folder",
            "Google Drive",
            "Local folder + Google Drive",
        ])
        mode_index = {"local": 0, "google_drive": 1, "both": 2}.get(self.config.destination_mode, 0)
        self.destination_mode.setCurrentIndex(mode_index)
        self.open_folder_button = QPushButton("Open Backup Folder")
        self.connect_drive_button = QPushButton("Connect Google Drive")
        self.log_button = QPushButton("View Log")
        buttons.addWidget(self.choose_button)
        buttons.addWidget(self.destination_mode)
        buttons.addWidget(self.connect_drive_button)
        buttons.addWidget(self.open_folder_button)
        buttons.addWidget(self.log_button)
        layout.addLayout(buttons)

        setup_row = QHBoxLayout()
        self.homebrew_button = QPushButton("Install Homebrew")
        self.install_tools_button = QPushButton("Install Required Tools")
        self.sign_in_button = QPushButton("Sign In To GitHub")
        setup_row.addWidget(self.homebrew_button)
        setup_row.addWidget(self.install_tools_button)
        setup_row.addWidget(self.sign_in_button)
        layout.addLayout(setup_row)

        schedule = QHBoxLayout()
        self.auto_check = QCheckBox("Weekly")
        self.auto_check.setChecked(self.config.automatic_backup)
        self.day_combo = QComboBox()
        self.day_combo.addItems(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])
        self.day_combo.setCurrentIndex(self.config.weekday)
        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("h:mm AP")
        self.time_edit.setTime(self.time_edit.time().fromString(f"{self.config.hour:02d}:{self.config.minute:02d}", "HH:mm"))
        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(1, 52)
        self.retention_spin.setValue(self.config.retention)
        schedule.addWidget(self.auto_check)
        schedule.addWidget(self.day_combo)
        schedule.addWidget(self.time_edit)
        schedule.addWidget(QLabel("Keep"))
        schedule.addWidget(self.retention_spin)
        schedule.addWidget(QLabel("backups"))
        layout.addLayout(schedule)
        layout.addWidget(self.schedule_hint)

        self.progress = QProgressBar()
        self.status_text = QLabel("Ready")
        self.status_text.setWordWrap(True)
        layout.addWidget(self.progress)
        layout.addWidget(self.status_text)

        action_row = QHBoxLayout()
        self.backup_button = QPushButton("BACK UP NOW")
        self.cancel_button = QPushButton("Cancel Backup")
        self.cancel_button.setEnabled(False)
        self.restore_button = QPushButton("Restore Help")
        self.save_button = QPushButton("Save Settings")
        action_row.addWidget(self.backup_button)
        action_row.addWidget(self.save_button)
        action_row.addWidget(self.cancel_button)
        action_row.addWidget(self.restore_button)
        layout.addLayout(action_row)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setVisible(False)
        layout.addWidget(self.log_view)
        self.setCentralWidget(root)

    def _connect_signals(self) -> None:
        self.choose_button.clicked.connect(self.choose_destination)
        self.backup_button.clicked.connect(self.start_backup)
        self.cancel_button.clicked.connect(self.request_cancel)
        self.open_folder_button.clicked.connect(self.open_backup_folder)
        self.connect_drive_button.clicked.connect(self.connect_google_drive)
        self.log_button.clicked.connect(self.toggle_log)
        self.restore_button.clicked.connect(self.show_restore_help)
        self.save_button.clicked.connect(lambda: self.save_settings())
        self.homebrew_button.clicked.connect(self.open_homebrew)
        self.install_tools_button.clicked.connect(self.install_github_tools)
        self.sign_in_button.clicked.connect(self.sign_in_to_github)
        self.fill_repos_button.clicked.connect(self.fill_found_repositories)
        self.auto_check.stateChanged.connect(lambda: self.save_settings())
        self.day_combo.currentIndexChanged.connect(lambda: self.save_settings())
        self.time_edit.timeChanged.connect(lambda: self.save_settings())
        self.retention_spin.valueChanged.connect(lambda: self.save_settings())
        self.all_repos_check.stateChanged.connect(lambda: self.save_settings())
        self.destination_mode.currentIndexChanged.connect(self.on_destination_mode_changed)
        self.repo_list_edit.textChanged.connect(lambda: self.save_settings(update_scheduler=False))
        self.signals.progress.connect(self.on_progress)
        self.signals.finished.connect(self.on_finished)
        self.signals.failed.connect(self.on_failed)

    def refresh_status(self) -> None:
        try:
            if not has_command("git"):
                self.github_label.setText("Git setup needed. Install GitHub tools.")
            user = github_username()
            repos = list_repositories(user)
            self.github_label.setText(f"Logged in as {user}")
            self._update_setup_buttons()
            self.sign_in_button.setVisible(False)
            self._update_drive_controls()
            if self.config.backup_scope == "selected":
                selected = len(self.config.selected_repositories)
                self.repo_label.setText(f"{len(repos)} found; {selected} selected")
            else:
                self.repo_label.setText(f"{len(repos)} found; backing up all")
        except Exception as exc:
            self.github_label.setText(str(exc))
            self.repo_label.setText("Unavailable")
            self._update_setup_buttons()
            self._update_drive_controls()

    def choose_destination(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Backup Destination", self.config.backup_destination or str(Path.home()))
        if folder:
            self.config.backup_destination = folder
            self.destination_label.setText(folder)
            self.save_settings()

    def save_settings(self, update_scheduler: bool = True) -> bool:
        self.config.automatic_backup = self.auto_check.isChecked()
        self.config.weekday = self.day_combo.currentIndex()
        time = self.time_edit.time()
        self.config.hour = time.hour()
        self.config.minute = time.minute()
        self.config.retention = self.retention_spin.value()
        self.config.destination_mode = ["local", "google_drive", "both"][self.destination_mode.currentIndex()]
        self.config.backup_scope = "all" if self.all_repos_check.isChecked() else "selected"
        self.config.selected_repositories = self._repo_lines()
        self.config.save()
        self.repo_list_edit.setEnabled(self.config.backup_scope == "selected")
        self.fill_repos_button.setEnabled(self.config.backup_scope == "selected")
        self.schedule_label.setText(next_due_description(self.config))
        self._update_drive_controls()
        if not update_scheduler:
            return True
        try:
            if self.config.automatic_backup:
                install_schedule(self.config)
            else:
                uninstall_schedule()
        except Exception as exc:
            self.status_text.setText(str(exc))
            QMessageBox.warning(self, "Schedule Not Saved", str(exc))
            return False
        self.refresh_status()
        return True

    def install_github_tools(self) -> None:
        if not has_command(package_manager()):
            message = "Install Homebrew first using the Install Homebrew button." if sys.platform == "darwin" else "Install App Installer from the Microsoft Store to enable winget, then try again."
            QMessageBox.warning(self, "Install Required Tools", message)
            return
        self._open_terminal_command(install_tools_command())

    def open_homebrew(self) -> None:
        QDesktopServices.openUrl(QUrl("https://brew.sh"))

    def sign_in_to_github(self) -> None:
        if not has_command("gh"):
            QMessageBox.warning(self, "Sign In To GitHub", "Install GitHub tools first, then sign in.")
            return
        self._open_terminal_command(shell_command([command_path('gh') or 'gh', "auth", "login", "--web", "--git-protocol", "https"]))

    def _update_setup_buttons(self) -> None:
        has_brew = has_command("brew") if sys.platform == "darwin" else False
        has_gh = has_command("gh")
        needs_rclone = self.config.destination_mode in {"google_drive", "both"} and not has_command("rclone")
        self.homebrew_button.setVisible(sys.platform == "darwin" and not has_brew)
        self.install_tools_button.setVisible(not has_gh or not has_command("git") or needs_rclone)
        self.sign_in_button.setVisible(has_gh)

    def run_preflight_checks(self) -> None:
        if self.preflight_prompted:
            return
        self.preflight_prompted = True
        missing_tools = [tool for tool in ["git", "gh"] if not has_command(tool)]
        if self.config.destination_mode in {"google_drive", "both"} and not has_command("rclone"):
            missing_tools.append("rclone")
        if missing_tools and has_command(package_manager()):
            answer = QMessageBox.question(
                self,
                "Preflight Setup",
                "GithubSnapshot needs a few command-line tools to run backups. Install git, gh, git-lfs, and rclone now?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.install_github_tools()
            return
        if missing_tools:
            QMessageBox.information(
                self,
                "Preflight Setup",
                "Click Install Required Tools to set up missing dependencies. On macOS, install Homebrew first if prompted. On Windows, winget requires Microsoft's App Installer.",
            )
            return
        try:
            github_username()
        except Exception:
            answer = QMessageBox.question(
                self,
                "GitHub Sign In",
                "GitHub tools are installed. Sign in to GitHub now?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.sign_in_to_github()
            return
        if self.config.destination_mode in {"google_drive", "both"} and not remote_exists(self.config.google_drive_remote):
            QMessageBox.warning(
                self,
                "Google Drive Not Connected",
                "Google Drive backup will not run until you connect Google Drive. Click Connect Google Drive and finish the sign-in window first.",
            )
            return
        if self.config.auto_run_missed_backup and is_backup_overdue(self.config):
            answer = QMessageBox.question(
                self,
                "Missed Backup",
                "The scheduled backup was missed while this computer was off, asleep, or unavailable. Run it now?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.start_backup()

    def _open_terminal_command(self, command: str) -> None:
        try:
            open_terminal(command)
        except Exception as exc:
            QMessageBox.warning(self, "Unable To Open Setup", str(exc))

    def connect_google_drive(self) -> None:
        if not has_command("rclone"):
            QMessageBox.warning(self, "Connect Google Drive", "Install required tools first. Google Drive upload uses rclone for OAuth and uploads.")
            return
        self._open_terminal_command(configure_remote_command(self.config.google_drive_remote))

    def _update_drive_controls(self) -> None:
        uses_drive = self.config.destination_mode in {"google_drive", "both"}
        self.connect_drive_button.setVisible(uses_drive)
        connected = remote_exists(self.config.google_drive_remote) if uses_drive else False
        if self.config.destination_mode == "google_drive":
            self.choose_button.setEnabled(False)
            self.open_folder_button.setEnabled(False)
            self.destination_label.setText(
                f"Google Drive: {self.config.google_drive_path}" if connected else "Google Drive not connected. Click Connect Google Drive."
            )
        elif self.config.destination_mode == "both":
            self.choose_button.setEnabled(True)
            self.open_folder_button.setEnabled(bool(self.config.backup_destination))
            local = self.config.backup_destination or "No local folder selected"
            drive = f"Google Drive: {self.config.google_drive_path}" if connected else "Google Drive not connected. Click Connect Google Drive."
            self.destination_label.setText(f"{local} + {drive}")
        else:
            self.choose_button.setEnabled(True)
            self.open_folder_button.setEnabled(bool(self.config.backup_destination))
            self.destination_label.setText(self.config.backup_destination or "No folder selected")

    def on_destination_mode_changed(self) -> None:
        self.save_settings()
        if self.config.destination_mode in {"google_drive", "both"} and not remote_exists(self.config.google_drive_remote):
            QMessageBox.warning(
                self,
                "Google Drive Not Connected",
                "Google Drive backup will not run until you connect Google Drive. Click Connect Google Drive and finish the sign-in window first.",
            )

    def _repo_lines(self) -> list[str]:
        return [
            line.strip()
            for line in self.repo_list_edit.toPlainText().splitlines()
            if line.strip()
        ]

    def fill_found_repositories(self) -> None:
        try:
            user = github_username()
            repos = list_repositories(user)
            self.repo_list_edit.setPlainText("\n".join(repo.name_with_owner for repo in repos))
            self.all_repos_check.setChecked(False)
            self.save_settings()
        except Exception as exc:
            QMessageBox.warning(self, "Repository List", str(exc))

    def start_backup(self) -> None:
        if self.save_settings() is False:
            return
        self.cancel_requested = False
        self.backup_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.progress.setValue(0)
        self.status_text.setText("Backing up repositories...")

        def worker() -> None:
            runner = BackupRunner(
                self.config,
                self.logger,
                progress_callback=lambda i, t, r, m: self.signals.progress.emit(i, t, r, m),
                cancel_callback=lambda: self.cancel_requested,
            )
            try:
                manifest = runner.run()
                self.signals.finished.emit(manifest)
            except Exception as exc:
                self.signals.failed.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def request_cancel(self) -> None:
        self.cancel_requested = True
        self.status_text.setText("Cancelling after the current repository...")

    def on_progress(self, index, total, repo: str, message: str) -> None:
        if index and total:
            self.progress.setValue(int((index - 1) / total * 100))
            self.status_text.setText(f"{index} / {total}\n{repo}\n{message}")
        else:
            self.status_text.setText(f"{repo}\n{message}")

    def on_finished(self, manifest: dict) -> None:
        self.progress.setValue(100)
        self.backup_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.last_backup_label.setText(manifest["created_at"])
        self.status_text.setText(self._completion_text(manifest))
        if manifest.get("repositories_failed", 0):
            QMessageBox.warning(self, "Backup Completed With Failures", self._completion_text(manifest))
        self.refresh_status()

    def on_failed(self, message: str) -> None:
        self.backup_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.status_text.setText(message)

    def open_backup_folder(self) -> None:
        if self.config.backup_destination:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.config.backup_destination))

    def toggle_log(self) -> None:
        self.log_view.setVisible(not self.log_view.isVisible())
        log_files = sorted(logs_dir().glob("*.log"))
        if log_files:
            self.log_view.setPlainText(log_files[-1].read_text(encoding="utf-8", errors="replace")[-12000:])

    def show_restore_help(self) -> None:
        QMessageBox.information(self, "Restore Help", RESTORE_HELP)

    def _completion_text(self, manifest: dict) -> str:
        text = (
            f"Backup complete. {manifest['repositories_successful']} successful, "
            f"{manifest['repositories_failed']} failed."
        )
        failures = [repo for repo in manifest.get("repositories", []) if repo.get("status") == "failed"]
        if not failures:
            return text
        details = "\n\nFailed:\n" + "\n".join(
            f"- {repo.get('name_with_owner') or repo.get('name')}: {repo.get('error') or 'No error recorded'}"
            for repo in failures[:8]
        )
        if len(failures) > 8:
            details += f"\n- ...and {len(failures) - 8} more. See backup_summary.txt."
        else:
            details += "\n\nSee backup_summary.txt in the snapshot folder."
        return text + details


def run_gui() -> int:
    app = QApplication([])
    window = MainWindow()
    window.show()
    return app.exec()
