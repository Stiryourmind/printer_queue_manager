# Printer Queue Manager for macOS

A Python app using PySide6 Qt Widgets that shows installed printers and queued jobs. It can:

- refresh printer and queue status automatically every five seconds or on demand;
- show queued-job counts for all printers and for the selected printer;
- cancel selected jobs;
- cancel every job for one printer (with confirmation);
- clear all printer queues at once, without choosing a printer (with confirmation);
- pause or resume a printer queue.

## Run

Extract the ZIP, then double-click `run.command` in Finder. On first launch, it uses a stable Python installation to create a local virtual environment and download PySide6. The download requires internet access. Later launches reuse that environment.

To set up and run manually from Terminal with Python 3.11:

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python printer_queue_manager.py
```

The app uses the macOS CUPS tools already installed at `/usr/bin/lpstat`, `/usr/bin/cancel`, `/usr/sbin/cupsdisable`, and `/usr/sbin/cupsenable`.

## Permissions and troubleshooting

- Cancelling your own jobs normally needs no administrator access.
- Pausing/resuming a shared or managed printer may be rejected by macOS/CUPS. The app shows the exact error and does not request or store an administrator password.
- If no printer appears, add one in **System Settings → Printers & Scanners**, then click **Refresh**.
- The status refreshes after each action. Use **Refresh** whenever the printer changes outside the app.
