
import signal
import sys
import threading

from PySide6.QtWidgets import QApplication

from core.assistant_core import AssistantCore
from gui.app_window import SkyOverlayWindow


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  

    core = AssistantCore()
    window = SkyOverlayWindow(core)
    window.show()

    worker = threading.Thread(target=core.run, daemon=True, name="AssistantCoreLoop")
    worker.start()

    def _shutdown(*_args):
        core.stop()
        app.quit()

    
    signal.signal(signal.SIGINT, _shutdown)

    exit_code = app.exec()
    core.stop()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
