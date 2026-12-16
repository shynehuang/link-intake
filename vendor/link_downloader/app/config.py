import os
import sys

from link_intake.paths import data_root


def app_root():
    """程序所在目录：源码运行时为项目根目录，打包后为 exe 所在目录。只放程序文件（ffmpeg、网盘引擎等），不写数据。"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = app_root()
DATA = str(data_root())
