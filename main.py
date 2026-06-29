import ctypes
import sys

from PySide2.QtWidgets import QApplication

from app.view.index import BiMusicWidget

def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if sys.platform == 'win32':
        # 确保windows任务栏能正确显示图标，字符串标识符（格式：公司名.产品名.子模块.版本号）
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            '瞎忙软件开发工作室.BiMusic.BiMusic.v0.0.1')
    window = BiMusicWidget()
    window.show()
    app.exec_()


if __name__ == '__main__':
    main()