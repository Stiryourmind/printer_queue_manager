#!/bin/zsh
cd -- "${0:A:h}" || exit 1

stable_python() {
    [[ -x "$1" ]] && "$1" -c 'import sys; sys.exit(not (sys.version_info >= (3, 11) and sys.version_info.releaselevel == "final"))' 2>/dev/null
}

venv=.venv
if [[ -e "$venv" ]] && ! stable_python "$venv/bin/python"; then
    venv=.venv-pyside
fi

if ! stable_python "$venv/bin/python"; then
    for candidate in /Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11 \
        /opt/homebrew/bin/python3 /usr/local/bin/python3 \
        "$(command -v python3.11)" "$(command -v python3)"; do
        if stable_python "$candidate"; then
            print 'Setting up Printer Queue Manager…'
            "$candidate" -m venv "$venv" || exit 1
            break
        fi
    done
fi

if ! stable_python "$venv/bin/python"; then
    print -u2 'Install a stable Python 3.11 or newer, then open run.command again.'
    exit 1
fi

if ! "$venv/bin/python" -c 'from PySide6.QtWidgets import QApplication' 2>/dev/null; then
    print 'Installing PySide6 for Printer Queue Manager…'
    "$venv/bin/python" -m pip install -r requirements.txt || {
        print -u2 'PySide6 installation failed. Check the error above, then open run.command again.'
        exit 1
    }
fi

exec "$venv/bin/python" printer_queue_manager.py
