from typing import Callable, Optional

from PyQt6.QtCore import Qt, QEvent, QModelIndex, QPointF, QRect, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QApplication, QStyleOptionViewItem, QStyledItemDelegate

from nemov.utils.theme_manager import ThemeManager


class CenteredCheckboxDelegate(QStyledItemDelegate):
    """Shared lightweight delegate that paints a centered rounded checkbox in table column 0.

    Expects column-0 QTableWidgetItem to hold:
      - Qt.ItemDataRole.CheckStateRole: Qt.CheckState.Unchecked or Qt.CheckState.Checked
      - Qt.ItemDataRole.UserRole: item_id (int)
      - Qt.ItemDataRole.UserRole + 1: item_name (str)

    Items MUST NOT include Qt.ItemFlag.ItemIsUserCheckable (use only
    ItemIsEnabled | ItemIsSelectable) so Qt never renders a duplicate indicator.
    """

    toggled = pyqtSignal(int, bool)

    def __init__(self, parent=None, on_toggled: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self._on_toggled = on_toggled
        self.hover_row: int = -1
        self.hover_active: bool = False

    def _get_checkbox_rect(self, rect: QRect) -> QRect:
        size = 18
        x = rect.left() + (rect.width() - size) // 2
        y = rect.top() + (rect.height() - size) // 2
        return QRect(x, y, size, size)

    def _get_hit_rect(self, rect: QRect) -> QRect:
        size = 28
        x = rect.left() + (rect.width() - size) // 2
        y = rect.top() + (rect.height() - size) // 2
        return QRect(x, y, size, size)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        opt.checkState = Qt.CheckState.Unchecked
        opt.text = ""

        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawPrimitive(style.PrimitiveElement.PE_PanelItemViewItem, opt, painter, opt.widget)

        pal = ThemeManager.get_current_palette()
        chk_rect = self._get_checkbox_rect(option.rect)
        draw_rect = QRectF(chk_rect).adjusted(0.75, 0.75, -0.75, -0.75)

        is_checked = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        is_hovered = self.hover_row == index.row() and self.hover_active

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if is_checked:
            fill_color = QColor(pal.primary_hover if is_hovered else pal.primary)
            border_color = fill_color
            painter.setPen(QPen(border_color, 1.5, Qt.PenStyle.SolidLine))
            painter.setBrush(fill_color)
            painter.drawRoundedRect(draw_rect, 4.0, 4.0)

            check_pen = QPen(
                QColor(pal.primary_text or "#FFFFFF"),
                2.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(check_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            cx = draw_rect.left()
            cy = draw_rect.top()
            cw = draw_rect.width()
            ch = draw_rect.height()
            checkmark = QPolygonF([
                QPointF(cx + cw * 0.22, cy + ch * 0.52),
                QPointF(cx + cw * 0.42, cy + ch * 0.73),
                QPointF(cx + cw * 0.79, cy + ch * 0.29),
            ])
            painter.drawPolyline(checkmark)
        else:
            bg_hex = pal.indicator_bg or pal.input_bg
            bd_hex = pal.primary if is_hovered else (pal.indicator_border or pal.border_light or pal.border)
            painter.setPen(QPen(QColor(bd_hex), 1.5, Qt.PenStyle.SolidLine))
            painter.setBrush(QColor(bg_hex))
            painter.drawRoundedRect(draw_rect, 4.0, 4.0)

        painter.restore()

    def editorEvent(self, event: QEvent, model, option: QStyleOptionViewItem, index: QModelIndex) -> bool:
        ev_type = event.type()
        hit_rect = self._get_hit_rect(option.rect)
        pos = event.position().toPoint() if hasattr(event, "position") else None

        if ev_type == QEvent.Type.MouseMove and pos is not None:
            inside = hit_rect.contains(pos)
            r = index.row()
            if self.hover_row != r or self.hover_active != inside:
                self.hover_row = r
                self.hover_active = inside
                if option.widget:
                    option.widget.viewport().update()
            if option.widget:
                if inside:
                    option.widget.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    option.widget.viewport().unsetCursor()
            return True

        if ev_type in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            if hasattr(event, "button") and event.button() == Qt.MouseButton.LeftButton and pos is not None:
                if hit_rect.contains(pos):
                    if ev_type == QEvent.Type.MouseButtonRelease:
                        cur_state = index.data(Qt.ItemDataRole.CheckStateRole)
                        new_checked = cur_state != Qt.CheckState.Checked
                        new_state = Qt.CheckState.Checked if new_checked else Qt.CheckState.Unchecked
                        model.setData(index, new_state, Qt.ItemDataRole.CheckStateRole)
                        self.toggled.emit(index.row(), new_checked)
                        if self._on_toggled is not None:
                            self._on_toggled()
                        if option.widget:
                            option.widget.viewport().update()
                    return True

        return super().editorEvent(event, model, option, index)
