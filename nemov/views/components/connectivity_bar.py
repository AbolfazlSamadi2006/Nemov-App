"""Global Google/Telegram-style top connectivity status strip."""

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel


class ConnectivityBar(QFrame):
    """Slim global bar shown when offline and auto-dismissed 3s after reconnecting."""

    state_changed = pyqtSignal(str)  # "hidden" | "offline" | "online"

    def __init__(self, auto_hide_ms: int = 3000, parent=None):
        super().__init__(parent)
        self.setObjectName("connectivity_bar")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(28)
        self._auto_hide_ms = int(auto_hide_ms)
        self._was_offline = False
        self._state = "hidden"

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 2, 12, 2)
        layout.setSpacing(8)

        self.lbl_status = QLabel("")
        self.lbl_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.lbl_status, 1)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._on_auto_hide)

        self.setVisible(False)

    @property
    def current_state(self) -> str:
        """Returns current visual state: `'hidden'`, `'offline'`, or `'online'`."""
        return self._state

    def set_online(self, is_online: bool) -> None:
        """Transitions the connectivity bar cleanly based on live online/offline detection."""
        if not is_online:
            self._hide_timer.stop()
            self._was_offline = True
            self._state = "offline"
            self.lbl_status.setText(
                "●  اتصال اینترنت برقرار نیست! تغییرات شما ذخیره می‌شود و پس از وصل شدن اینترنت همگام‌سازی خواهد شد."
            )
            self.setStyleSheet("""
                QFrame#connectivity_bar {
                    background-color: #78350F;
                    border-bottom: 1px solid #F59E0B;
                }
                QFrame#connectivity_bar QLabel {
                    color: #FEF3C7;
                    font-size: 12px;
                    font-weight: bold;
                    background: transparent;
                }
            """)
            self.setVisible(True)
            self.state_changed.emit("offline")
            return

        if self._was_offline:
            self._was_offline = False
            self._state = "online"
            self.lbl_status.setText("✓  اتصال اینترنت برقرار شد — در حال همگام‌سازی اطلاعات...")
            self.setStyleSheet("""
                QFrame#connectivity_bar {
                    background-color: #14532D;
                    border-bottom: 1px solid #22C55E;
                }
                QFrame#connectivity_bar QLabel {
                    color: #DCFCE7;
                    font-size: 12px;
                    font-weight: bold;
                    background: transparent;
                }
            """)
            self.setVisible(True)
            self.state_changed.emit("online")
            self._hide_timer.start(self._auto_hide_ms)

    def _on_auto_hide(self) -> None:
        if self._state == "online":
            self._state = "hidden"
            self.setVisible(False)
            self.state_changed.emit("hidden")
