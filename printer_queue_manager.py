#!/usr/bin/env python3
"""A small macOS GUI for viewing and controlling CUPS print queues."""

from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Callable, Sequence

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)


JOB_RE = re.compile(r"^(?P<job>\S+-\d+)\s+(?P<owner>\S+)\s+(?P<size>\d+)\s+(?P<submitted>.*)$")
PRINTER_RE = re.compile(r"^printer\s+(?P<name>\S+)\s+(?P<status>.*)$")


APP_VERSION = "1.0"


class CupsError(RuntimeError):
    pass


@dataclass(frozen=True)
class Printer:
    name: str
    status: str
    is_default: bool = False


@dataclass(frozen=True)
class PrintJob:
    job_id: str
    printer: str
    owner: str
    size_bytes: int
    submitted: str


Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


def run_command(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, capture_output=True, text=True, check=False, timeout=12)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CupsError(f"Could not run {' '.join(command)}: {exc}") from exc


class CupsClient:
    def __init__(self, runner: Runner = run_command) -> None:
        self.runner = runner

    def _run(self, command: Sequence[str], allow_empty: bool = False) -> str:
        result = self.runner(command)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            empty_markers = ("no entries", "not found", "no system default", "no destinations added")
            if allow_empty and any(marker in detail.lower() for marker in empty_markers):
                return ""
            raise CupsError(detail or f"Command failed: {' '.join(command)}")
        return result.stdout

    def list_printers(self) -> list[Printer]:
        default_output = self._run(["/usr/bin/lpstat", "-d"], allow_empty=True)
        default = default_output.partition(":")[2].strip() if ":" in default_output else ""
        output = self._run(["/usr/bin/lpstat", "-p"], allow_empty=True)
        printers: list[Printer] = []
        for line in output.splitlines():
            match = PRINTER_RE.match(line.strip())
            if match:
                name = match.group("name")
                printers.append(Printer(name, match.group("status").strip(), name == default))
        return printers

    def list_jobs(self) -> list[PrintJob]:
        output = self._run(["/usr/bin/lpstat", "-o"], allow_empty=True)
        jobs: list[PrintJob] = []
        for line in output.splitlines():
            match = JOB_RE.match(line.strip())
            if not match:
                continue
            job_id = match.group("job")
            printer = job_id.rsplit("-", 1)[0]
            jobs.append(PrintJob(job_id, printer, match.group("owner"), int(match.group("size")), match.group("submitted")))
        return jobs

    def cancel_job(self, job_id: str) -> None:
        self._run(["/usr/bin/cancel", job_id])

    def cancel_all(self, printer: str) -> None:
        self._run(["/usr/bin/cancel", "-a", printer])

    def cancel_all_printers(self) -> None:
        self._run(["/usr/bin/cancel", "-a"])

    def pause_printer(self, printer: str) -> None:
        self._run(["/usr/sbin/cupsdisable", printer])

    def resume_printer(self, printer: str) -> None:
        self._run(["/usr/sbin/cupsenable", printer])


class PrinterQueueApp(QWidget):
    def __init__(self, client: CupsClient | None = None) -> None:
        super().__init__()
        self.client = client or CupsClient()
        self.events = queue.Queue()
        self.busy = False
        self.printers: list[Printer] = []
        self.jobs: list[PrintJob] = []

        self.setWindowTitle(f"Printer Queue Manager · Version {APP_VERSION}")
        self.resize(820, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        label = QLabel("&Printer:")
        self.printer_box = QComboBox()
        label.setBuddy(self.printer_box)
        self.refresh_button = QPushButton("&Refresh")
        self.refresh_button.clicked.connect(lambda: self.refresh())
        toolbar.addWidget(label)
        toolbar.addWidget(self.printer_box, 1)
        toolbar.addWidget(self.refresh_button)
        layout.addLayout(toolbar)

        self.status = QLabel("Checking printers…")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.job_counts = QLabel("All printers: checking queue…")
        self.job_counts.setStyleSheet(
            "background-color: #dbeafe; color: #1e3a8a; border-radius: 5px; padding: 5px 9px;"
        )
        self.selected_job_count = QLabel()
        self.selected_job_count.setStyleSheet(
            "background-color: #ede9fe; color: #5b21b6; border-radius: 5px; padding: 5px 9px;"
        )
        self.selected_job_count.hide()
        counts = QHBoxLayout()
        counts.addWidget(self.job_counts)
        counts.addWidget(self.selected_job_count)
        counts.addStretch()
        layout.addLayout(counts)

        self.table = QTreeWidget()
        self.table.setAccessibleName("Queued print jobs")
        self.table.setHeaderLabels(["Job", "Owner", "Size", "Submitted"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for column, width in enumerate((190, 125, 90)):
            self.table.setColumnWidth(column, width)
        layout.addWidget(self.table, 1)

        actions = QHBoxLayout()
        self.cancel_selected_button = QPushButton("Cancel Selected…")
        self.cancel_all_button = QPushButton("Clear This Queue…")
        self.cancel_all_printers_button = QPushButton("Clear All Printer Queues…")
        self.pause_button = QPushButton("Pause Printer")
        self.resume_button = QPushButton("Resume Printer")
        self.cancel_all_printers_button.setStyleSheet("""
            QPushButton {
                background-color: #b42318;
                color: white;
                border: 2px solid transparent;
                border-radius: 6px;
                padding: 4px 10px;
            }
            QPushButton:hover { background-color: #9e1e15; }
            QPushButton:pressed { background-color: #801810; }
            QPushButton:focus { border-color: white; }
            QPushButton:disabled { background-color: #efd3d0; color: #622924; }
        """)
        self.resume_button.setStyleSheet("""
            QPushButton {
                background-color: #167447;
                color: white;
                border: 2px solid transparent;
                border-radius: 6px;
                padding: 4px 10px;
            }
            QPushButton:hover { background-color: #12603b; }
            QPushButton:pressed { background-color: #0e4b2e; }
            QPushButton:focus { border-color: white; }
            QPushButton:disabled { background-color: #cfe5d9; color: #23533b; }
        """)
        self.cancel_selected_button.clicked.connect(self.cancel_selected)
        self.cancel_all_button.clicked.connect(self.cancel_all)
        self.cancel_all_printers_button.clicked.connect(self.cancel_all_printers)
        self.pause_button.clicked.connect(self.pause_printer)
        self.resume_button.clicked.connect(self.resume_printer)
        actions.addWidget(self.cancel_selected_button)
        actions.addWidget(self.cancel_all_button)
        actions.addWidget(self.cancel_all_printers_button)
        actions.addStretch()
        actions.addWidget(self.pause_button)
        actions.addWidget(self.resume_button)
        layout.addLayout(actions)

        self.footer = QLabel()
        self.footer.setTextFormat(Qt.TextFormat.PlainText)
        self.footer.setWordWrap(True)
        layout.addWidget(self.footer)
        self.printer_box.currentIndexChanged.connect(lambda: self.render_jobs())
        self.table.itemSelectionChanged.connect(self.update_controls)

        self.event_timer = QTimer(self)
        self.event_timer.timeout.connect(self.process_result)
        self.event_timer.start(50)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(lambda: self.refresh(automatic=True))
        self.refresh_timer.start(5000)
        self.refresh()

    def update_controls(self) -> None:
        ready = not self.busy and self.printer_box.currentData() is not None
        self.printer_box.setEnabled(not self.busy and self.printer_box.count() > 0)
        self.refresh_button.setEnabled(not self.busy)
        self.cancel_selected_button.setEnabled(ready and bool(self.table.selectedItems()))
        self.cancel_all_button.setEnabled(ready and self.table.topLevelItemCount() > 0)
        self.cancel_all_printers_button.setEnabled(not self.busy and bool(self.jobs))
        self.pause_button.setEnabled(ready)
        self.resume_button.setEnabled(ready)

    def start(self, label: str, action: Callable[[], None] | None = None,
              automatic: bool = False) -> None:
        if self.busy:
            return
        self.busy = True
        self.update_controls()
        if not automatic:
            self.footer.setText(label)

        def worker() -> None:
            action_error = None
            try:
                if action is not None:
                    action()
            except Exception as exc:
                action_error = str(exc)

            try:
                snapshot = self.client.list_printers(), self.client.list_jobs()
            except Exception as exc:
                self.events.put((None, action_error, str(exc), automatic))
            else:
                self.events.put((snapshot, action_error, None, automatic))

        threading.Thread(target=worker, daemon=True).start()

    def refresh(self, *, automatic: bool = False) -> None:
        self.start("Refreshing printer status…", automatic=automatic)

    def process_result(self) -> None:
        try:
            snapshot, action_error, refresh_error, automatic = self.events.get_nowait()
        except queue.Empty:
            return

        self.busy = False
        if snapshot is not None:
            self.printers, self.jobs = snapshot
            self.render_printers()
        if refresh_error:
            self.jobs = []
            self.printer_box.clear()
            self.status.setText("Printer status unavailable")
            self.job_counts.setText("All printers: queue count unavailable")
            self.update_controls()
            self.footer.setText(f"Could not refresh the queue. {refresh_error}")
        if action_error:
            self.footer.setText(f"Print operation failed. {action_error}")
        if not automatic and (action_error or refresh_error):
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Printer Queue Manager")
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.setText(action_error or f"Could not refresh the queue. {refresh_error}")
            dialog.exec()

    def render_printers(self) -> None:
        current = self.printer_box.currentData()
        selection = {item.text(0) for item in self.table.selectedItems()}
        with QSignalBlocker(self.printer_box):
            self.printer_box.clear()
            for printer in self.printers:
                label = f"{printer.name} (default)" if printer.is_default else printer.name
                self.printer_box.addItem(label, printer.name)
            index = self.printer_box.findData(current)
            if index < 0:
                index = next((i for i, printer in enumerate(self.printers) if printer.is_default), 0)
            self.printer_box.setCurrentIndex(index)
        self.render_jobs(selection=selection)

    def render_jobs(self, *, selection: set[str] | None = None) -> None:
        name = self.printer_box.currentData()
        printer = next((printer for printer in self.printers if printer.name == name), None)
        self.status.setText(printer.status if printer else "No printers found")
        with QSignalBlocker(self.table):
            self.table.clear()
            for job in self.jobs:
                if job.printer != name:
                    continue
                item = QTreeWidgetItem([job.job_id, job.owner, f"{job.size_bytes / 1024:.1f} KB", job.submitted])
                self.table.addTopLevelItem(item)
                item.setSelected(selection is not None and job.job_id in selection)
        count = self.table.topLevelItemCount()
        total = len(self.jobs)
        self.job_counts.setText(f"All printers: {total} queued job{'s' if total != 1 else ''}")
        self.selected_job_count.setVisible(printer is not None)
        if printer:
            self.selected_job_count.setText(f"Selected printer: {count} queued job{'s' if count != 1 else ''}")
        self.footer.clear()
        self.update_controls()

    def confirm_cancel(self, title: str, message: str) -> bool:
        self.refresh_timer.stop()
        try:
            return QMessageBox.question(
                self, title, message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) == QMessageBox.StandardButton.Yes
        finally:
            self.refresh_timer.start()

    def cancel_selected(self) -> None:
        ids = [item.text(0) for item in self.table.selectedItems()]
        if not ids or not self.confirm_cancel("Cancel selected jobs", f"Cancel {len(ids)} selected job(s)?"):
            return

        def cancel_jobs() -> None:
            failures = []
            for job_id in ids:
                try:
                    self.client.cancel_job(job_id)
                except CupsError as exc:
                    failures.append(f"{job_id}: {exc}")
            if failures:
                raise CupsError("\n".join(failures))

        self.start("Cancelling selected jobs…", cancel_jobs)

    def cancel_all(self) -> None:
        name = self.printer_box.currentData()
        if name and self.confirm_cancel("Cancel all jobs", f"Cancel every queued job for {name}?"):
            self.start("Cancelling all jobs…", lambda: self.client.cancel_all(name))

    def cancel_all_printers(self) -> None:
        if self.confirm_cancel(
            "Clear all printer queues",
            "Cancel every queued job across all printers? This cannot be undone.",
        ):
            self.start("Clearing all printer queues…", self.client.cancel_all_printers)

    def pause_printer(self) -> None:
        name = self.printer_box.currentData()
        if name:
            self.start("Pausing printer…", lambda: self.client.pause_printer(name))

    def resume_printer(self) -> None:
        name = self.printer_box.currentData()
        if name:
            self.start("Resuming printer…", lambda: self.client.resume_printer(name))


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("Printer Queue Manager")
    app.setApplicationVersion(APP_VERSION)
    window = PrinterQueueApp()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
