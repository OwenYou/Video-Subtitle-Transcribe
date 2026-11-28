import sys

from PySide6.QtWidgets import QApplication

from vtt import log
from vtt.gui.main_window import MainWindow


def main():
    log.setup()
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
