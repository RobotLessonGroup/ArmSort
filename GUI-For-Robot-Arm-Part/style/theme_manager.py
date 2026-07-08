"""
主题管理器
- 支持 light（浅色日间）/ dark（暗色夜间）两种主题
- 切换后实时应用到 QApplication
- 通过文本标记持久化保存用户上次选择
"""
import os
from PyQt5.QtWidgets import QApplication


class ThemeManager:
    """管理全局 QSS 主题切换"""

    THEME_DIR = os.path.dirname(os.path.abspath(__file__))
    DARK_FILE = os.path.join(THEME_DIR, "theme.qss")
    LIGHT_FILE = os.path.join(THEME_DIR, "light_theme.qss")
    MARKER_FILE = os.path.join(THEME_DIR, ".theme_mode")

    @classmethod
    def load_stylesheet(cls, mode: str = "dark") -> str:
        """读取对应 QSS 文件内容"""
        path = cls.LIGHT_FILE if mode.lower() == "light" else cls.DARK_FILE
        if not os.path.exists(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            print(f"[ThemeManager] 加载主题失败: {e}")
            return ""

    @classmethod
    def apply(cls, mode: str, app: QApplication = None):
        """应用指定主题到整个 QApplication"""
        qss = cls.load_stylesheet(mode)
        if app is None:
            app = QApplication.instance()
        if app is not None and qss:
            app.setStyleSheet(qss)
        cls._save_mode(mode)

    @classmethod
    def toggle(cls, app: QApplication = None) -> str:
        """在 light/dark 之间切换"""
        current = cls.current_mode()
        new_mode = "light" if current == "dark" else "dark"
        cls.apply(new_mode, app)
        return new_mode

    @classmethod
    def current_mode(cls) -> str:
        """读取当前/上次保存的主题模式"""
        if os.path.exists(cls.MARKER_FILE):
            try:
                with open(cls.MARKER_FILE, "r", encoding="utf-8") as f:
                    mode = f.read().strip().lower()
                    if mode in ("light", "dark"):
                        return mode
            except Exception:
                pass
        return "dark"  # 默认暗色

    @classmethod
    def _save_mode(cls, mode: str):
        try:
            with open(cls.MARKER_FILE, "w", encoding="utf-8") as f:
                f.write(mode.lower())
        except Exception as e:
            print(f"[ThemeManager] 保存主题配置失败: {e}")
