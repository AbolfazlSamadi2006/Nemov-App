import pytest
from PyQt6.QtCore import Qt


def _assert_buttons_clean(buttons):
    visible_rects = []
    for btn in buttons:
        if not btn.isVisible():
            continue
        geom = btn.geometry()
        assert geom.width() > 0, f"Button '{btn.text()}' has zero width"
        assert geom.height() >= 24, f"Button '{btn.text()}' height {geom.height()} < 24"
        for prev_text, prev_rect in visible_rects:
            assert not geom.intersects(prev_rect), (
                f"Button '{btn.text()}' ({geom}) overlaps '{prev_text}' ({prev_rect})"
            )
        visible_rects.append((btn.text(), geom))


def _assert_render_not_blank(widget, out_path):
    pm = widget.grab()
    assert pm is not None and not pm.isNull()
    assert pm.width() >= widget.width() - 2
    assert pm.height() >= widget.height() - 2
    assert pm.save(str(out_path), "PNG")
    assert out_path.exists() and out_path.stat().st_size > 0

    img = pm.toImage()
    colors = set()
    step_x = max(1, img.width() // 20)
    step_y = max(1, img.height() // 20)
    for x in range(0, img.width(), step_x):
        for y in range(0, img.height(), step_y):
            colors.add(img.pixel(x, y))
            if len(colors) > 1:
                return
    pytest.fail(f"Rendered screenshot for {widget.__class__.__name__} appears completely solid/blank")


@pytest.mark.visual
@pytest.mark.parametrize("theme_key", ["crimson_fury", "fresh_mint"])
def test_views_render_and_geometry_clean_across_themes(qtbot, main_window, tmp_path, theme_key):
    from nemov.utils.theme_manager import ThemeManager
    from nemov.views.login_view import LoginView

    ThemeManager.apply_theme(theme_key, animate=False)
    qtbot.wait(30)

    # Check LoginView separately
    login = LoginView()
    qtbot.addWidget(login)
    login.resize(1100, 760)
    login.show()
    qtbot.wait(25)
    assert login.layoutDirection() == Qt.LayoutDirection.RightToLeft
    _assert_render_not_blank(login, tmp_path / f"login_{theme_key}.png")
    login.close()

    # Check key MainWindow pages
    pages = ["dashboard", "members", "workouts", "nutrition", "sms", "backup"]
    for idx, page_id in enumerate(pages):
        main_window.switch_page(page_id)
        qtbot.wait(30)
        cur = main_window.stack.currentWidget()
        assert cur.layoutDirection() == Qt.LayoutDirection.RightToLeft
        _assert_render_not_blank(main_window, tmp_path / f"{idx}_{page_id}_{theme_key}.png")

        if page_id == "dashboard":
            _assert_buttons_clean(cur._quick_buttons)
        elif page_id == "sms":
            _assert_buttons_clean([cur.btn_buy_pkg, cur.btn_refresh_bal])
        elif page_id == "backup":
            cur.tabs.setCurrentIndex(4)
            qtbot.wait(15)
            _assert_buttons_clean([cur.btn_filter_all, cur.btn_filter_dark, cur.btn_filter_light])
