import html
import json
import os
import re
from pathlib import Path
from urllib.parse import quote, urlsplit

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
TEMPLATES_DIR = BASE_DIR / "templates"

SHARED_FONT_CSS = (ASSETS_DIR / "shared_font.css").read_text(encoding="utf-8")
EXERCISE_TITLE_MAP = json.loads((ASSETS_DIR / "exercise_titles.json").read_text(encoding="utf-8"))
LANDING_HTML = (TEMPLATES_DIR / "landing.html").read_text(encoding="utf-8")


def format_support_phone_intl(raw_phone: str) -> tuple[tuple[str, ...], str]:
    """Formats Iranian mobile number into separated display segments (+98, 933, 642, 7711) and compact copy string (+989336427711)."""
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    digits = re.sub(r"\D", "", str(raw_phone or "").translate(trans))
    if digits.startswith("0098") and len(digits) == 14:
        digits = digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10 and digits.startswith("9"):
        return (("+98", digits[:3], digits[3:6], digits[6:10]), f"+98{digits}")
    clean = str(raw_phone or "").translate(trans).strip()
    compact = re.sub(r"\s+", "", clean)
    return ((clean,), compact)


def escape_html(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def escape_js(s) -> str:
    text = str(s if s is not None else "")
    return (
        text.replace("\\", "\\\\")
        .replace("'", "\\u0027")
        .replace('"', "\\u0022")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def resolve_exercise_title(filename: str, query_title: str = None) -> str:
    if query_title and query_title.strip():
        return query_title.strip()
    if not filename:
        return "حرکت تمرینی نِمُو"
    base = re.sub(r"\.(mp4|webm|ogg|mov|m4v|jpg|jpeg|png|webp|bmp|gif)$", "", filename, flags=re.I)
    if base in EXERCISE_TITLE_MAP:
        return EXERCISE_TITLE_MAP[base]
    # strip trailing _hash
    no_hash = re.sub(r"_[0-9a-f]{6,10}$", "", base, flags=re.I)
    if no_hash in EXERCISE_TITLE_MAP:
        return EXERCISE_TITLE_MAP[no_hash]
    clean = base.replace("_", " ").replace("-", " ").strip()
    return clean or filename


def render_login_page(error: str = None) -> str:
    error_html = f'<div class="error-alert">{escape_html(error)}</div>' if error else ""
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ورود به سرور ابری نِمُو | Nemov Cloud</title>
    <style>
        {SHARED_FONT_CSS}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background-color: #0F0F0F;
            color: #FFFFFF;
            font-family: var(--font-body);
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            padding: 16px;
            overflow-x: hidden;
        }}
        .card {{
            background-color: #1A1A1A;
            border: 1px solid #2D2D2D;
            border-top: 4px solid #8B0000;
            border-radius: 14px;
            width: 100%;
            max-width: 400px;
            padding: 36px 28px;
            box-shadow: 0 12px 30px rgba(0,0,0,0.6);
        }}
        .logo-box {{ text-align: center; margin-bottom: 24px; }}
        .logo-box h1 {{ font-family: var(--font-heading); font-size: 21px; font-weight: 800; color: #FFFFFF; margin-bottom: 6px; }}
        .logo-box p {{ font-size: 13px; color: #9CA3AF; }}
        .input-group {{ margin-bottom: 18px; }}
        .input-group label {{ display: block; font-size: 13px; font-weight: bold; color: #D1D5DB; margin-bottom: 8px; }}
        .input-group input {{
            width: 100%;
            height: 48px;
            background-color: #262626;
            border: 1px solid #3F3F46;
            border-radius: 8px;
            padding: 0 14px;
            color: #FFFFFF;
            font-size: 14px;
            font-family: var(--font-body);
            outline: none;
            transition: border-color 0.2s;
        }}
        .input-group input:focus {{ border-color: #8B0000; }}
        .btn-submit {{
            width: 100%;
            height: 48px;
            background-color: #8B0000;
            color: #FFFFFF;
            font-family: var(--font-heading);
            font-size: 16px;
            font-weight: bold;
            border: none;
            border-radius: 8px;
            cursor: pointer;
            margin-top: 10px;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: background 0.2s, transform 0.1s;
        }}
        .btn-submit:hover {{ background-color: #A91D22; }}
        .btn-submit:active {{ transform: scale(0.98); }}
        .error-alert {{ background-color: rgba(220, 38, 38, 0.15); border: 1px solid #DC2626; color: #F87171; padding: 12px 14px; border-radius: 8px; font-size: 13px; margin-bottom: 20px; text-align: center; }}
    </style>
</head>
<body>
    <div class="card">
        <div class="logo-box">
            <h1>☁️ سرور ابری نِمُو (Nemov Cloud)</h1>
            <p>ورود مدیر کل به سامانه مانیتورینگ و پیامک</p>
        </div>
        {error_html}
        <form action="/login" method="POST">
            <div class="input-group">
                <label for="username">نام کاربری ادمین</label>
                <input type="text" id="username" name="username" placeholder="نام کاربری" required autofocus>
            </div>
            <div class="input-group">
                <label for="password">رمز عبور</label>
                <input type="password" id="password" name="password" placeholder="رمز عبور" required>
            </div>
            <button type="submit" class="btn-submit">ورود به پنل مدیریت</button>
        </form>
    </div>
</body>
</html>"""


def to_fa_num(n: int) -> str:
    return f"{n:,}".translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def render_dashboard_page(
    trainers: list,
    total_size_mb: str,
    last_activity: str,
    media_list: list,
    total_media_size_mb: str,
    default_tab: str,
    origin_url: str,
    sms_list: list,
    total_sms_remaining: int,
    total_sms_sent: int,
    sms_logs: list,
    sms_recharges: list | None = None,
    media_lazy: bool = False,
    media_cached_count: int | None = None,
    sms_log_trainers: list | None = None,
    default_sms_sub: str = "accounts",
) -> str:
    norm_sms_sub = str(default_sms_sub or "accounts").strip().lower()
    if norm_sms_sub not in ("accounts", "purchases", "logs"):
        norm_sms_sub = "accounts"
    trainer_rows = []
    for idx, t in enumerate(trainers):
        phone = t.get("phone", "")
        tname = t.get("trainer_name") or "مربی ناشناس"
        bkp_confirm = f"آیا از حذف دیتابیس مربی '{tname or phone}' از سرور اطمینان دارید؟"
        trainer_rows.append(f"""
        <tr>
            <td style="color: #A1A1AA; font-family: monospace;">{idx + 1}</td>
            <td class="name-cell">{escape_html(tname)}</td>
            <td style="direction: ltr; text-align: right; font-family: monospace; color: #9CA3AF;">{escape_html(phone)}</td>
            <td><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(t.get("last_backup_shamsi", "-"))}</span></td>
            <td style="color: #60A5FA; font-weight: bold;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(t.get("file_size_mb", 0))} MB</span></td>
            <td>
                <div class="actions-group">
                    <a href="/api/backup/download/{quote(phone)}" class="btn-action btn-download" title="دریافت فایل SQLite دیتابیس مربی">📥 دانلود دیتابیس</a>
                    <button type="button" class="btn-action" style="background: #10B981; color: #FFF;" data-quick-recharge-phone="{escape_html(phone)}" data-quick-recharge-name="{escape_html(tname)}" title="شارژ سریع بسته پیامک برای این مربی">⚡ شارژ پیامک</button>
                    <form action="/api/backup/delete/{quote(phone)}" method="POST" style="display: inline;" data-confirm-msg="{escape_html(bkp_confirm)}">
                        <button type="submit" class="btn-action btn-delete" title="حذف این نسخه پشتیبان از سرور">🗑️</button>
                    </form>
                </div>
            </td>
        </tr>""")
    trainer_rows_html = "".join(trainer_rows)

    media_rows_html = ""
    if not media_lazy:
        media_rows = []
        for idx, m in enumerate(media_list):
            fn = m.get("filename", "")
            is_vid = m.get("type") == "video"
            type_badge = '<span class="badge-type badge-video">🎬 ویدیو</span>' if is_vid else '<span class="badge-type badge-image">🖼️ تصویر</span>'
            title_fa = resolve_exercise_title(fn)
            media_confirm = f"آیا از حذف کامل فایل رسانه '{fn}' از سرور اطمینان دارید؟"
            play_btn = (
                f'<a href="/video/{quote(fn)}" target="_blank" class="btn-action btn-play">▶️ پخش ویدیو</a>'
                if is_vid
                else f'<a href="/image/{quote(fn)}" target="_blank" class="btn-action btn-play">🔍 نمایش تصویر</a>'
            )
            media_rows.append(f"""
        <tr>
            <td style="color: #A1A1AA; font-family: monospace;">{idx + 1}</td>
            <td>{type_badge}</td>
            <td class="name-cell" style="max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="{escape_html(title_fa)}"><span dir="auto" style="unicode-bidi: isolate;">{escape_html(title_fa)}</span></td>
            <td class="filename-cell" style="direction: ltr; text-align: right; font-family: var(--font-latin); font-size: 11.5px; color: #9CA3AF; max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(fn)}</span></td>
            <td style="color: #A78BFA; font-weight: bold;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(m.get("file_size_mb", 0))} MB</span></td>
            <td><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(m.get("upload_shamsi", "-"))}</span></td>
            <td>
                <div class="actions-group">
                    {play_btn}
                    <button type="button" class="btn-action btn-copy" data-copy-media-url="{escape_html(m.get('url', ''))}">📋 کپی لینک</button>
                    <form action="/api/media/delete" method="POST" style="display: inline;" data-confirm-msg="{escape_html(media_confirm)}">
                        <input type="hidden" name="filename" value="{escape_html(fn)}">
                        <input type="hidden" name="type" value="{escape_html(m.get('type', 'video'))}">
                        <button type="submit" class="btn-action btn-delete">🗑️</button>
                    </form>
                </div>
            </td>
        </tr>""")
        media_rows_html = "".join(media_rows)

    sms_rows = []
    for idx, s in enumerate(sms_list):
        rem = int(s.get("remaining", 0) or 0)
        total_cred = int(s.get("total_credited", 0) or 0)
        used = int(s.get("total_used", 0) or 0)
        is_zero = rem == 0 and total_cred == 0
        if is_zero:
            status_badge = '<span class="badge-type" style="background: rgba(239, 68, 68, 0.15); color: #EF4444; border: 1px solid #EF4444;">غیرفعال / شارژ نشده</span>'
        elif rem <= 10:
            status_badge = '<span class="badge-type" style="background: rgba(245, 158, 11, 0.15); color: #F59E0B; border: 1px solid #F59E0B;">رو به اتمام ⚠️</span>'
        else:
            status_badge = '<span class="badge-type" style="background: rgba(16, 185, 129, 0.15); color: #10B981; border: 1px solid #10B981;">فعال و پر اعتبار ✅</span>'
        sms_rows.append(f"""
        <tr>
            <td style="color: #A1A1AA; font-family: monospace;">{idx + 1}</td>
            <td class="name-cell">{escape_html(s.get("trainer_name", "مربی"))}</td>
            <td style="direction: ltr; text-align: right; font-family: monospace; color: #9CA3AF;">{escape_html(s.get("phone", ""))}</td>
            <td style="color: {'#10B981' if rem > 0 else '#EF4444'}; font-weight: bold; font-size: 15px;">{to_fa_num(rem)} <span style="font-size: 11px; font-weight: normal; color: #A1A1AA;">پیامک</span></td>
            <td style="color: #60A5FA;">{to_fa_num(total_cred)}</td>
            <td style="color: #F87171;">{to_fa_num(used)}</td>
            <td style="font-size: 12px; color: #A1A1AA;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(s.get("last_recharge_shamsi", "-"))}</span></td>
            <td>{status_badge}</td>
            <td>
                <div class="actions-group">
                    <button type="button" class="btn-action" style="background: #10B981; color: #FFF;" data-quick-recharge-phone="{escape_html(s.get('phone', ''))}" data-quick-recharge-name="{escape_html(s.get('trainer_name', ''))}">➕ شارژ مجدد</button>
                </div>
            </td>
        </tr>""")
    sms_rows_html = "".join(sms_rows)

    log_rows = []
    for idx, l in enumerate(sms_logs[:50]):
        lt = l.get("type", "custom")
        if lt == "registration":
            tbadge = '<span class="badge-type" style="background: #1E3A8A; color: #93C5FD; border: 1px solid #2563EB;">ثبت‌نام شاگرد</span>'
        elif lt == "expiration_reminder":
            tbadge = '<span class="badge-type" style="background: #78350F; color: #FCD34D; border: 1px solid #D97706;">یادآوری تمدید</span>'
        elif lt == "plan_assigned":
            tbadge = '<span class="badge-type" style="background: #064E3B; color: #6EE7B7; border: 1px solid #059669;">برنامه تمرینی</span>'
        else:
            tbadge = '<span class="badge-type" style="background: #374151; color: #D1D5DB;">عمومی</span>'
        log_rows.append(f"""
        <tr>
            <td style="color: #A1A1AA; font-family: monospace;">{idx + 1}</td>
            <td class="name-cell">{escape_html(l.get("trainer_name", "مربی"))}</td>
            <td>{tbadge}</td>
            <td class="name-cell" style="font-weight: normal; color: #E4E4E7;">{escape_html(l.get("member_name", "-"))}</td>
            <td style="direction: ltr; text-align: right; font-family: monospace; color: #60A5FA;">{escape_html(l.get("recipient", ""))}</td>
            <td style="font-size: 12px; color: #A1A1AA;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(l.get("date_shamsi", "-"))}</span></td>
            <td style="font-size: 11px; color: #10B981;">{escape_html(l.get("detail", "موفق"))}</td>
        </tr>""")
    sms_logs_html = "".join(log_rows)

    sms_recharges_list = list(sms_recharges or [])
    paid_recharges = [r for r in sms_recharges_list if str(r.get("status") or "").lower() == "paid"]
    recharge_paid_count = len(paid_recharges)
    recharge_total_sms_sold = sum(int(r.get("sms_count") or 0) for r in paid_recharges)
    recharge_total_revenue_toman = sum(int(r.get("amount_toman") or 0) for r in paid_recharges)

    recharge_rows = []
    for idx, r in enumerate(sms_recharges_list):
        r_status = str(r.get("status") or "pending").lower()
        if r_status == "paid":
            r_badge = '<span class="badge-type" style="background: rgba(16, 185, 129, 0.16); color: #19E99C; border: 1px solid #10B981;">موفق</span>'
        elif r_status == "failed":
            r_badge = '<span class="badge-type" style="background: rgba(228, 51, 60, 0.16); color: #F87171; border: 1px solid #E4333C;">ناموفق</span>'
        else:
            r_badge = '<span class="badge-type" style="background: rgba(245, 158, 11, 0.16); color: #FBBF24; border: 1px solid #D97706;">در انتظار</span>'
        r_date = r.get("paid_at_shamsi") if (r_status == "paid" and r.get("paid_at_shamsi") not in (None, "", "-")) else (r.get("created_at_shamsi") or "-")
        r_track = r.get("track_id") or "-"
        r_ref = r.get("ref_id") or "-"
        recharge_rows.append(f"""
        <tr>
            <td style="color: #A1A1AA; font-family: monospace;">{idx + 1}</td>
            <td class="name-cell">{escape_html(r.get("trainer_name") or "مربی")}</td>
            <td style="direction: ltr; text-align: right; font-family: monospace; color: #9CA3AF;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(r.get("phone") or "")}</span></td>
            <td style="color: #60A5FA; font-weight: bold;">{to_fa_num(int(r.get("sms_count") or 0))} <span style="font-size: 11px; font-weight: normal; color: #A1A1AA;">پیامک</span></td>
            <td style="color: #10B981; font-weight: bold;">{to_fa_num(int(r.get("amount_toman") or 0))} <span style="font-size: 11px; font-weight: normal; color: #A1A1AA;">تومان</span></td>
            <td style="font-size: 12px; color: #A1A1AA;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(r_date)}</span></td>
            <td style="direction: ltr; text-align: right; font-family: monospace; font-size: 12px; color: #CBD5E1;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(r_track)}</span></td>
            <td style="direction: ltr; text-align: right; font-family: monospace; font-size: 12px; color: #19E99C;"><span dir="ltr" style="unicode-bidi: isolate;">{escape_html(r_ref)}</span></td>
            <td>{r_badge}</td>
        </tr>""")
    recharge_rows_html = "".join(recharge_rows)

    if media_lazy:
        media_tab_suffix = f" ({media_cached_count})" if media_cached_count is not None else ""
        media_stat_count_text = str(media_cached_count) if media_cached_count is not None else "..."
        media_stat_size_text = "..."
        media_last_date = "-"
        media_refresh_btn = '<button type="button" class="btn-action" style="background-color: #2563EB; color: #FFFFFF; min-height: 38px;" onclick="loadMediaPage(1, true)">🔄 بروزرسانی از آروان (S3)</button>'
        media_search_input = '<input type="text" id="searchMediaInput" class="search-input" placeholder="🔍 جستجو بر اساس نام حرکت یا فایل..." oninput="debouncedMediaSearch()">'
        media_body = """
                <div id="mediaTableContainer">
                    <div class="empty-state">
                        <p style="font-size: 15px;">⏳ در حال آماده‌سازی لیست رسانه‌ها...</p>
                    </div>
                </div>
                <div id="mediaPagination" class="media-pagination" style="display: none;"></div>"""
    else:
        media_tab_suffix = f" ({len(media_list)})"
        media_stat_count_text = str(len(media_list))
        media_stat_size_text = f"{total_media_size_mb} MB"
        media_last_date = media_list[0].get("upload_shamsi", "-") if media_list else "هنوز رسانه‌ای آپلود نشده"
        media_refresh_btn = '<a href="/dashboard?tab=media&refresh=1" class="btn-action" style="background-color: #2563EB; color: #FFFFFF; min-height: 38px;">🔄 بروزرسانی لیست</a>'
        media_search_input = """<input type="text" id="searchMediaInput" class="search-input" placeholder="🔍 جستجو بر اساس نام حرکت یا فایل..." onkeyup="filterTable('mediaTable', 'searchMediaInput', [2, 3])">"""
        media_body = f"""
                <div class="table-responsive">
                    <table id="mediaTable">
                        <thead><tr><th>ردیف</th><th>نوع رسانه</th><th>نام حرکت / عنوان</th><th>نام فایل</th><th>حجم</th><th>تاریخ آپلود</th><th>عملیات</th></tr></thead>
                        <tbody>{media_rows_html}</tbody>
                    </table>
                </div>""" if media_list else """
                <div class="empty-state">
                    <p style="font-size: 16px; margin-bottom: 6px;">هنوز هیچ ویدیو یا تصویری در باکت آروان آپلود نشده است.</p>
                </div>"""

    backups_body = f"""
                <div class="table-responsive">
                    <table id="trainersTable">
                        <thead><tr><th>ردیف</th><th>نام مربی</th><th>شماره تماس (شناسه)</th><th>تاریخ آخرین پشتیبان‌گیری</th><th>حجم دیتابیس</th><th>عملیات</th></tr></thead>
                        <tbody>{trainer_rows_html}</tbody>
                    </table>
                </div>""" if trainers else """
                <div class="empty-state">
                    <p style="font-size: 16px; margin-bottom: 6px;">هنوز هیچ نسخه پشتیبانی در سرور ابری ثبت نشده است.</p>
                </div>"""

    sms_body = f"""
                <div class="table-responsive">
                    <table id="smsTable">
                        <thead><tr><th>ردیف</th><th>نام مربی</th><th>شماره تماس</th><th>اعتبار باقیمانده</th><th>کل شارژشده</th><th>تعداد مصرفی</th><th>آخرین تاریخ شارژ</th><th>وضعیت</th><th>عملیات</th></tr></thead>
                        <tbody>{sms_rows_html}</tbody>
                    </table>
                </div>""" if sms_list else """
                <div class="empty-state"><p style="font-size: 16px;">هنوز هیچ مربی در سامانه پیامکی ثبت نشده است.</p></div>"""

    trainer_filter_options = ['<option value="">همه مربیان</option>']
    for tr in (sms_log_trainers or []):
        tr_phone = str(tr.get("trainer_phone") or "").strip()
        if not tr_phone:
            continue
        tr_name = str(tr.get("trainer_name") or "مربی").strip()
        tr_cnt = int(tr.get("log_count") or 0)
        trainer_filter_options.append(
            f'<option value="{escape_html(tr_phone)}">{escape_html(tr_name)} ({to_fa_num(tr_cnt)})</option>'
        )
    trainer_filter_options_html = "".join(trainer_filter_options)
    logs_body = f"""
                <div class="table-responsive">
                    <table id="smsLogsTable">
                        <thead><tr><th>ردیف</th><th>مربی فرستنده</th><th>نوع پیامک</th><th>نام شاگرد</th><th>شماره دریافت‌کننده</th><th>تاریخ و ساعت</th><th>وضعیت ارسال</th></tr></thead>
                        <tbody>{sms_logs_html}</tbody>
                    </table>
                </div>""" if sms_logs else """
                <div class="empty-state"><p style="font-size: 15px;">هنوز هیچ پیامی ارسال نشده است.</p></div>"""

    recharges_body = f"""
                <div class="table-responsive">
                    <table id="smsRechargesTable">
                        <thead><tr><th>ردیف</th><th>نام مربی</th><th>شماره موبایل</th><th>تعداد پیامک</th><th>مبلغ پرداختی (تومان)</th><th>تاریخ و ساعت شمسی</th><th>شماره پیگیری زیبال (trackId)</th><th>شماره رسید بانک (Ref ID)</th><th>وضعیت</th></tr></thead>
                        <tbody>{recharge_rows_html}</tbody>
                    </table>
                </div>""" if sms_recharges_list else """
                <div class="empty-state"><p style="font-size: 15px;">هنوز هیچ خرید آنلاین بسته‌ی پیامکی ثبت نشده است.</p></div>"""

    html_out = f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>مدیریت ابری و استودیوی رسانه - سامانه ورزشی نِمُو</title>
    <style>
        {SHARED_FONT_CSS}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{ background-color: #0F0F0F; color: #F3F4F6; font-family: var(--font-body); min-height: 100vh; display: flex; flex-direction: column; overflow-x: hidden; }}
        header {{ background-color: #18181B; border-bottom: 1px solid #27272A; padding: 14px 20px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }}
        .brand {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
        .brand h1 {{ font-family: var(--font-heading); font-size: 17px; font-weight: 800; color: #FFFFFF; }}
        .badge-live {{ background-color: rgba(16, 185, 129, 0.15); color: #10B981; border: 1px solid #10B981; padding: 3px 10px; border-radius: 9999px; font-size: 11px; font-weight: bold; font-family: var(--font-heading); }}
        .btn-logout {{ background-color: #27272A; color: #EF4444; border: 1px solid #3F3F46; padding: 8px 16px; min-height: 40px; border-radius: 6px; text-decoration: none; font-size: 13px; font-weight: bold; font-family: var(--font-heading); display: inline-flex; align-items: center; justify-content: center; transition: background 0.2s; white-space: nowrap; }}
        .btn-logout:hover {{ background-color: #DC2626; color: #FFFFFF; }}
        .container {{ max-width: 1240px; width: 100%; margin: 0 auto; padding: 20px 16px; flex: 1; }}
        .tabs-nav {{ display: flex; gap: 8px; margin-bottom: 24px; border-bottom: 2px solid #27272A; padding-bottom: 12px; overflow-x: auto; white-space: nowrap; }}
        .tab-btn {{ background-color: #18181B; color: #A1A1AA; border: 1px solid #27272A; padding: 10px 18px; min-height: 44px; border-radius: 8px; cursor: pointer; font-size: 13.5px; font-weight: bold; font-family: var(--font-heading); transition: all 0.2s; display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; flex-shrink: 0; }}
        .tab-btn:hover {{ background-color: #27272A; color: #FFFFFF; }}
        .tab-btn.active {{ background-color: #8B0000; color: #FFFFFF; border-color: #8B0000; box-shadow: 0 4px 12px rgba(139, 0, 0, 0.35); }}
        .tab-panel {{ display: none; }}
        .tab-panel.active {{ display: block; }}
        .subtabs-nav {{ background-color: #18181B; border: 1px solid #27272A; border-radius: 10px; padding: 6px; display: flex; gap: 8px; margin-bottom: 20px; overflow-x: auto; white-space: nowrap; }}
        .subtab-btn {{ background: transparent; color: #A1A1AA; min-height: 40px; padding: 9px 16px; border-radius: 8px; border: 1px solid transparent; font-family: var(--font-heading); font-size: 13px; font-weight: bold; cursor: pointer; display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; flex-shrink: 0; transition: all 0.2s; }}
        .subtab-btn:hover {{ background-color: #27272A; color: #FFFFFF; }}
        .subtab-btn.active {{ background-color: rgba(139, 0, 0, 0.25); color: #FFFFFF; border-color: #8B0000; }}
        .subtab-panel {{ display: none; }}
        .subtab-panel.active {{ display: block; }}
        .stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; margin-bottom: 24px; }}
        .stat-card {{ background-color: #18181B; border: 1px solid #27272A; border-radius: 12px; padding: 18px; display: flex; align-items: center; gap: 14px; }}
        .stat-icon {{ width: 48px; height: 48px; flex-shrink: 0; border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 22px; }}
        .icon-red {{ background-color: rgba(139, 0, 0, 0.2); color: #EF4444; border: 1px solid #8B0000; }}
        .icon-blue {{ background-color: rgba(37, 99, 235, 0.2); color: #60A5FA; border: 1px solid #2563EB; }}
        .icon-green {{ background-color: rgba(16, 185, 129, 0.2); color: #34D399; border: 1px solid #10B981; }}
        .icon-purple {{ background-color: rgba(139, 92, 246, 0.2); color: #A78BFA; border: 1px solid #8B5CF6; }}
        .stat-info h3 {{ font-family: var(--font-heading); font-size: 20px; font-weight: 800; color: #FFFFFF; margin-bottom: 2px; }}
        .stat-info p {{ font-size: 12px; color: #A1A1AA; }}
        .table-card {{ background-color: #18181B; border: 1px solid #27272A; border-radius: 12px; overflow: hidden; }}
        .table-header {{ padding: 14px 18px; border-bottom: 1px solid #27272A; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }}
        .table-header h2 {{ font-family: var(--font-heading); font-size: 15px; font-weight: bold; color: #FFFFFF; }}
        .search-input {{ background-color: #27272A; border: 1px solid #3F3F46; color: #FFFFFF; padding: 8px 14px; min-height: 38px; border-radius: 8px; font-size: 13px; font-family: var(--font-body); width: 260px; max-width: 100%; outline: none; }}
        .search-input:focus {{ border-color: #8B0000; }}
        .table-responsive {{ width: 100%; overflow-x: auto; }}
        table {{ width: 100%; min-width: 620px; border-collapse: collapse; text-align: right; font-size: 13px; }}
        th {{ background-color: #202024; color: #A1A1AA; padding: 12px 16px; font-weight: bold; border-bottom: 1px solid #27272A; white-space: nowrap; font-family: var(--font-heading); }}
        td {{ padding: 12px 16px; border-bottom: 1px solid #27272A; color: #E4E4E7; vertical-align: middle; font-family: var(--font-body); }}
        .name-cell {{ font-family: 'B Koodak', Cambria, Georgia, serif !important; font-weight: bold; color: #FFFFFF; }}
        tr:hover td {{ background-color: #202024; }}
        .badge-type {{ display: inline-block; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: bold; font-family: var(--font-heading); }}
        .badge-video {{ background-color: #1E1B4B; color: #A5B4FC; border: 1px solid #4338CA; }}
        .badge-image {{ background-color: #064E3B; color: #6EE7B7; border: 1px solid #059669; }}
        .actions-group {{ display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }}
        .btn-action {{ white-space: nowrap; flex-shrink: 0; min-height: 36px; padding: 6px 12px; border-radius: 6px; text-decoration: none; font-weight: bold; font-size: 12px; font-family: var(--font-heading); display: inline-flex; align-items: center; gap: 4px; cursor: pointer; border: none; }}
        .btn-download {{ background-color: #2563EB; color: #FFFFFF; }}
        .btn-play {{ background-color: #059669; color: #FFFFFF; min-width: 100px; justify-content: center; }}
        .btn-copy {{ background-color: #6366F1; color: #FFFFFF; min-width: 80px; justify-content: center; }}
        .btn-delete {{ background-color: #DC2626 !important; color: #FFFFFF !important; min-width: 48px; justify-content: center; }}
        .empty-state {{ padding: 45px 20px; text-align: center; color: #71717A; }}
        .media-pagination {{ padding: 14px 18px; border-top: 1px solid #27272A; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; font-size: 13px; color: #A1A1AA; }}
        .media-pagination .pg-controls {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
        .media-pagination .btn-pg {{ background-color: #27272A; color: #F3F4F6; border: 1px solid #3F3F46; min-height: 36px; padding: 6px 14px; border-radius: 6px; font-family: var(--font-heading); font-size: 12px; font-weight: bold; cursor: pointer; }}
        .media-pagination .btn-pg:hover:not(:disabled) {{ background-color: #3F3F46; }}
        .media-pagination .btn-pg:disabled {{ opacity: 0.45; cursor: not-allowed; }}
        footer {{ text-align: center; padding: 20px 16px; font-size: 12px; color: #71717A; border-top: 1px solid #27272A; }}
        .toast {{ position: fixed; bottom: 24px; left: 50%; transform: translateX(-50%); background-color: #10B981; color: #FFFFFF; padding: 12px 22px; border-radius: 8px; font-size: 13.5px; font-weight: bold; z-index: 9999; display: none; }}
        .toast.show {{ display: block; }}
    </style>
</head>
<body>
    <header>
        <div class="brand">
            <h1>☁️ سرور ابری سامانه ورزشی نِمُو (Nemov Cloud)</h1>
            <span class="badge-live">سرور ایران آنلاین 🇮🇷</span>
        </div>
        <a href="/logout" class="btn-logout">خروج از پنل</a>
    </header>
    <div class="container">
        <div class="tabs-nav">
            <button id="btnTabBackups" class="tab-btn {'active' if default_tab == 'backups' else ''}" onclick="switchTab('backups')">💾 پایگاه‌داده‌ها و بکاپ‌ها ({len(trainers)})</button>
            <button id="btnTabMedia" class="tab-btn {'active' if default_tab == 'media' else ''}" onclick="switchTab('media')">🎬 بانک رسانه‌ها و ویدیوهای حرکات{media_tab_suffix}</button>
            <button id="btnTabMessages" class="tab-btn {'active' if default_tab == 'messages' else ''}" onclick="switchTab('messages')">📱 مدیریت بسته‌های پیامکی ({len(sms_list)})</button>
        </div>
        <div id="panelBackups" class="tab-panel {'active' if default_tab == 'backups' else ''}">
            <div class="stats-grid">
                <div class="stat-card"><div class="stat-icon icon-red">👥</div><div class="stat-info"><h3>{len(trainers)}</h3><p>مربیان دارای نسخه پشتیبان</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-blue">💾</div><div class="stat-info"><h3>{total_size_mb} MB</h3><p>مجموع حجم دیتابیس‌ها در آروان</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-green">⏱️</div><div class="stat-info"><h3 style="font-size: 16px;">{escape_html(last_activity)}</h3><p>آخرین فعالیت پشتیبان‌گیری</p></div></div>
            </div>
            <div class="table-card">
                <div class="table-header">
                    <h2>📋 لیست پایگاه‌داده‌های مربیان (ArvanCloud S3)</h2>
                    <input type="text" id="searchBackupsInput" class="search-input" placeholder="🔍 جستجو بر اساس نام یا شماره..." onkeyup="filterTable('trainersTable', 'searchBackupsInput', [1, 2])">
                </div>
                {backups_body}
            </div>
        </div>
        <div id="panelMedia" class="tab-panel {'active' if default_tab == 'media' else ''}">
            <div class="stats-grid">
                <div class="stat-card"><div class="stat-icon icon-purple">🎬</div><div class="stat-info"><h3 id="mediaStatCount">{media_stat_count_text}</h3><p>تعداد کل ویدیوها و تصاویر</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-blue">📦</div><div class="stat-info"><h3 id="mediaStatSize">{media_stat_size_text}</h3><p>مجموع حجم رسانه‌ها در آروان</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-green">⏱️</div><div class="stat-info"><h3 id="mediaStatLast" style="font-size: 15px;">{escape_html(media_last_date)}</h3><p>آخرین آپلود رسانه حرکات</p></div></div>
            </div>
            <div class="table-card">
                <div class="table-header">
                    <h2>🎬 بانک ویدیوها و تصاویر آموزشی حرکات ورزشی</h2>
                    <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                        {media_refresh_btn}
                        {media_search_input}
                    </div>
                </div>
                {media_body}
            </div>
        </div>
        <div id="panelMessages" class="tab-panel {'active' if default_tab == 'messages' else ''}">
            <div class="subtabs-nav" role="tablist" aria-label="زیربخش‌های سامانه پیامکی">
                <button type="button" id="btnSmsSubAccounts" role="tab" aria-selected="{'true' if norm_sms_sub == 'accounts' else 'false'}" class="subtab-btn {'active' if norm_sms_sub == 'accounts' else ''}" onclick="switchSmsSubTab('accounts')">⚡ اعتبار و شارژ مربیان ({to_fa_num(len(sms_list))})</button>
                <button type="button" id="btnSmsSubPurchases" role="tab" aria-selected="{'true' if norm_sms_sub == 'purchases' else 'false'}" class="subtab-btn {'active' if norm_sms_sub == 'purchases' else ''}" onclick="switchSmsSubTab('purchases')">💳 خریدهای آنلاین بسته ({to_fa_num(len(sms_recharges or []))})</button>
                <button type="button" id="btnSmsSubLogs" role="tab" aria-selected="{'true' if norm_sms_sub == 'logs' else 'false'}" class="subtab-btn {'active' if norm_sms_sub == 'logs' else ''}" onclick="switchSmsSubTab('logs')">📤 گزارش پیامک‌های ارسالی ({to_fa_num(total_sms_sent)})</button>
            </div>
            <div id="smsSubPanelAccounts" class="subtab-panel {'active' if norm_sms_sub == 'accounts' else ''}">
            <div class="stats-grid">
                <div class="stat-card"><div class="stat-icon icon-green">👥</div><div class="stat-info"><h3>{len(sms_list)} نفر</h3><p>مربیان فعال در سامانه پیامک</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-blue">📩</div><div class="stat-info"><h3>{to_fa_num(total_sms_remaining)} عدد</h3><p>مجموع اعتبار باقیمانده پیامک‌ها</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-purple">📤</div><div class="stat-info"><h3>{to_fa_num(total_sms_sent)} پیامک</h3><p>کل پیامک‌های ارسال‌شده به شاگردان</p></div></div>
            </div>
            <div class="table-card" style="margin-bottom: 24px; padding: 20px;">
                <h2 style="font-family: var(--font-heading); font-size: 16px; margin-bottom: 8px;">⚡ شارژ آنلاین و فعال‌سازی بسته پیامک برای مربی</h2>
                <p style="font-size: 13px; color: #A1A1AA; margin-bottom: 18px;">پس از واریز کارت‌به‌کارت مربی، شماره موبایل و تعداد پیامک مورد نظر را تعیین و دکمه شارژ را بزنید.</p>
                <form action="/api/admin/sms/recharge" method="POST" style="display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end;">
                    <div style="flex: 1 1 160px; min-width: 140px;">
                        <label style="display: block; font-size: 12px; font-weight: bold; margin-bottom: 6px; color: #D1D5DB;">شماره موبایل مربی (شناسه)</label>
                        <input type="text" id="rechargePhone" name="phone" required placeholder="09123456789" style="width: 100%; height: 44px; padding: 0 12px; background: #27272A; border: 1px solid #3F3F46; border-radius: 6px; color: #FFFFFF; direction: ltr;">
                    </div>
                    <div style="flex: 1 1 150px; min-width: 140px;">
                        <label style="display: block; font-size: 12px; font-weight: bold; margin-bottom: 6px; color: #D1D5DB;">نام مربی</label>
                        <input type="text" id="rechargeName" name="trainer_name" placeholder="نام مربی (اختیاری)" style="width: 100%; height: 44px; padding: 0 12px; background: #27272A; border: 1px solid #3F3F46; border-radius: 6px; color: #FFFFFF;">
                    </div>
                    <div style="flex: 0.8 1 120px; min-width: 110px;">
                        <label style="display: block; font-size: 12px; font-weight: bold; margin-bottom: 6px; color: #D1D5DB;">تعداد پیامک بسته</label>
                        <input type="number" id="rechargeAmount" name="amount" min="1" value="100" required style="width: 100%; height: 44px; padding: 0 10px; background: #27272A; border: 1px solid #3F3F46; border-radius: 6px; color: #FFFFFF; text-align: center; direction: ltr;">
                    </div>
                    <div style="flex: 1.5 1 260px; min-width: 220px;">
                        <label style="display: block; font-size: 12px; font-weight: bold; margin-bottom: 6px; color: #D1D5DB;">بسته‌های سریع</label>
                        <div style="display: flex; gap: 6px; width: 100%;">
                            <button type="button" class="btn-action" style="background: #3F3F46; color: #FFF; flex: 1; height: 44px; justify-content: center;" onclick="setAmount(100)">۱۰۰ تایی</button>
                            <button type="button" class="btn-action" style="background: #3F3F46; color: #FFF; flex: 1; height: 44px; justify-content: center;" onclick="setAmount(250)">۲۵۰ تایی</button>
                            <button type="button" class="btn-action" style="background: #3F3F46; color: #FFF; flex: 1; height: 44px; justify-content: center;" onclick="setAmount(500)">۵۰۰ تایی</button>
                            <button type="button" class="btn-action" style="background: #3F3F46; color: #FFF; flex: 1; height: 44px; justify-content: center;" onclick="setAmount(1000)">۱۰۰۰ تایی</button>
                        </div>
                    </div>
                    <div style="flex: 1 1 160px; min-width: 150px;">
                        <button type="submit" class="btn-action" style="background: #10B981; color: #FFFFFF; height: 44px; width: 100%; justify-content: center;">🚀 ثبت و شارژ حساب مربی</button>
                    </div>
                </form>
            </div>
            <div class="table-card" style="margin-bottom: 24px;">
                <div class="table-header">
                    <h2>📋 لیست مربیان و وضعیت اعتبار پیامک‌ها</h2>
                    <input type="text" id="searchSmsInput" class="search-input" placeholder="🔍 جستجو بر اساس نام یا شماره مربی..." onkeyup="filterTable('smsTable', 'searchSmsInput', [1, 2])">
                </div>
                {sms_body}
            </div>
            </div>
            <div id="smsSubPanelPurchases" class="subtab-panel {'active' if norm_sms_sub == 'purchases' else ''}">
            <div class="stats-grid" style="margin-bottom: 18px;">
                <div class="stat-card"><div class="stat-icon icon-green">✅</div><div class="stat-info"><h3>{to_fa_num(recharge_paid_count)} خرید</h3><p>تعداد خریدهای موفق آنلاین پیامک</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-blue">📦</div><div class="stat-info"><h3>{to_fa_num(recharge_total_sms_sold)} پیامک</h3><p>مجموع پیامک‌های فروخته‌شده</p></div></div>
                <div class="stat-card"><div class="stat-icon icon-purple">💰</div><div class="stat-info"><h3>{to_fa_num(recharge_total_revenue_toman)} تومان</h3><p>مجموع درآمد فروش بسته پیامکی</p></div></div>
            </div>
            <div class="table-card" style="margin-bottom: 24px;">
                <div class="table-header">
                    <h2>💳 تاریخچه خریدهای آنلاین بسته‌ی پیامکی</h2>
                    <input type="text" id="searchSmsRechargesInput" class="search-input" placeholder="🔍 جستجو بر اساس نام، موبایل، trackId یا Ref ID..." onkeyup="filterTable('smsRechargesTable', 'searchSmsRechargesInput', [1, 2, 6, 7])">
                </div>
                {recharges_body}
            </div>
            </div>
            <div id="smsSubPanelLogs" class="subtab-panel {'active' if norm_sms_sub == 'logs' else ''}">
            <div class="table-card">
                <div class="table-header">
                    <h2>📤 گزارش آخرین پیامک‌های ارسالی مربیان به شاگردان</h2>
                    <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                        <select id="smsLogsTrainerFilter" class="search-input" style="min-width: 210px; cursor: pointer;" onchange="loadSmsLogsPage(1)">
                            {trainer_filter_options_html}
                        </select>
                        <input type="text" id="searchSmsLogsInput" class="search-input" placeholder="🔍 جستجوی شاگرد یا شماره" oninput="onSmsLogsSearchInput()">
                    </div>
                </div>
                <div id="smsLogsTableContainer">
                    {logs_body}
                </div>
                <div id="smsLogsPagination" class="media-pagination" style="display: none;"></div>
            </div>
            </div>
        </div>
    </div>
    <div id="toast" class="toast"></div>
    <footer>توسعه داده شده برای سامانه هوشمند مدیریت ورزشی نِمُو • میزبانی ابری ایران (Runflare + ArvanCloud) © 2026</footer>
    <script>
        var MEDIA_LAZY = {'true' if media_lazy else 'false'};
        var DEFAULT_TAB = '{escape_js(default_tab)}';
        var _currentSmsSubTab = '{escape_js(norm_sms_sub)}';
        var _mediaLoaded = false;
        var _mediaLoading = false;
        var _mediaPage = 1;
        var _mediaPerPage = 50;
        var _mediaSearchTimer = null;
        function escHtml(s) {{
            return String(s == null ? '' : s)
                .replace(/&/g, '&amp;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;');
        }}
        function debouncedMediaSearch() {{
            clearTimeout(_mediaSearchTimer);
            _mediaSearchTimer = setTimeout(function() {{
                loadMediaPage(1, false);
            }}, 250);
        }}
        function ensureMediaLoaded() {{
            if (!MEDIA_LAZY) return;
            if (!_mediaLoaded && !_mediaLoading) {{
                loadMediaPage(1, false);
            }}
        }}
        function loadMediaPage(page, forceRefresh) {{
            if (!MEDIA_LAZY) return;
            var container = document.getElementById('mediaTableContainer');
            var pagination = document.getElementById('mediaPagination');
            if (!container) return;
            var searchEl = document.getElementById('searchMediaInput');
            var q = searchEl ? (searchEl.value || '').trim() : '';
            var targetPage = Math.max(1, parseInt(page, 10) || 1);
            _mediaLoading = true;
            container.innerHTML = '<div class="empty-state"><p style="font-size: 15px;">⏳ در حال دریافت لیست رسانه‌ها از سرور...</p></div>';
            if (pagination) pagination.style.display = 'none';
            var apiUrl = '/api/admin/media?page=' + encodeURIComponent(targetPage) +
                '&per_page=' + encodeURIComponent(_mediaPerPage) +
                '&q=' + encodeURIComponent(q) +
                '&refresh=' + (forceRefresh ? '1' : '0');
            fetch(apiUrl, {{ credentials: 'same-origin' }})
                .then(function(res) {{
                    if (!res.ok) throw new Error('HTTP ' + res.status);
                    return res.json();
                }})
                .then(function(data) {{
                    _mediaLoading = false;
                    if (!data || !data.success) {{
                        throw new Error((data && data.detail) || 'خطا در دریافت لیست رسانه‌ها');
                    }}
                    _mediaLoaded = true;
                    _mediaPage = data.page || 1;
                    var tabBtn = document.getElementById('btnTabMedia');
                    if (tabBtn) {{
                        tabBtn.textContent = '🎬 بانک رسانه‌ها و ویدیوهای حرکات (' + data.total_count + ')';
                    }}
                    var elCount = document.getElementById('mediaStatCount');
                    if (elCount) elCount.textContent = String(data.total_count);
                    var elSize = document.getElementById('mediaStatSize');
                    if (elSize) elSize.textContent = String(data.total_size_mb || '0.00') + ' MB';
                    var elLast = document.getElementById('mediaStatLast');
                    if (elLast) elLast.textContent = String(data.last_upload_shamsi || '-');

                    var items = Array.isArray(data.items) ? data.items : [];
                    if (items.length === 0) {{
                        var emptyMsg = q
                            ? 'هیچ رسانه‌ای مطابق جستجوی شما یافت نشد.'
                            : 'هنوز هیچ ویدیو یا تصویری در باکت آروان آپلود نشده است.';
                        container.innerHTML = '<div class="empty-state"><p style="font-size: 15px;">' + escHtml(emptyMsg) + '</p></div>';
                        if (pagination) pagination.style.display = 'none';
                        return;
                    }}

                    var rowsHtml = '';
                    for (var i = 0; i < items.length; i++) {{
                        var m = items[i] || {{}};
                        var fn = String(m.filename || '');
                        var mtype = String(m.type || 'video');
                        var isVid = mtype === 'video';
                        var badge = isVid
                            ? '<span class="badge-type badge-video">🎬 ویدیو</span>'
                            : '<span class="badge-type badge-image">🖼️ تصویر</span>';
                        var titleFa = String(m.title_fa || fn);
                        var encodedFn = encodeURIComponent(fn);
                        var playBtn = isVid
                            ? '<a href="/video/' + encodedFn + '" target="_blank" class="btn-action btn-play">▶️ پخش ویدیو</a>'
                            : '<a href="/image/' + encodedFn + '" target="_blank" class="btn-action btn-play">🔍 نمایش تصویر</a>';
                        var confirmMsg = 'آیا از حذف کامل فایل رسانه \\'' + fn + '\\' از سرور اطمینان دارید؟';
                        rowsHtml += '<tr>' +
                            '<td style="color: #A1A1AA; font-family: monospace;">' + escHtml(m.index || (i + 1)) + '</td>' +
                            '<td>' + badge + '</td>' +
                            '<td class="name-cell" style="max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;" title="' + escHtml(titleFa) + '"><span dir="auto" style="unicode-bidi: isolate;">' + escHtml(titleFa) + '</span></td>' +
                            '<td class="filename-cell" style="direction: ltr; text-align: right; font-family: var(--font-latin); font-size: 11.5px; color: #9CA3AF; max-width: 150px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;"><span dir="ltr" style="unicode-bidi: isolate;">' + escHtml(fn) + '</span></td>' +
                            '<td style="color: #A78BFA; font-weight: bold;"><span dir="ltr" style="unicode-bidi: isolate;">' + escHtml(m.file_size_mb == null ? 0 : m.file_size_mb) + ' MB</span></td>' +
                            '<td><span dir="ltr" style="unicode-bidi: isolate;">' + escHtml(m.upload_shamsi || '-') + '</span></td>' +
                            '<td><div class="actions-group">' +
                                playBtn +
                                '<button type="button" class="btn-action btn-copy" data-copy-media-url="' + escHtml(m.url || '') + '">📋 کپی لینک</button>' +
                                '<form action="/api/media/delete" method="POST" style="display: inline;" data-confirm-msg="' + escHtml(confirmMsg) + '">' +
                                    '<input type="hidden" name="filename" value="' + escHtml(fn) + '">' +
                                    '<input type="hidden" name="type" value="' + escHtml(mtype) + '">' +
                                    '<button type="submit" class="btn-action btn-delete">🗑️</button>' +
                                '</form>' +
                            '</div></td>' +
                        '</tr>';
                    }}
                    container.innerHTML = '<div class="table-responsive"><table id="mediaTable"><thead><tr><th>ردیف</th><th>نوع رسانه</th><th>نام حرکت / عنوان</th><th>نام فایل</th><th>حجم</th><th>تاریخ آپلود</th><th>عملیات</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';

                    if (pagination) {{
                        var totalPages = Math.max(1, parseInt(data.total_pages, 10) || 1);
                        var filteredCount = parseInt(data.filtered_count, 10) || 0;
                        var firstIdx = items[0].index || 1;
                        var lastIdx = items[items.length - 1].index || items.length;
                        var prevDisabled = _mediaPage <= 1 ? ' disabled' : '';
                        var nextDisabled = _mediaPage >= totalPages ? ' disabled' : '';
                        var prevPage = Math.max(1, _mediaPage - 1);
                        var nextPage = Math.min(totalPages, _mediaPage + 1);
                        pagination.innerHTML =
                            '<span>نمایش ' + escHtml(firstIdx) + ' تا ' + escHtml(lastIdx) + ' از ' + escHtml(filteredCount) + ' مورد • صفحه ' + escHtml(_mediaPage) + ' از ' + escHtml(totalPages) + '</span>' +
                            '<div class="pg-controls">' +
                                '<button type="button" class="btn-pg"' + prevDisabled + ' onclick="loadMediaPage(1, false)">اول</button>' +
                                '<button type="button" class="btn-pg"' + prevDisabled + ' onclick="loadMediaPage(' + prevPage + ', false)">قبلی</button>' +
                                '<button type="button" class="btn-pg"' + nextDisabled + ' onclick="loadMediaPage(' + nextPage + ', false)">بعدی</button>' +
                                '<button type="button" class="btn-pg"' + nextDisabled + ' onclick="loadMediaPage(' + totalPages + ', false)">آخر</button>' +
                            '</div>';
                        pagination.style.display = 'flex';
                    }}
                }})
                .catch(function(err) {{
                    _mediaLoading = false;
                    container.innerHTML = '<div class="empty-state"><p style="font-size: 15px; color: #F87171; margin-bottom: 12px;">خطا در دریافت لیست رسانه‌ها: ' + escHtml(err && err.message ? err.message : 'نامشخص') + '</p><button type="button" class="btn-action" style="background: #2563EB; color: #FFF;" onclick="loadMediaPage(' + targetPage + ', true)">🔄 تلاش مجدد</button></div>';
                }});
        }}
        function switchSmsSubTab(sub, updateUrl) {{
            var target = (sub === 'purchases' || sub === 'logs') ? sub : 'accounts';
            _currentSmsSubTab = target;
            var btns = [
                ['accounts', 'btnSmsSubAccounts', 'smsSubPanelAccounts'],
                ['purchases', 'btnSmsSubPurchases', 'smsSubPanelPurchases'],
                ['logs', 'btnSmsSubLogs', 'smsSubPanelLogs']
            ];
            for (var i = 0; i < btns.length; i++) {{
                var key = btns[i][0];
                var b = document.getElementById(btns[i][1]);
                var p = document.getElementById(btns[i][2]);
                var isActive = (key === target);
                if (b) {{
                    b.classList.toggle('active', isActive);
                    b.setAttribute('aria-selected', isActive ? 'true' : 'false');
                }}
                if (p) {{
                    p.classList.toggle('active', isActive);
                }}
            }}
            if (updateUrl !== false && window.history && window.history.replaceState) {{
                history.replaceState(null, '', '?tab=messages&sub=' + encodeURIComponent(target));
            }}
        }}
        function switchTab(tab) {{
            document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
            if (tab === 'media') {{
                document.getElementById('btnTabMedia').classList.add('active');
                document.getElementById('panelMedia').classList.add('active');
                ensureMediaLoaded();
            }} else if (tab === 'messages') {{
                document.getElementById('btnTabMessages').classList.add('active');
                document.getElementById('panelMessages').classList.add('active');
            }} else {{
                document.getElementById('btnTabBackups').classList.add('active');
                document.getElementById('panelBackups').classList.add('active');
            }}
            if (window.history && window.history.replaceState) {{
                if (tab === 'messages') {{
                    history.replaceState(null, '', '?tab=messages&sub=' + encodeURIComponent(_currentSmsSubTab));
                }} else {{
                    history.replaceState(null, '', '?tab=' + tab);
                }}
            }}
        }}
        var _smsLogsPage = 1;
        var _smsLogsPerPage = 50;
        var _smsLogsSearchTimer = null;
        var _hasInitialSmsLogs = {'true' if sms_logs else 'false'};
        var _initialSmsLogsCount = {len(sms_logs or [])};
        function onSmsLogsSearchInput() {{
            clearTimeout(_smsLogsSearchTimer);
            _smsLogsSearchTimer = setTimeout(function() {{
                loadSmsLogsPage(1);
            }}, 250);
        }}
        function _smsTypeBadgeHtml(lt) {{
            if (lt === 'registration') {{
                return '<span class="badge-type" style="background: #1E3A8A; color: #93C5FD; border: 1px solid #2563EB;">ثبت‌نام شاگرد</span>';
            }} else if (lt === 'expiration_reminder') {{
                return '<span class="badge-type" style="background: #78350F; color: #FCD34D; border: 1px solid #D97706;">یادآوری تمدید</span>';
            }} else if (lt === 'plan_assigned') {{
                return '<span class="badge-type" style="background: #064E3B; color: #6EE7B7; border: 1px solid #059669;">برنامه تمرینی</span>';
            }}
            return '<span class="badge-type" style="background: #374151; color: #D1D5DB;">عمومی</span>';
        }}
        function loadSmsLogsPage(page) {{
            var container = document.getElementById('smsLogsTableContainer');
            var pagination = document.getElementById('smsLogsPagination');
            if (!container) return;
            var sel = document.getElementById('smsLogsTrainerFilter');
            var inp = document.getElementById('searchSmsLogsInput');
            var tp = sel ? (sel.value || '').trim() : '';
            var q = inp ? (inp.value || '').trim() : '';
            var targetPage = Math.max(1, parseInt(page, 10) || 1);
            container.innerHTML = '<div class="empty-state"><p style="font-size: 15px;">⏳ در حال دریافت گزارش پیامک‌ها...</p></div>';
            if (pagination) pagination.style.display = 'none';
            var apiUrl = '/api/admin/sms-logs?trainer_phone=' + encodeURIComponent(tp) +
                '&q=' + encodeURIComponent(q) +
                '&page=' + encodeURIComponent(targetPage) +
                '&per_page=' + encodeURIComponent(_smsLogsPerPage);
            fetch(apiUrl, {{ credentials: 'same-origin' }})
                .then(function(res) {{
                    if (!res.ok) throw new Error('HTTP ' + res.status);
                    return res.json();
                }})
                .then(function(data) {{
                    if (!data || !data.success) {{
                        throw new Error((data && data.detail) || 'خطا در دریافت گزارش پیامک‌ها');
                    }}
                    _smsLogsPage = data.page || 1;
                    var items = Array.isArray(data.items) ? data.items : [];
                    if (items.length === 0) {{
                        var emptyMsg = (tp || q)
                            ? 'هیچ پیامکی مطابق فیلتر انتخاب‌شده یافت نشد.'
                            : 'هنوز هیچ پیامی ارسال نشده است.';
                        container.innerHTML = '<div class="empty-state"><p style="font-size: 15px;">' + escHtml(emptyMsg) + '</p></div>';
                        if (pagination) pagination.style.display = 'none';
                        return;
                    }}
                    var rowsHtml = '';
                    for (var i = 0; i < items.length; i++) {{
                        var l = items[i] || {{}};
                        rowsHtml += '<tr>' +
                            '<td style="color: #A1A1AA; font-family: monospace;">' + escHtml(l.index || (i + 1)) + '</td>' +
                            '<td class="name-cell">' + escHtml(l.trainer_name || 'مربی') + '</td>' +
                            '<td>' + _smsTypeBadgeHtml(String(l.type || 'custom')) + '</td>' +
                            '<td class="name-cell" style="font-weight: normal; color: #E4E4E7;">' + escHtml(l.member_name || '-') + '</td>' +
                            '<td style="direction: ltr; text-align: right; font-family: monospace; color: #60A5FA;">' + escHtml(l.recipient || '') + '</td>' +
                            '<td style="font-size: 12px; color: #A1A1AA;"><span dir="ltr" style="unicode-bidi: isolate;">' + escHtml(l.date_shamsi || '-') + '</span></td>' +
                            '<td style="font-size: 11px; color: #10B981;">' + escHtml(l.detail || 'موفق') + '</td>' +
                        '</tr>';
                    }}
                    container.innerHTML = '<div class="table-responsive"><table id="smsLogsTable"><thead><tr><th>ردیف</th><th>مربی فرستنده</th><th>نوع پیامک</th><th>نام شاگرد</th><th>شماره دریافت‌کننده</th><th>تاریخ و ساعت</th><th>وضعیت ارسال</th></tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
                    if (pagination) {{
                        var totalPages = Math.max(1, parseInt(data.total_pages, 10) || 1);
                        var filteredCount = parseInt(data.filtered_count, 10) || 0;
                        var firstIdx = items[0].index || 1;
                        var lastIdx = items[items.length - 1].index || items.length;
                        var prevDisabled = _smsLogsPage <= 1 ? ' disabled' : '';
                        var nextDisabled = _smsLogsPage >= totalPages ? ' disabled' : '';
                        var prevPage = Math.max(1, _smsLogsPage - 1);
                        var nextPage = Math.min(totalPages, _smsLogsPage + 1);
                        pagination.innerHTML =
                            '<span>نمایش ' + escHtml(firstIdx) + ' تا ' + escHtml(lastIdx) + ' از ' + escHtml(filteredCount) + ' مورد • صفحه ' + escHtml(_smsLogsPage) + ' از ' + escHtml(totalPages) + '</span>' +
                            '<div class="pg-controls">' +
                                '<button type="button" class="btn-pg"' + prevDisabled + ' onclick="loadSmsLogsPage(1)">اول</button>' +
                                '<button type="button" class="btn-pg"' + prevDisabled + ' onclick="loadSmsLogsPage(' + prevPage + ')">قبلی</button>' +
                                '<button type="button" class="btn-pg"' + nextDisabled + ' onclick="loadSmsLogsPage(' + nextPage + ')">بعدی</button>' +
                                '<button type="button" class="btn-pg"' + nextDisabled + ' onclick="loadSmsLogsPage(' + totalPages + ')">آخر</button>' +
                            '</div>';
                        pagination.style.display = 'flex';
                    }}
                }})
                .catch(function(err) {{
                    container.innerHTML = '<div class="empty-state"><p style="font-size: 15px; color: #F87171; margin-bottom: 12px;">خطا در دریافت گزارش پیامک‌ها: ' + escHtml(err && err.message ? err.message : 'نامشخص') + '</p><button type="button" class="btn-action" style="background: #2563EB; color: #FFF;" onclick="loadSmsLogsPage(' + targetPage + ')">🔄 تلاش مجدد</button></div>';
                }});
        }}
        document.addEventListener('DOMContentLoaded', function() {{
            if (MEDIA_LAZY && DEFAULT_TAB === 'media') {{
                ensureMediaLoaded();
            }}
            if (_hasInitialSmsLogs) {{
                var pg = document.getElementById('smsLogsPagination');
                if (pg) {{
                    var btnState = _initialSmsLogsCount >= _smsLogsPerPage ? '' : ' disabled';
                    pg.innerHTML =
                        '<span>نمایش 1 تا ' + escHtml(_initialSmsLogsCount) + ' از آخرین پیامک‌ها</span>' +
                        '<div class="pg-controls">' +
                            '<button type="button" class="btn-pg" disabled onclick="loadSmsLogsPage(1)">اول</button>' +
                            '<button type="button" class="btn-pg" disabled onclick="loadSmsLogsPage(1)">قبلی</button>' +
                            '<button type="button" class="btn-pg"' + btnState + ' onclick="loadSmsLogsPage(2)">بعدی</button>' +
                            '<button type="button" class="btn-pg"' + btnState + ' onclick="loadSmsLogsPage(999999)">آخر</button>' +
                        '</div>';
                    pg.style.display = 'flex';
                }}
            }}
        }});
        function setAmount(num) {{ document.getElementById('rechargeAmount').value = num; }}
        function quickFillRecharge(phone, name) {{
            document.getElementById('rechargePhone').value = phone;
            document.getElementById('rechargeName').value = name;
            switchTab('messages');
            switchSmsSubTab('accounts');
            var phoneEl = document.getElementById('rechargePhone');
            if (phoneEl && phoneEl.scrollIntoView) {{
                phoneEl.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
            }}
            document.getElementById('rechargeAmount').focus();
        }}
        function copyMediaLink(url) {{
            if (navigator.clipboard && navigator.clipboard.writeText) {{ navigator.clipboard.writeText(url).then(showToast); }}
            else {{ var ta = document.createElement('textarea'); ta.value = url; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); document.body.removeChild(ta); showToast(); }}
        }}
        function showToast() {{
            var t = document.getElementById('toast');
            t.textContent = '✅ لینک مستقیم رسانه با موفقیت در کلیپ‌بورد کپی شد!';
            t.className = 'toast show';
            setTimeout(function() {{ t.className = 'toast'; }}, 3000);
        }}
        function filterTable(tableId, inputId, colIndices) {{
            var input = document.getElementById(inputId);
            var filter = input.value.toLowerCase();
            var table = document.getElementById(tableId);
            if (!table) return;
            var tr = table.getElementsByTagName("tr");
            for (var i = 1; i < tr.length; i++) {{
                var matched = false;
                for (var j = 0; j < colIndices.length; j++) {{
                    var td = tr[i].getElementsByTagName("td")[colIndices[j]];
                    if (td) {{
                        var text = td.textContent || td.innerText;
                        if (text.toLowerCase().indexOf(filter) > -1) {{ matched = true; break; }}
                    }}
                }}
                tr[i].style.display = matched ? "" : "none";
            }}
        }}
        document.addEventListener('click', function(ev) {{
            var target = ev.target && ev.target.closest ? ev.target.closest('[data-quick-recharge-phone],[data-copy-media-url]') : null;
            if (!target) return;
            if (target.hasAttribute('data-quick-recharge-phone')) {{
                quickFillRecharge(
                    target.getAttribute('data-quick-recharge-phone') || '',
                    target.getAttribute('data-quick-recharge-name') || ''
                );
            }} else if (target.hasAttribute('data-copy-media-url')) {{
                copyMediaLink(target.getAttribute('data-copy-media-url') || '');
            }}
        }});
        document.addEventListener('submit', function(ev) {{
            var form = ev.target;
            if (form && form.hasAttribute && form.hasAttribute('data-confirm-msg')) {{
                if (!confirm(form.getAttribute('data-confirm-msg') || '')) {{
                    ev.preventDefault();
                }}
            }}
        }});
    </script>
</body>
</html>"""
    return re.sub(
        r"(<script>)(.*?)(</script>)",
        lambda m: m.group(1) + "\n".join(line.strip() for line in m.group(2).splitlines() if line.strip()) + m.group(3),
        html_out,
        count=1,
        flags=re.DOTALL,
    )


def _build_preconnect_links(url: str) -> str:
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    if scheme in ("http", "https") and parts.netloc:
        safe_origin = escape_html(f"{scheme}://{parts.netloc}")
        return (
            f'<link rel="preconnect" href="{safe_origin}" crossorigin>\n'
            f'    <link rel="dns-prefetch" href="{safe_origin}">'
        )
    return ""


def render_video_player(title: str, stream_url: str, filename: str) -> str:
    safe_title = escape_html(title or "حرکت تمرینی نِمُو")
    safe_url = escape_html(stream_url)
    origin_links = _build_preconnect_links(stream_url)
    origin_block = f"\n    {origin_links}" if origin_links else ""
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">{origin_block}
    <title>{safe_title} | راهنمای اجرای حرکت</title>
    <style>
        {SHARED_FONT_CSS}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{ background-color: #0b0c0e; color: #ffffff; font-family: var(--font-body); display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 100vh; padding: 16px; }}
        .player-container {{ width: 100%; max-width: 780px; background: #14161b; border-radius: 18px; border: 1px solid #232730; box-shadow: 0 20px 50px rgba(0,0,0,0.85); overflow: hidden; display: flex; flex-direction: column; }}
        .player-header {{ padding: 14px 20px; background: linear-gradient(135deg, #1d212b, #121419); border-bottom: 1px solid #282d38; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }}
        .header-title-box h1 {{ font-family: var(--font-heading); font-size: 16.5px; font-weight: 800; color: #ffffff; margin-bottom: 2px; }}
        .header-title-box p {{ font-size: 11.5px; color: #9ba3af; }}
        .gym-badge {{ background: linear-gradient(135deg, #A91D22, #7a1418); color: #ffffff; font-family: var(--font-heading); font-size: 11px; font-weight: bold; padding: 5px 12px; border-radius: 20px; }}
        .video-box {{ position: relative; width: 100%; background-color: #000000; display: flex; align-items: center; justify-content: center; min-height: 320px; }}
        video {{ width: 100%; height: auto; max-height: 75vh; min-height: 280px; display: block; outline: none; background-color: #000000; object-fit: contain; }}
        .video-overlay {{ position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; background: rgba(0, 0, 0, 0.58); color: #f3f4f6; font-size: 13.5px; font-family: var(--font-body); pointer-events: none; transition: opacity 0.2s ease; z-index: 2; }}
        .video-overlay.is-hidden {{ opacity: 0; visibility: hidden; }}
        .video-overlay--error {{ background: rgba(11, 12, 14, 0.92); pointer-events: auto; z-index: 3; }}
        .video-spinner {{ width: 38px; height: 38px; border: 3px solid rgba(255, 255, 255, 0.2); border-top-color: #ef4444; border-radius: 50%; animation: nemovSpin 0.8s linear infinite; }}
        .retry-btn {{ background: #A91D22; color: #ffffff; border: 1px solid #dc2626; border-radius: 8px; padding: 8px 18px; font-family: var(--font-heading); font-size: 12.5px; font-weight: bold; cursor: pointer; }}
        .retry-btn:hover {{ background: #c1252b; }}
        @keyframes nemovSpin {{ to {{ transform: rotate(360deg); }} }}
        .player-footer {{ padding: 12px 20px; background: #101217; border-top: 1px solid #232730; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; font-size: 12px; color: #8b92a0; }}
        .player-footer span {{ color: #A91D22; font-weight: bold; }}
        .download-btn {{ display: inline-flex; align-items: center; gap: 6px; background: #1e232d; color: #60a5fa; border: 1px solid #2f3644; padding: 5px 12px; border-radius: 8px; text-decoration: none; font-size: 11.5px; }}
    </style>
</head>
<body>
    <div class="player-container">
        <div class="player-header">
            <div class="header-title-box"><h1>🎬 {safe_title}</h1><p>پخش اختصاصی حرکت بدنسازی (بدون فیلترشکن)</p></div>
            <div class="gym-badge">سامانه ورزشی نِمُو</div>
        </div>
        <div class="video-box">
            <video id="gymVideo" playsinline preload="auto" loop controls autoplay muted>
                <source src="{safe_url}" type="video/mp4">
            </video>
            <div id="videoLoader" class="video-overlay" role="status" aria-live="polite">
                <div class="video-spinner" aria-hidden="true"></div>
                <span>در حال بارگذاری ویدیو</span>
            </div>
            <div id="videoError" class="video-overlay video-overlay--error is-hidden" role="alert">
                <p>خطا در بارگذاری ویدیو</p>
                <button type="button" id="videoRetryBtn" class="retry-btn">تلاش مجدد</button>
            </div>
        </div>
        <div class="player-footer">
            <div>طراحی شده برای ورزشکاران • <span>سامانه ورزشی نِمُو</span></div>
            <a class="download-btn" href="{safe_url}" download="{safe_title}.mp4">دانلود مستقیم ویدیو 📥</a>
        </div>
    </div>
    <script>
        (function() {{
            var video = document.getElementById('gymVideo');
            var loader = document.getElementById('videoLoader');
            var errBox = document.getElementById('videoError');
            var retryBtn = document.getElementById('videoRetryBtn');
            var source = video ? video.querySelector('source') : null;
            if (!video || !loader || !errBox) return;
            function hideLoader() {{ loader.classList.add('is-hidden'); }}
            function showLoader() {{ loader.classList.remove('is-hidden'); }}
            function showError() {{ hideLoader(); errBox.classList.remove('is-hidden'); }}
            function hideError() {{ errBox.classList.add('is-hidden'); }}
            function onReady() {{ hideError(); hideLoader(); }}
            if (video.readyState >= 2) {{ onReady(); }}
            video.addEventListener('loadeddata', onReady);
            video.addEventListener('canplay', onReady);
            video.addEventListener('playing', onReady);
            video.addEventListener('waiting', function() {{
                if (errBox.classList.contains('is-hidden')) showLoader();
            }});
            video.addEventListener('error', showError);
            if (source) {{ source.addEventListener('error', showError); }}
            if (retryBtn) {{
                retryBtn.addEventListener('click', function() {{
                    hideError();
                    showLoader();
                    video.load();
                    var p = video.play();
                    if (p && typeof p.catch === 'function') {{ p.catch(function() {{}}); }}
                }});
            }}
        }})();
    </script>
</body>
</html>"""


def render_image_viewer(title: str, image_url: str) -> str:
    safe_title = escape_html(title)
    safe_url = escape_html(image_url)
    origin_links = _build_preconnect_links(image_url)
    origin_block = f"\n    {origin_links}" if origin_links else ""
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">{origin_block}
    <title>{safe_title} | سامانه ورزشی نِمُو</title>
    <style>
        {SHARED_FONT_CSS}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{ background-color: #0d0d0d; color: #ffffff; font-family: var(--font-body); display: flex; align-items: center; justify-content: center; min-height: 100vh; padding: 16px; }}
        .viewer-container {{ width: 100%; max-width: 680px; background: #181818; border: 1px solid #282828; border-radius: 14px; overflow: hidden; display: flex; flex-direction: column; }}
        .viewer-header {{ padding: 14px 18px; background: #141414; border-bottom: 1px solid #242424; display: flex; align-items: center; justify-content: space-between; }}
        .image-box {{ background: #0F0F0F; display: flex; align-items: center; justify-content: center; padding: 10px; }}
        .image-box img {{ max-width: 100%; max-height: 72vh; object-fit: contain; border-radius: 8px; }}
        .viewer-footer {{ padding: 12px 18px; background: #141414; border-top: 1px solid #242424; display: flex; align-items: center; justify-content: space-between; font-size: 12px; color: #777; }}
        .gym-badge {{ background: #8B0000; color: #fff; padding: 4px 10px; border-radius: 20px; font-size: 11px; font-weight: bold; }}
    </style>
</head>
<body>
    <div class="viewer-container">
        <div class="viewer-header"><div><h1 style="font-size:16px;">🖼️ {safe_title}</h1></div><div class="gym-badge">سامانه ورزشی نِمُو</div></div>
        <div class="image-box"><img src="{safe_url}" alt="{safe_title}" loading="lazy" /></div>
        <div class="viewer-footer"><div>برنامه تمرینی اختصاصی • سامانه ورزشی نِمُو</div><a href="{safe_url}" style="color:#60a5fa;text-decoration:none;" download>دریافت تصویر 📥</a></div>
    </div>
</body>
</html>"""


def render_not_found_page(title: str = "رسانه یافت نشد", msg: str = "فایل درخواستی در مخزن سرور موجود نیست.") -> str:
    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>{escape_html(title)}</title>
<style>{SHARED_FONT_CSS} body {{ background:#0F0F0F; color:#fff; font-family:var(--font-body); display:flex; align-items:center; justify-content:center; min-height:100vh; text-align:center; }} .box {{ background:#1A1A1A; border:1px solid #333; padding:30px; border-radius:12px; max-width:380px; }} h2 {{ color:#DC2626; margin-bottom:10px; }}</style>
</head><body><div class="box"><h2>⚠️ {escape_html(title)}</h2><p>{escape_html(msg)}</p></div></body></html>"""


def _render_enamad_seal_html() -> str:
    enamad_id = os.environ.get("ENAMAD_ID", "").strip()
    enamad_code = os.environ.get("ENAMAD_CODE", "").strip()
    if enamad_id and enamad_code:
        eid = escape_html(enamad_id)
        ecode = escape_html(enamad_code)
        return (
            f'<a referrerpolicy="origin" target="_blank" '
            f'href="https://trustseal.enamad.ir/?id={eid}&amp;Code={ecode}" '
            f'class="enamad-seal-card" title="نماد اعتماد الکترونیکی">'
            f'<img referrerpolicy="origin" loading="lazy" decoding="async" '
            f'src="https://trustseal.enamad.ir/logo.aspx?id={eid}&amp;Code={ecode}" '
            f'alt="نماد اعتماد الکترونیکی اینماد" style="cursor:pointer" code="{ecode}" />'
            f"</a>"
        )
    return (
        '<div class="enamad-seal-card enamad-placeholder" id="enamad-seal-placeholder">'
        '<div style="font-size:12.5px;font-weight:800;color:#86EFAC;margin-bottom:4px;">🛡️ ضمانت اصالت و امنیت نِمو</div>'
        '<div style="font-size:11px;color:#CBD5E1;line-height:1.6;">اتصال امن SSL • ضمانت فنی ۷ روزه<br>پشتیبانی پاسخ‌گو همه‌روزه ۹ تا ۲۱</div>'
        "</div>"
    )


def _build_live_plan_map(live_plans: list[dict] | None) -> tuple[dict, list[int]]:
    """Builds compact `{tier: {period: {price, days, disc, badge, max_devices}}}` map and positive prices list."""
    valid_tiers = ("bronze", "silver", "gold")
    valid_periods = ("monthly", "quarterly", "semiannual", "annual")
    plan_map: dict[str, dict[str, dict]] = {}
    all_prices: list[int] = []
    if not isinstance(live_plans, list):
        return plan_map, all_prices

    for plan in live_plans:
        if not isinstance(plan, dict):
            continue
        code = str(plan.get("code") or "").strip().lower()
        if code not in valid_tiers:
            continue
        max_dev = plan.get("max_devices")
        tier_map: dict[str, dict] = {}
        for pr in plan.get("prices") or []:
            if not isinstance(pr, dict):
                continue
            pcode = str(pr.get("period_code") or "").strip().lower()
            if pcode not in valid_periods:
                continue
            try:
                price_val = int(pr.get("price_toman") or 0)
                days_val = int(pr.get("duration_days") or 30)
                disc_val = int(pr.get("discount_percent") or 0)
            except (TypeError, ValueError):
                continue
            if price_val <= 0:
                continue
            entry = {
                "price": price_val,
                "days": max(1, days_val),
                "disc": max(0, disc_val),
                "badge": str(pr.get("badge_text") or ""),
            }
            if max_dev is not None:
                try:
                    entry["max_devices"] = int(max_dev)
                except (TypeError, ValueError):
                    pass
            tier_map[pcode] = entry
            all_prices.append(price_val)
        if tier_map:
            plan_map[code] = tier_map
    return plan_map, all_prices


def _safe_inline_json(obj) -> str:
    """Serializes JSON safely for embedding inside HTML <script> tags."""
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_landing_page(live_plans: list[dict] | None = None) -> str:
    """Renders nemovapp.ir main landing page with dynamic lazy eNAMAD and live license pricing."""
    html_out = LANDING_HTML.replace("<!-- ENAMAD_SEAL_SLOT -->", _render_enamad_seal_html())
    plan_map, all_prices = _build_live_plan_map(live_plans)

    if plan_map and all_prices:
        # 1. SSR monthly prices (zero flicker on first paint)
        for tier in ("bronze", "silver", "gold"):
            monthly = (plan_map.get(tier) or {}).get("monthly")
            if monthly and monthly.get("price", 0) > 0:
                fa_price = to_fa_num(int(monthly["price"]))
                html_out = re.sub(
                    rf'(<span[^>]*id="lp-price-{tier}"[^>]*>)([^<]*)(</span>)',
                    lambda m, fp=fa_price: f"{m.group(1)}{fp}{m.group(3)}",
                    html_out,
                    count=1,
                )

        # 2. JSON-LD lowPrice / highPrice in Rials
        low_rial = str(min(all_prices) * 10)
        high_rial = str(max(all_prices) * 10)
        html_out = re.sub(
            r'("lowPrice"\s*:\s*")([^"]*)(")',
            lambda m: f"{m.group(1)}{low_rial}{m.group(3)}",
            html_out,
            count=1,
        )
        html_out = re.sub(
            r'("highPrice"\s*:\s*")([^"]*)(")',
            lambda m: f"{m.group(1)}{high_rial}{m.group(3)}",
            html_out,
            count=1,
        )

        # 3. Hydrate client JS PLAN_DATA cleanly
        inject_js = f"window.__NEMOV_LIVE_PLANS__ = {_safe_inline_json(plan_map)};"
        html_out = html_out.replace("/* LIVE_PLAN_DATA_SLOT */", inject_js, 1)
    else:
        html_out = html_out.replace("/* LIVE_PLAN_DATA_SLOT */", "", 1)

    return html_out


def render_legal_page(page_key: str) -> str:
    """Renders eNAMAD-compliant legal/support pages (/about, /terms, /privacy, /refund, /contact)."""
    support_phone = os.environ.get("SUPPORT_PHONE", "09336427711").strip() or "09336427711"
    phone_parts, support_phone_compact = format_support_phone_intl(support_phone)
    phone_parts_html = "".join(f"<span>{escape_html(part)}</span>" for part in phone_parts)
    support_email = os.environ.get("SUPPORT_EMAIL", "support@nemovapp.ir").strip() or "support@nemovapp.ir"
    support_tg = os.environ.get("SUPPORT_TELEGRAM", "https://t.me/AqaSamadi").strip() or "https://t.me/AqaSamadi"
    support_address = (
        os.environ.get("SUPPORT_ADDRESS", "مازندران، قائمشهر، خیابان بابل").strip()
        or "مازندران، قائمشهر، خیابان بابل"
    )
    raw_postal = os.environ.get("SUPPORT_POSTAL_CODE", "4765935158").strip() or "4765935158"
    support_postal = raw_postal.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))

    pages: dict[str, tuple[str, str]] = {
        "about": (
            "درباره ما و اطلاعات رسمی نِمو",
            f"""
            <h1>درباره نرم‌افزار مدیریت ورزشی نِمو (Nemov)</h1>
            <p class="lead">نِمو یک نرم‌افزار تخصصی دسکتاپ برای مدیریت باشگاه‌های بدنسازی، مربیان حرفه‌ای، طراحی هوشمند برنامه تمرینی و رژیم غذایی، ارزیابی فیزیک و BMR، حسابداری شهریه و سامانه پیامکی است که با معماری ۱۰۰٪ آفلاین و همگام‌سازی ابری امن در ایران توسعه یافته است.</p>
            <h2>اطلاعات هویتی و راه‌های ارتباطی رسمی</h2>
            <div class="contact-card-box">
                <div><strong>صاحب امتیاز و توسعه‌دهنده:</strong> مهندس ابوالفضل صمدی کوچکسرائی</div>
                <div><strong>آدرس:</strong> {escape_html(support_address)}</div>
                <div><strong>کد پستی:</strong> {escape_html(support_postal)}</div>
                <div><strong>تلفن تماس و پشتیبانی:</strong> <button type="button" class="copy-phone-inline-btn" data-copy-phone="{escape_html(support_phone_compact)}" aria-label="کپی شماره تماس {escape_html(support_phone_compact)} در کلیپ‌بورد"><span dir="ltr" style="direction:ltr;unicode-bidi:isolate;display:inline-flex;align-items:center;gap:0.32em;white-space:nowrap;">{phone_parts_html}</span><span class="copy-phone-badge">کپی شماره</span></button></div>
                <div><strong>پست الکترونیک رسمی:</strong> <a href="mailto:{escape_html(support_email)}" dir="ltr">{escape_html(support_email)}</a></div>
                <div><strong>پشتیبانی تلگرام:</strong> <a href="{escape_html(support_tg)}" target="_blank" rel="noopener noreferrer" dir="ltr">@AqaSamadi</a></div>
                <div><strong>ساعات پاسخ‌گویی:</strong> همه‌روزه از ساعت ۹ الی ۲۱</div>
            </div>
            """,
        ),
        "terms": (
            "قوانین و مقررات استفاده از نِمو",
            """
            <h1>قوانین و شرایط استفاده از نرم‌افزار و اشتراک نِمو</h1>
            <p class="lead">استفاده از نرم‌افزار مدیریت ورزشی نِمو (Nemov) و تهیه اشتراک از طریق وب‌سایت رسمی تابع قوانین جمهوری اسلامی ایران و مفاد زیر است:</p>
            <h2>۱. دوره تست رایگان ۵ روزه پیش از خرید</h2>
            <p>به‌منظور اطمینان کامل مربیان و مدیران باشگاه‌ها، ۵ روز اشتراک کامل سطح طلایی پیش از خرید ارائه می‌شود تا تمامی امکانات در محیط واقعی باشگاه بررسی گردد.</p>
            <h2>۲. فعال‌سازی آنی و مالکیت اشتراک</h2>
            <p>تحویل اشتراک کاملاً الکترونیکی و بدون نیاز به کد لایسنس دستی است. بلافاصله پس از تایید پرداخت در درگاه امن زیبال (شاپرک)، اعتبار و سطح خریداری‌شده روی حساب موبایل شما فعال می‌گردد.</p>
            <h2>۳. تعداد دستگاه مجاز و جابه‌جایی سلف‌سرویس</h2>
            <p>پلن برنزی شامل ۱ دستگاه فعال، نقره‌ای شامل ۲ دستگاه هم‌زمان و طلایی شامل ۳ دستگاه هم‌زمان است. هر سه پلن از ذخیره ابری آخرین وضعیت در سرور پشتیبانی می‌کنند و جابه‌جایی دستگاه از داخل برنامه امکان‌پذیر است.</p>
            <h2>۴. مهلت ارفاقی و حفظ دائمی اطلاعات پس از انقضا</h2>
            <p>دوره تست رایگان ۵ روزه بدون مهلت ارفاقی اضافی است و پس از روز پنجم تا خرید اشتراک وارد حالت فقط‌خواندنی می‌شود. اما پس از پایان هر پلن اشتراکی خریداری‌شده، ۱ روز کامل (۲۴ ساعت) مهلت ارفاقی رایگان با همان امکانات فعال است و پس از آن نیز داده‌های مربی دست‌نخورده باقی مانده و نرم‌افزار وارد حالت فقط‌خواندنی می‌شود.</p>
            """,
        ),
        "privacy": (
            "سیاست حفظ حریم خصوصی نِمو",
            """
            <h1>سیاست حفظ حریم خصوصی کاربران نِمو</h1>
            <p class="lead">حفظ امنیت و محرمانگی اطلاعات مربیان، باشگاه‌ها و پرونده‌های ورزشکاران بالاترین اولویت مهندسی سامانه نِمو است.</p>
            <h2>۱. داده‌های مورد نیاز حساب کاربری و لایسنس</h2>
            <p>برای احراز هویت و فعال‌سازی اشتراک، تنها شماره موبایل مربی، نام اختیاری، سوابق فاکتورهای پرداخت و هش غیرقابل بازگشت شناسه سخت‌افزاری دستگاه (HWID Hash) ثبت می‌شود.</p>
            <h2>۲. امنیت رمزنگاری و امضای دیجیتال</h2>
            <p>تمام ارتباطات تحت پروتکل رمزنگاری‌شده HTTPS انجام می‌شود، گواهی‌های اشتراک با امضای دیجیتال Ed25519 صادر می‌شوند و رمزهای عبور با PBKDF2-SHA256 نگهداری می‌گردند.</p>
            <h2>۳. مالکیت انحصاری داده‌های باشگاه</h2>
            <p>فایل پایگاه‌داده ورزشکاران، برنامه‌های تمرینی، رژیم‌ها و اسناد مالی منحصراً متعلق به مربی و باشگاه است و به‌هیچ‌عنوان در اختیار اشخاص ثالث یا تبلیغ‌کنندگان قرار نمی‌گیرد.</p>
            """,
        ),
        "refund": (
            "سیاست بازگشت وجه و لغو اشتراک",
            """
            <h1>سیاست بازگشت وجه و شفافیت مالی نِمو</h1>
            <p class="lead">نِمو متعهد به شفافیت کامل مالی در درگاه پرداخت شاپرک و رضایت مربیان است.</p>
            <h2>۱. ۵ روز تست رایگان پیش از هرگونه پرداخت</h2>
            <p>پیش از پرداخت هیچ وجهی، هر مربی به مدت ۵ روز کامل به سطح طلایی دسترسی رایگان دارد تا کیفیت، سرعت و تطابق نرم‌افزار با نیاز باشگاه خود را ارزیابی کند.</p>
            <h2>۲. کسر وجه ناموفق در درگاه بانکی</h2>
            <p>در صورت بروز اختلال بانکی و کسر وجه بدون تایید نهایی و فعال شدن اشتراک، مبلغ طبق چرخه خودکار شبکه شاپرک (حداکثر تا ۷۲ ساعت کاری) به حساب مبدا عودت داده می‌شود.</p>
            <h2>۳. خطای فنی حل‌نشده و ارتقا/بازگشت وجه تا ۷ روز</h2>
            <p>اگر در ۷ روز نخست پس از خرید اشتراک، خطای فنی تاییدشده‌ای مانع از بهره‌برداری نرم‌افزار بر روی سیستم استاندارد ویندوز شود و تیم پشتیبانی نتواند آن را برطرف نماید، امکان بررسی و استرداد وجه با هماهنگی پشتیبانی رسمی وجود دارد.</p>
            """,
        ),
        "contact": (
            "تماس با ما و پشتیبانی رسمی نِمو",
            f"""
            <h1>تماس با تیم پشتیبانی و توسعه نِمو</h1>
            <p class="lead">برای مشاوره انتخاب پلن، راه‌اندازی باشگاه، انتقال دستگاه یا پشتیبانی فنی از راه‌های رسمی زیر با ما در ارتباط باشید:</p>
            <div class="contact-card-box">
                <div><strong>صاحب امتیاز و توسعه‌دهنده:</strong> مهندس ابوالفضل صمدی کوچکسرائی</div>
                <div><strong>آدرس:</strong> {escape_html(support_address)}</div>
                <div><strong>کد پستی:</strong> {escape_html(support_postal)}</div>
                <div><strong>تلفن تماس و پشتیبانی:</strong> <button type="button" class="copy-phone-inline-btn" data-copy-phone="{escape_html(support_phone_compact)}" aria-label="کپی شماره تماس {escape_html(support_phone_compact)} در کلیپ‌بورد"><span dir="ltr" style="direction:ltr;unicode-bidi:isolate;display:inline-flex;align-items:center;gap:0.32em;white-space:nowrap;">{phone_parts_html}</span><span class="copy-phone-badge">کپی شماره</span></button></div>
                <div><strong>پست الکترونیک رسمی:</strong> <a href="mailto:{escape_html(support_email)}" dir="ltr">{escape_html(support_email)}</a></div>
                <div><strong>پشتیبانی تلگرام:</strong> <a href="{escape_html(support_tg)}" target="_blank" rel="noopener noreferrer" dir="ltr">@AqaSamadi</a></div>
                <div><strong>ساعات پاسخ‌گویی:</strong> همه‌روزه از ساعت ۹ الی ۲۱</div>
            </div>
            """,
        ),
    }

    page_title, inner_html = pages.get(page_key, pages["terms"])
    safe_title = escape_html(page_title)
    enamad_html = _render_enamad_seal_html()

    def _nav_cls(k: str) -> str:
        return "active" if k == page_key else ""

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{safe_title} | نرم‌افزار مدیریت ورزشی نِمُو</title>
    <link rel="icon" type="image/webp" href="/images/nemov_logo.webp">
    <style>
        {SHARED_FONT_CSS}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background: #090A0E;
            color: #E2E8F0;
            font-family: 'B Koodak', -apple-system, BlinkMacSystemFont, 'Vazirmatn', Tahoma, sans-serif;
            line-height: 1.8;
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            overflow-x: clip;
        }}
        .legal-nav {{
            background: rgba(9, 10, 14, 0.94);
            border-bottom: 1px solid rgba(255, 255, 255, 0.08);
            padding: 12px 20px;
            position: sticky;
            top: 0;
            z-index: 20;
        }}
        .legal-nav-inner {{
            max-width: 1040px;
            margin: 0 auto;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            flex-wrap: wrap;
        }}
        .brand-link {{
            display: inline-flex;
            align-items: center;
            gap: 10px;
            color: #FFFFFF;
            text-decoration: none;
            font-weight: 800;
            font-size: 16px;
        }}
        .brand-link img {{ width: 38px; height: 38px; border-radius: 9px; object-fit: contain; }}
        .nav-actions {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
        .btn-back {{
            color: #CBD5E1;
            text-decoration: none;
            font-size: 13px;
            font-weight: 700;
            padding: 7px 14px;
            border-radius: 9px;
            border: 1px solid rgba(255, 255, 255, 0.14);
            background: rgba(255, 255, 255, 0.04);
        }}
        .btn-buy {{
            color: #FFFFFF;
            text-decoration: none;
            font-size: 13px;
            font-weight: 800;
            padding: 7px 16px;
            border-radius: 9px;
            background: linear-gradient(135deg, #DC2626, #991B1B);
        }}
        .legal-main {{
            flex: 1;
            max-width: 920px;
            width: 100%;
            margin: 34px auto;
            padding: 0 16px;
        }}
        .legal-tabs {{
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
            margin-bottom: 18px;
        }}
        .legal-tabs a {{
            color: #94A3B8;
            text-decoration: none;
            font-size: 13px;
            font-weight: 700;
            padding: 6px 14px;
            border-radius: 10px;
            background: rgba(18, 21, 30, 0.8);
            border: 1px solid rgba(255, 255, 255, 0.08);
        }}
        .legal-tabs a.active {{
            color: #FFFFFF;
            background: rgba(220, 38, 38, 0.22);
            border-color: rgba(239, 68, 68, 0.5);
        }}
        .legal-card {{
            background: linear-gradient(165deg, rgba(20, 24, 36, 0.94), rgba(12, 14, 21, 0.98));
            border: 1px solid rgba(255, 255, 255, 0.1);
            border-radius: 18px;
            padding: 28px 26px;
        }}
        .legal-card h1 {{ font-size: 22px; font-weight: 800; color: #FFFFFF; margin-bottom: 12px; }}
        .legal-card .lead {{ color: #CBD5E1; font-size: 14px; margin-bottom: 18px; }}
        .legal-card h2 {{ font-size: 16px; font-weight: 800; color: #FCA5A5; margin: 18px 0 6px; }}
        .legal-card p {{ color: #94A3B8; font-size: 13.5px; }}
        .contact-card-box {{
            display: flex;
            flex-direction: column;
            gap: 12px;
            background: rgba(9, 11, 17, 0.72);
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 14px;
            padding: 18px;
            font-size: 14px;
        }}
        .contact-card-box a {{ color: #FCA5A5; text-decoration: none; font-weight: 700; }}
        .copy-phone-inline-btn {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            background: rgba(255, 255, 255, 0.06);
            border: 1px solid rgba(255, 255, 255, 0.16);
            color: #FCA5A5;
            font-family: inherit;
            font-size: 13.5px;
            font-weight: 700;
            padding: 5px 12px;
            border-radius: 9px;
            cursor: pointer;
            transition: all 0.2s ease;
        }}
        .copy-phone-inline-btn:hover {{
            background: rgba(255, 255, 255, 0.12);
            border-color: rgba(255, 255, 255, 0.32);
        }}
        .copy-phone-inline-btn.copied {{
            background: rgba(34, 197, 94, 0.16);
            border-color: rgba(34, 197, 94, 0.55);
            color: #BBF7D0;
        }}
        .copy-phone-badge {{
            font-size: 11px;
            padding: 2px 7px;
            border-radius: 999px;
            background: rgba(255, 255, 255, 0.08);
            color: #CBD5E1;
        }}
        .copy-phone-inline-btn.copied .copy-phone-badge {{
            background: rgba(34, 197, 94, 0.28);
            color: #DCFCE7;
        }}
        .legal-footer {{
            border-top: 1px solid rgba(255, 255, 255, 0.08);
            background: #060709;
            padding: 24px 16px;
            text-align: center;
        }}
        .enamad-seal-card {{
            display: inline-flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 10px 16px;
            border-radius: 12px;
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(255, 255, 255, 0.12);
            margin-bottom: 10px;
            text-decoration: none;
        }}
        .enamad-seal-card img {{ max-width: 100px; max-height: 100px; border-radius: 8px; background: #FFF; padding: 4px; }}
    </style>
</head>
<body>
    <header class="legal-nav">
        <div class="legal-nav-inner">
            <a href="/" class="brand-link">
                <img src="/images/nemov_logo.webp" alt="نِمو">
                <span>نرم‌افزار مدیریت ورزشی نِمُو</span>
            </a>
            <div class="nav-actions">
                <a href="/" class="btn-back">بازگشت به صفحه اصلی</a>
                <a href="/license" class="btn-buy">خرید اشتراک نِمو</a>
            </div>
        </div>
    </header>
    <main class="legal-main">
        <nav class="legal-tabs" aria-label="صفحات حقوقی و پشتیبانی">
            <a href="/about" class="{_nav_cls('about')}">درباره ما</a>
            <a href="/terms" class="{_nav_cls('terms')}">قوانین و مقررات</a>
            <a href="/privacy" class="{_nav_cls('privacy')}">حریم خصوصی</a>
            <a href="/refund" class="{_nav_cls('refund')}">سیاست بازگشت وجه</a>
            <a href="/contact" class="{_nav_cls('contact')}">تماس با ما</a>
        </nav>
        <article class="legal-card">{inner_html}</article>
    </main>
    <footer class="legal-footer">
        {enamad_html}
        <div style="font-size:12px;color:#64748B;">تمامی حقوق برای نرم‌افزار مدیریت ورزشی نِمُو محفوظ است © ۲۰۲۶</div>
    </footer>
    <script>
        (function() {{
            function fallbackCopy(text) {{
                var ta = document.createElement('textarea');
                ta.value = text;
                ta.setAttribute('readonly', '');
                ta.style.position = 'fixed';
                ta.style.top = '0';
                ta.style.left = '-9999px';
                ta.style.fontSize = '16px';
                ta.style.opacity = '0';
                document.body.appendChild(ta);
                try {{ ta.focus({{ preventScroll: true }}); }} catch (e) {{ ta.focus(); }}
                ta.select();
                try {{ ta.setSelectionRange(0, 999999); }} catch (e) {{}}
                var ok = false;
                try {{ ok = document.execCommand('copy'); }} catch (e) {{ ok = false; }}
                document.body.removeChild(ta);
                return ok;
            }}
            function markCopied(btn) {{
                var b = btn.querySelector('.copy-phone-badge');
                if (btn._copyTimer) clearTimeout(btn._copyTimer);
                btn.classList.add('copied');
                if (b) b.textContent = '✓ کپی شد!';
                btn._copyTimer = setTimeout(function() {{
                    btn.classList.remove('copied');
                    if (b) b.textContent = 'کپی شماره';
                    btn._copyTimer = null;
                }}, 2400);
            }}
            document.addEventListener('click', function(ev) {{
                var btn = ev.target && ev.target.closest ? ev.target.closest('[data-copy-phone]') : null;
                if (!btn) return;
                var phone = btn.getAttribute('data-copy-phone') || '';
                if (!phone) return;
                if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {{
                    navigator.clipboard.writeText(phone).then(function() {{
                        markCopied(btn);
                    }}).catch(function() {{
                        if (fallbackCopy(phone)) markCopied(btn);
                    }});
                }} else {{
                    if (fallbackCopy(phone)) markCopied(btn);
                }}
            }});
        }})();
    </script>
</body>
</html>"""


def render_sms_payment_receipt(
    state: str,
    order: dict | None = None,
    new_balance: int | None = None,
    already_credited: bool = False,
    title: str = "",
    message: str = "",
    track_id: str = "",
) -> str:
    """Renders mobile-responsive RTL digital bank receipt for Zibal SMS package recharge callback."""
    order_data = order or {}
    t_name = escape_html(order_data.get("trainer_name") or "مربی")
    t_phone = escape_html(order_data.get("phone") or "-")
    sms_count_num = int(order_data.get("sms_count") or 0)
    amount_toman_num = int(order_data.get("amount_toman") or 0)
    track_val = escape_html(order_data.get("track_id") or track_id or "-")
    ref_val = escape_html(order_data.get("ref_id") or "-")
    paid_shamsi = escape_html(
        order_data.get("paid_at_shamsi")
        if order_data.get("paid_at_shamsi") not in (None, "", "-")
        else (order_data.get("created_at_shamsi") or "-")
    )
    balance_num = int(new_balance) if new_balance is not None else None
    from urllib.parse import quote as _url_quote
    raw_track = str(order_data.get("track_id") or track_id or "")
    sms_deep_link = f"nemov://payment-return?type=sms&status={_url_quote(str(state or ''))}&track_id={_url_quote(raw_track)}"
    sms_deep_link_attr = escape_html(sms_deep_link)
    auto_open_js = "true" if state == "success" else "false"

    if state == "success":
        badge_cls = "badge-ok"
        icon_char = "✓"
        heading = escape_html(title or "پرداخت موفق و شارژ آنی انجام شد")
        subtitle = escape_html(
            message
            or (
                "این تراکنش قبلاً تایید و اعتبار به حساب پیامکی شما اضافه شده است."
                if already_credited
                else "اعتبار پیامک‌های خریداری‌شده به‌صورت خودکار به پنل شما افزوده گردید."
            )
        )
        accent_border = "rgba(25, 233, 156, 0.45)"
        details_html = f"""
            <div class="row highlight-row"><span>شماره رسید بانک (Ref ID)</span><strong class="ltr mono ref-val">{ref_val}</strong></div>
            <div class="row"><span>شماره پیگیری زیبال (trackId)</span><strong class="ltr mono">{track_val}</strong></div>
            <div class="row"><span>نام مربی</span><strong>{t_name}</strong></div>
            <div class="row"><span>شماره موبایل</span><strong class="ltr mono">{t_phone}</strong></div>
            <div class="row"><span>تعداد پیامک خریداری‌شده</span><strong>{to_fa_num(sms_count_num)} پیامک خدماتی</strong></div>
            <div class="row"><span>مبلغ پرداختی</span><strong>{to_fa_num(amount_toman_num)} تومان</strong></div>
            {f'<div class="row balance-row"><span>موجودی جدید پنل پیامک</span><strong>{to_fa_num(balance_num)} پیامک</strong></div>' if balance_num is not None else ''}
            <div class="row"><span>تاریخ و ساعت تراکنش</span><strong class="ltr">{paid_shamsi}</strong></div>
        """
        note_html = '<div class="notice notice-ok">هم‌اکنون می‌توانید به نرم‌افزار نِمو بازگردید؛ موجودی جدید به‌صورت خودکار نمایش داده می‌شود.</div>'
    elif state == "failed":
        badge_cls = "badge-fail"
        icon_char = "✕"
        heading = escape_html(title or "پرداخت ناموفق بود")
        subtitle = escape_html(message or "تراکنش در درگاه بانکی تایید نشد یا توسط کاربر لغو گردید.")
        accent_border = "rgba(228, 51, 60, 0.48)"
        details_html = f"""
            <div class="row"><span>شماره پیگیری زیبال (trackId)</span><strong class="ltr mono">{track_val}</strong></div>
            <div class="row"><span>نام مربی</span><strong>{t_name}</strong></div>
            <div class="row"><span>شماره موبایل</span><strong class="ltr mono">{t_phone}</strong></div>
            <div class="row"><span>تعداد پیامک درخواستی</span><strong>{to_fa_num(sms_count_num)} پیامک</strong></div>
            <div class="row"><span>مبلغ سفارش</span><strong>{to_fa_num(amount_toman_num)} تومان</strong></div>
            <div class="row"><span>تاریخ و ساعت</span><strong class="ltr">{paid_shamsi}</strong></div>
        """
        note_html = '<div class="notice notice-fail">طبق قوانین شبکه شاپرک، در صورت کسر وجه از حساب بانکی شما، مبلغ طی حداکثر ۷۲ ساعت کاری به‌صورت خودکار به حساب مبدأ بازگردانده می‌شود.</div>'
    else:
        badge_cls = "badge-fail"
        icon_char = "!"
        heading = escape_html(title or "سفارش یافت نشد")
        subtitle = escape_html(message or "شناسه پیگیری واردشده در سامانه ثبت نشده است.")
        accent_border = "rgba(228, 51, 60, 0.45)"
        details_html = (
            f'<div class="row"><span>شناسه پیگیری (trackId)</span><strong class="ltr mono">{track_val}</strong></div>'
            if track_val != "-"
            else ""
        )
        note_html = '<div class="notice notice-fail">در صورت بروز مشکل می‌توانید با پشتیبانی رسمی نِمو در تلگرام (<span dir="ltr">@AqaSamadi</span>) در ارتباط باشید.</div>'

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{heading} | سامانه پیامک نِمُو</title>
    <style>
        {SHARED_FONT_CSS}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background: radial-gradient(circle at top center, rgba(16, 185, 129, 0.16), transparent 48%),
                        radial-gradient(circle at bottom left, rgba(228, 51, 60, 0.10), transparent 44%),
                        #040A10;
            color: #E2E8F0;
            font-family: var(--font-body);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px 14px;
            line-height: 1.7;
        }}
        .receipt-card {{
            width: 100%;
            max-width: 520px;
            background: linear-gradient(165deg, rgba(10, 22, 32, 0.96), rgba(4, 10, 16, 0.99));
            border: 1px solid {accent_border};
            border-radius: 20px;
            padding: 28px 22px 24px;
            box-shadow: 0 24px 60px rgba(0, 0, 0, 0.65);
        }}
        .brand-top {{
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            margin-bottom: 20px;
        }}
        .brand-top img {{
            width: 38px;
            height: 38px;
            border-radius: 10px;
            object-fit: contain;
        }}
        .brand-top span {{
            font-family: var(--font-heading);
            font-size: 15px;
            font-weight: 800;
            color: #F8FAFC;
        }}
        .status-head {{
            text-align: center;
            margin-bottom: 20px;
        }}
        .status-badge {{
            width: 66px;
            height: 66px;
            border-radius: 50%;
            margin: 0 auto 14px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 30px;
            font-weight: 900;
        }}
        .badge-ok {{
            background: rgba(16, 185, 129, 0.16);
            color: #19E99C;
            border: 2px solid #19E99C;
            box-shadow: 0 0 26px rgba(25, 233, 156, 0.25);
        }}
        .badge-fail {{
            background: rgba(228, 51, 60, 0.16);
            color: #F87171;
            border: 2px solid #E4333C;
            box-shadow: 0 0 26px rgba(228, 51, 60, 0.22);
        }}
        h1 {{
            font-family: var(--font-heading);
            font-size: 20px;
            font-weight: 800;
            color: #FFFFFF;
            margin-bottom: 6px;
        }}
        .subtitle {{
            font-size: 13.5px;
            color: #94A3B8;
        }}
        .details {{
            background: rgba(4, 10, 16, 0.72);
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 14px;
            padding: 8px 14px;
            margin-bottom: 16px;
        }}
        .row {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            padding: 10px 4px;
            border-bottom: 1px dashed rgba(148, 163, 184, 0.18);
            font-size: 13px;
        }}
        .row:last-child {{ border-bottom: none; }}
        .row span {{ color: #94A3B8; }}
        .row strong {{ color: #F1F5F9; font-weight: 700; text-align: left; }}
        .highlight-row strong.ref-val {{ color: #19E99C; font-size: 15px; letter-spacing: 0.4px; }}
        .balance-row strong {{ color: #10B981; font-size: 14.5px; }}
        .ltr {{ direction: ltr; unicode-bidi: isolate; display: inline-block; }}
        .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }}
        .notice {{
            border-radius: 12px;
            padding: 12px 14px;
            font-size: 12.5px;
            line-height: 1.75;
            margin-bottom: 18px;
        }}
        .notice-ok {{
            background: rgba(16, 185, 129, 0.10);
            border: 1px solid rgba(25, 233, 156, 0.30);
            color: #A7F3D0;
        }}
        .notice-fail {{
            background: rgba(228, 51, 60, 0.10);
            border: 1px solid rgba(228, 51, 60, 0.32);
            color: #FECACA;
        }}
        .actions {{
            display: flex;
            gap: 10px;
            flex-wrap: wrap;
        }}
        .btn {{
            flex: 1 1 180px;
            min-height: 44px;
            border-radius: 11px;
            text-decoration: none;
            font-family: var(--font-heading);
            font-size: 13.5px;
            font-weight: 800;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            transition: opacity 0.2s;
        }}
        .btn:hover {{ opacity: 0.92; }}
        .btn-primary {{
            background: linear-gradient(135deg, #10B981, #059669);
            color: #04120C;
        }}
        .btn-ghost {{
            background: rgba(255, 255, 255, 0.05);
            border: 1px solid rgba(255, 255, 255, 0.14);
            color: #E2E8F0;
        }}
        .foot {{
            margin-top: 16px;
            text-align: center;
            font-size: 11.5px;
            color: #64748B;
        }}
        @media (max-width: 420px) {{
            .receipt-card {{ padding: 22px 16px 20px; border-radius: 16px; }}
            .row {{ font-size: 12.2px; flex-wrap: wrap; }}
            h1 {{ font-size: 18px; }}
        }}
    </style>
</head>
<body>
    <main class="receipt-card">
        <div class="brand-top">
            <img src="/images/nemov_logo.webp" alt="نِمو">
            <span>رسید دیجیتال سامانه پیامک نِمُو</span>
        </div>
        <div class="status-head">
            <div class="status-badge {badge_cls}">{icon_char}</div>
            <h1>{heading}</h1>
            <p class="subtitle">{subtitle}</p>
        </div>
        {f'<section class="details">{details_html}</section>' if details_html else ''}
        {note_html}
        <div class="actions">
            <a id="nemov-return-btn" href="https://nemovapp.ir" data-deep-link="{sms_deep_link_attr}" class="btn btn-primary">بازگشت به وب‌سایت نِمو</a>
            <a href="https://t.me/AqaSamadi" target="_blank" rel="noopener noreferrer" class="btn btn-ghost">پشتیبانی تلگرام</a>
        </div>
        <div class="foot">پرداخت امن از طریق شبکه شاپرک و درگاه زیبال • نِمُو © ۲۰۲۶<span id="nemov-site-fallback" style="display:none;"> • <a href="https://nemovapp.ir" style="color:#6EE7B7;text-decoration:none;">وب‌سایت اصلی نِمو</a></span></div>
    </main>
    <script>
        (function () {{
            var isWinDesktop = /Windows/i.test(navigator.userAgent || "") && !/Phone|Mobile|Android/i.test(navigator.userAgent || "");
            if (!isWinDesktop) return;
            var btn = document.getElementById("nemov-return-btn");
            if (!btn) return;
            var dl = btn.getAttribute("data-deep-link") || "";
            if (!dl || dl.indexOf("nemov://") !== 0) return;
            btn.setAttribute("href", dl);
            btn.textContent = "بازگشت به نرم‌افزار نِمو";
            var fb = document.getElementById("nemov-site-fallback");
            if (fb) fb.style.display = "inline";
            if ({auto_open_js}) {{
                setTimeout(function () {{ window.location.href = dl; }}, 700);
            }}
        }})();
    </script>
</body>
</html>"""
