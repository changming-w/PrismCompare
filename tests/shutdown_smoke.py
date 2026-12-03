"""Exercise graceful exit and the deadline for a blocked file-read worker."""
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path


def child(blocked):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from app import ApplicationShutdown, Window

    app = QApplication([])
    app.prism_shutdown = ApplicationShutdown(app)
    first = Window()
    first.show()
    second = first.new_comparison_window()
    started = threading.Event()
    release = threading.Event()

    def slow_read(cancel, progress):
        started.set()
        release.wait()

    first.submit(slow_read, 'preview')
    assert started.wait(2)

    def close_windows():
        first.close()
        assert second.isVisible() and app.prism_shutdown.deadline is None
        print('other window kept open', flush=True)
        QTimer.singleShot(50, close_last)

    def close_last():
        if not blocked:
            release.set()
        second.close()
        assert (Path(os.environ['PRISM_CONFIG_DIR']) / 'settings.ini').is_file()
        print('last window closed with preferences saved', flush=True)

    QTimer.singleShot(0, close_windows)
    result = app.exec()
    print('event loop exited normally', flush=True)
    return result


if __name__ == '__main__':
    if len(sys.argv) > 1:
        sys.exit(child(sys.argv[1] == 'blocked'))
    for scenario in ('graceful', 'blocked'):
        with tempfile.TemporaryDirectory() as temp:
            env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'PRISM_CONFIG_DIR': temp, 'TEMP': temp, 'TMP': temp}
            result = subprocess.run([sys.executable, __file__, scenario], env=env, text=True,
                                    capture_output=True, timeout=12, check=True)
            assert 'other window kept open' in result.stdout, result
            assert 'last window closed with preferences saved' in result.stdout, result
            assert ('event loop exited normally' in result.stdout) == (scenario == 'graceful'), result
            print(f'{scenario} shutdown passed')
