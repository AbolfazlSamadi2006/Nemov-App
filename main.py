import sys
import traceback
import threading
from datetime import datetime
import config
from nemov.utils.logger import setup_logging, log_critical, log_error, log_info
from nemov.app import NemovApplication

def exception_hook(exctype, value, tb):
    error_msg = "".join(traceback.format_exception(exctype, value, tb))
    try:
        sys.__excepthook__(exctype, value, tb)
    except Exception:
        pass
    try:
        log_critical(f"Unhandled GUI exception: {value}", exc_info=(exctype, value, tb))
    except Exception:
        pass
    try:
        from PyQt6.QtWidgets import QApplication
        if QApplication.instance():
            from nemov.views.components.error_dialog import show_error_dialog
            show_error_dialog(
                message="متاسفانه خطای پیش‌بینی‌نشده‌ای در برنامه رخ داد. جهت پایداری نرم‌افزار، اجرای آن متوقف نشد و جزئیات در فایل لاگ خطاها ذخیره گردید.",
                technical_details=error_msg,
                title="خطای سیستم"
            )
    except Exception:
        pass

def thread_exception_hook(args):
    tb_str = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    thread_name = getattr(args.thread, "name", "UnknownThread")
    log_error(f"Unhandled exception in background thread '{thread_name}': {args.exc_value}\n{tb_str}")

def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(getattr(config, "APP_USER_MODEL_ID", "nemov.sports.management.desktop.v3"))
        except Exception:
            pass
    setup_logging()
    sys.excepthook = exception_hook
    threading.excepthook = thread_exception_hook
    log_info(f"=== Starting Nemov Application ({config.APP_VERSION}) ===")
    try:
        from nemov.utils.protocol_handler import (
            extract_deep_link_from_argv,
            try_forward_to_running_instance,
        )
        deep_link = extract_deep_link_from_argv(sys.argv)
        if deep_link and try_forward_to_running_instance(deep_link):
            log_info(f"Forwarded deep link to running Nemov instance: {deep_link}")
            sys.exit(0)
    except Exception:
        pass
    app = NemovApplication()
    sys.exit(app.run())

if __name__ == "__main__":
    main()
