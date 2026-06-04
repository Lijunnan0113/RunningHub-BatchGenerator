"""
跨平台键盘输入抽象层。

Windows 使用 msvcrt (原生控制台 API)，
Unix 使用 tty + select (POSIX 终端原始模式)。
当两者都不可用时 (如管道/CI 环境)，提供安全的降级方案。
"""

import os
import sys

__all__ = ["getch", "kbhit"]

if sys.platform == "win32":
    import msvcrt

    def getch() -> bytes:
        """读取单个按键，无回显。"""
        return msvcrt.getch()

    def kbhit() -> bool:
        """检查是否有按键等待读取。"""
        return msvcrt.kbhit()

else:
    import select
    import termios
    import tty

    _fd = sys.stdin.fileno()
    _old_settings: list | None = None

    def _ensure_raw() -> None:
        global _old_settings
        if _old_settings is None:
            try:
                _old_settings = termios.tcgetattr(_fd)
                tty.setraw(_fd)
            except termios.error:
                _old_settings = None

    def _restore() -> None:
        global _old_settings
        if _old_settings is not None:
            try:
                termios.tcsetattr(_fd, termios.TCSADRAIN, _old_settings)
            except termios.error:
                pass
            _old_settings = None

    def getch() -> bytes:
        """读取单个按键，无回显 (Unix raw 模式)。"""
        try:
            _ensure_raw()
            ch = os.read(_fd, 1)
            return ch
        except (OSError, EOFError):
            return b""
        finally:
            _restore()

    def kbhit() -> bool:
        """检查是否有按键等待读取 (Unix select)。"""
        try:
            _ensure_raw()
            r, _, _ = select.select([sys.stdin], [], [], 0)
            return bool(r)
        except (OSError, ValueError):
            return False
        finally:
            _restore()
