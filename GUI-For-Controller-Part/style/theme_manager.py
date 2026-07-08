"""
主题管理器
- 支持 light（浅色日间）/ dark（暗色夜间）两种主题
- 切换后实时应用到 QApplication
- 通过 ~/.smartarm/gui_config.yml 持久化保存
"""
import os
import yaml
from PyQt5.QtWidgets import QApplication

GUI_CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".smartarm", "gui_config.yml")


def _load_gui_config() -> dict:
    if os.path.exists(GUI_CONFIG_PATH):
        try:
            with open(GUI_CONFIG_PATH, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception:
            pass
    return {}


def _save_gui_config(cfg: dict):
    os.makedirs(os.path.dirname(GUI_CONFIG_PATH), exist_ok=True)
    with open(GUI_CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, default_flow_style=False)


class ThemeManager:
    """管理全局 QSS 主题切换"""

    THEME_DIR = os.path.dirname(os.path.abspath(__file__))
    DARK_FILE = os.path.join(THEME_DIR, "theme.qss")
    LIGHT_FILE = os.path.join(THEME_DIR, "light_theme.qss")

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
        cfg = _load_gui_config()
        mode = cfg.get("theme", "dark")
        return mode if mode in ("light", "dark") else "dark"

    @classmethod
    def _save_mode(cls, mode: str):
        cfg = _load_gui_config()
        cfg["theme"] = mode.lower()
        _save_gui_config(cfg)
