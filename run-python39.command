#!/bin/zsh
cd -- "${0:A:h}" || exit 1

python39() {
    [[ -x "$1" ]] && "$1" -c 'import sys; sys.exit(not (sys.version_info[:2] == (3, 9) and sys.version_info.releaselevel == "final"))' 2>/dev/null
}

venv=.venv-python39
if ! python39 "$venv/bin/python"; then
    for candidate in /usr/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/3.9/bin/python3.9 \
        "$(command -v python3.9)" "$(command -v python3)"; do
        if python39 "$candidate"; then
            print 'Setting up Printer Queue Manager with Python 3.9…'
            "$candidate" -m venv "$venv" || exit 1
            break
        fi
    done
fi

if ! python39 "$venv/bin/python"; then
    print -u2 'Python 3.9 was not found. For Python 3.11 or newer, use run.command.'
    exit 1
fi

if ! "$venv/bin/python" -c 'from PySide6.QtWidgets import QApplication' 2>/dev/null; then
    print 'Installing PySide6 for Python 3.9…'
    "$venv/bin/python" -m pip install 'PySide6-Essentials==6.8.3' || exit 1
fi

exec "$venv/bin/python" printer_queue_manager.py
