"""Server-side HTML renderer for Nemov Storefront (license.nemovapp.ir) & eNAMAD compliance pages."""

import html
import json
from typing import Any

from .config import Settings, format_toman, to_persian_digits

_STAR_GRADIENTS: dict[str, tuple[str, str, str]] = {
    "bronze": ("#F59E0B", "#CD7F32", "#92400E"),
    "silver": ("#F8FAFC", "#CBD5E1", "#64748B"),
    "gold": ("#FEF08A", "#FACC15", "#CA8A04"),
}

_FEATURE_LABELS: list[tuple[str, str]] = [
    ("athletes_management", "مدیریت کامل ورزشکاران و پروفایل"),
    ("workout_planner", "طراحی برنامه تمرینی و کتابخانه حرکات"),
    ("nutrition_planner", "طراحی برنامه غذایی و محاسبه کالری/ماکرو"),
    ("templates_library", "ذخیره و فراخوانی الگوهای آماده تمرین و رژیم"),
    ("pdf_standard", "خروجی PDF حرفه‌ای و بکاپ محلی امن"),
    ("cloud_sync_latest", "ذخیره و همگام‌سازی آخرین وضعیت دیتابیس در سرور"),
    ("accounting", "حسابداری، ثبت شهریه و مدیریت درآمد و هزینه"),
    ("excel_export", "خروجی اکسل کامل گزارش‌های مالی"),
    ("health_record", "پرونده سلامت، ارزیابی بدنی و ناهنجاری‌ها"),
    ("custom_branding", "برندینگ اختصاصی باشگاه (لوگو و نام باشگاه در PDF)"),
    ("cloud_backup_history", "بکاپ تاریخچه‌ای چندنسخه‌ای ابری و بازیابی روزهای قبل"),
    ("cloud_media", "فضای ابری مدیا و ویدیوهای تمرینی"),
    ("sms_panel", "پنل ارسال پیامک هوشمند یادآوری و اطلاع‌رسانی (SMS)"),
]

FAQ_ITEMS: list[tuple[str, str]] = [
    (
        "دوره تست دمو چگونه فعال می‌شود و چه امکاناتی دارد؟",
        "بلافاصله پس از ثبت‌نام با شماره موبایل در نرم‌افزار نِمو، ۵ روز اشتراک کامل سطح طلایی به‌صورت خودکار و رایگان فعال می‌شود. این دوره آزمایشی روی هر شماره موبایل و هر دستگاه فقط یک‌بار قابل استفاده است.",
    ),
    (
        "آیا بدون اینترنت هم می‌توانم با نرم‌افزار نِمو کار کنم؟",
        "بله! هسته نرم‌افزار نِمو کاملاً آفلاین کار می‌کند و اگر اینترنت باشگاه یا خانه قطع شود، کار شما متوقف نمی‌شود. در قطعی اینترنت یک نوار نازک بالای صفحه وضعیت آفلاین را نشان می‌دهد و پس از وصل شدن مجدد اینترنت، تغییرات به‌طور خودکار در سرور ذخیره و نوار سبز آنلاین برای ۳ ثانیه نمایش داده می‌شود.",
    ),
    (
        "اگر در پلن برنزی (۱ دستگاه) لپ‌تاپم را عوض کردم اطلاعاتم چه می‌شود؟",
        "در هر سه پلن برنزی، نقره‌ای و طلایی قابلیت ذخیره آخرین وضعیت دیتابیس در سرور فعال است. اگر بخواهید لپ‌تاپ خود را عوض کنید، کافی است روی دستگاه قبلی خروج (Log Out) بزنید و در لپ‌تاپ جدید وارد حساب کاربری نِمو شوید تا اطلاعاتتان بازیابی شود.",
    ),
    (
        "در پلن نقره‌ای و طلایی روی چند دستگاه هم‌زمان می‌توانم کار کنم؟",
        "پلن برنزی از ۱ دستگاه، پلن نقره‌ای از ۲ دستگاه هم‌زمان (مثلاً لپ‌تاپ باشگاه و لپ‌تاپ شخصی) و پلن طلایی از ۳ دستگاه هم‌زمان پشتیبانی می‌کند. در صورت پر شدن ظرفیت، از بخش مدیریت دستگاه‌ها داخل برنامه یا پنل سایت می‌توانید یک دستگاه قبلی را خارج کنید.",
    ),
    (
        "پس از پایان مدت اشتراک، اطلاعات ورزشکاران و حسابداری پاک می‌شود؟",
        "خیر، هیچ داده‌ای هرگز حذف نمی‌شود! علاوه بر این، پس از اتمام اشتراک تا ۱ روز (۲۴ ساعت) مهلت ارفاقی رایگان با تمام امکانات پلن قبلی در اختیار دارید. بعد از پایان روز ارفاقی هم برنامه به حالت «فقط خواندنی» می‌رود تا تاریخچه شاگردان و مالی خود را ببینید و با تمدید اشتراک، بلافاصله دوباره به تمام امکانات دسترسی پیدا کنید.",
    ),
    (
        "بعد از پرداخت آنلاین در سایت، چطور لایسنس روی برنامه فعال می‌شود؟",
        "نیازی به کپی‌پیست کد لایسنس نیست! اشتراک بلافاصله روی حساب کاربری نِمو شما ثبت می‌شود و برنامه به‌محض آنلاین بودن (یا با زدن دکمه بررسی مجدد اشتراک) سطح جدید و روزهای اعتبار را به‌طور خودکار دریافت و فعال می‌کند.",
    ),
]


def star_svg(star_color: str, size: int = 26) -> str:
    """Renders crisp Bronze, Silver, or Gold inline SVG star icon."""
    c1, c2, c3 = _STAR_GRADIENTS.get(star_color, _STAR_GRADIENTS["bronze"])
    gid = f"starGrad_{html.escape(star_color)}_{size}"
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" aria-hidden="true" style="flex-shrink:0;">'
        f"<defs>"
        f'<linearGradient id="{gid}" x1="0%" y1="0%" x2="100%" y2="100%">'
        f'<stop offset="0%" stop-color="{c1}"/>'
        f'<stop offset="55%" stop-color="{c2}"/>'
        f'<stop offset="100%" stop-color="{c3}"/>'
        f"</linearGradient>"
        f"</defs>"
        f'<path fill="url(#{gid})" stroke="{c1}" stroke-width="0.6" '
        f'd="M12 2.2l2.92 5.92 6.53.95-4.72 4.6 1.11 6.5L12 17.1l-5.84 3.07 1.11-6.5-4.72-4.6 6.53-.95L12 2.2z"/>'
        f"</svg>"
    )


def _render_enamad_seal(settings: Settings) -> str:
    if settings.enamad_id and settings.enamad_code:
        eid = html.escape(settings.enamad_id)
        ecode = html.escape(settings.enamad_code)
        return (
            f'<a referrerpolicy="origin" target="_blank" '
            f'href="https://trustseal.enamad.ir/?id={eid}&amp;Code={ecode}" '
            f'class="enamad-box" title="نماد اعتماد الکترونیکی">'
            f'<img referrerpolicy="origin" loading="lazy" decoding="async" '
            f'src="https://trustseal.enamad.ir/logo.aspx?id={eid}&amp;Code={ecode}" '
            f'alt="نماد اعتماد الکترونیکی اینماد" style="cursor:pointer" code="{ecode}" />'
            f"</a>"
        )
    return (
        '<div class="enamad-box" id="enamad-seal-placeholder">'
        "<div>"
        '<div style="font-weight:700;color:#86efac;margin-bottom:4px;">🛡️ ضمانت اصالت و امنیت نِمو</div>'
        '<div style="font-size:0.76rem;color:#cbd5e1;line-height:1.6;">اتصال امن SSL • ضمانت فنی ۷ روزه<br>پشتیبانی پاسخ‌گو همه‌روزه ۹ تا ۲۱</div>'
        "</div>"
        "</div>"
    )


def _gateway_label_fa(settings: Settings) -> str:
    return "زیبال"


def render_layout(
    title: str,
    body_html: str,
    settings: Settings,
    active_nav: str = "plans",
    extra_scripts: str = "",
    base_path: str = "",
) -> str:
    """Wraps page content with consistent Nemov RTL header, nav, and eNAMAD-ready trust footer."""
    bp = (base_path or "").rstrip("/")
    home_href = bp or "/"
    safe_title = html.escape(title)
    main_site = html.escape(settings.main_site_url)
    addr_esc = html.escape(settings.support_address)
    postal_esc = html.escape(to_persian_digits(settings.support_postal_code))
    enamad_html = _render_enamad_seal(settings)
    gw_name = _gateway_label_fa(settings)

    def _cls(name: str) -> str:
        return "nav-link active" if active_nav == name else "nav-link"

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title} | سامانه اشتراک نِمو</title>
  <link rel="icon" type="image/webp" href="{bp}/static/nemov_logo.webp" />
  <link rel="stylesheet" href="{bp}/static/store.css?v=20261226-nav-cta-hover" />
</head>
<body>
  <div class="nemov-ambient-bg" aria-hidden="true">
    <div class="nemov-ambient-orb orb-emerald"></div>
    <div class="nemov-ambient-orb orb-ruby"></div>
  </div>
  <header class="site-header">
    <div class="container header-inner">
      <a href="{home_href}" class="brand">
        <img src="{bp}/static/nemov_logo.webp" alt="لوگوی نرم‌افزار نِمو" />
        <div>
          <div class="brand-title">سامانه لایسنس و اشتراک نِمو</div>
          <div class="brand-sub">نرم‌افزار تخصصی مدیریت ورزشی و مربیگری</div>
        </div>
      </a>
      <button type="button" id="store-nav-toggle" class="store-menu-btn" aria-label="باز کردن منو" aria-expanded="false" aria-controls="store-nav-links">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
      </button>
      <nav id="store-nav-links" class="nav-links" aria-label="منوی اصلی">
        <a href="{home_href}" class="{_cls('plans')}">پلن‌ها و تعرفه‌ها</a>
        <a href="{bp}/faq" class="{_cls('faq')}">سوالات متداول</a>
        <a href="{bp}/dashboard" class="{_cls('dashboard')}">پنل اشتراک من</a>
        <a href="{bp}/about" class="{_cls('about')}">درباره ما</a>
        <a href="{bp}/contact" class="{_cls('contact')}">تماس با ما</a>
        <a href="{main_site}" class="nav-link nav-cta" rel="noopener">وب‌سایت اصلی نِمو</a>
      </nav>
    </div>
  </header>

  <main>{body_html}</main>

  <footer class="site-footer">
    <div class="container">
      <div class="footer-pre-cta">
        <div>
          <h2>آماده حرفه‌ای‌سازی مدیریت باشگاه و شاگردان خود هستید؟</h2>
          <p>اشتراک خود را آنلاین تهیه کنید یا در پنل کاربری وضعیت دستگاه‌ها و فاکتورهای نِمو را مدیریت نمایید.</p>
        </div>
        <div class="footer-cta-actions">
          <a href="{home_href}" class="btn btn-primary">مشاهده پلن‌ها و خرید اشتراک</a>
          <a href="{bp}/dashboard" class="btn btn-secondary">پنل اشتراک من</a>
        </div>
      </div>

      <div class="footer-grid">
        <div>
          <div class="brand" style="margin-bottom:12px;">
            <img src="{bp}/static/nemov_logo.webp" alt="نِمو" />
            <div>
              <div class="brand-title">نِمو • Nemov</div>
              <div class="brand-sub">توسعه‌یافته توسط مهندس ابوالفضل صمدی کوچکسرائی</div>
            </div>
          </div>
          <p style="color:#94a3b8;font-size:0.86rem;line-height:1.8;">
            سامانه رسمی فروش و مدیریت اشتراک نرم‌افزار دسکتاپ نِمو. پرداخت‌ها از طریق درگاه امن {gw_name} انجام شده و بلافاصله روی حساب کاربری مربی فعال می‌شوند.
          </p>
          <p style="color:#94a3b8;font-size:0.8rem;line-height:1.7;margin-top:8px;">
            📍 {addr_esc} • کد پستی: {postal_esc}
          </p>
        </div>

        <div>
          <h3 class="footer-col-title">دسترسی سریع</h3>
          <ul class="footer-links">
            <li><a href="{home_href}">مشاهده پلن‌ها و قیمت‌ها</a></li>
            <li><a href="{home_href}">خرید آنلاین اشتراک</a></li>
            <li><a href="{bp}/dashboard">پنل اشتراک من</a></li>
            <li><a href="{bp}/about">درباره ما</a></li>
            <li><a href="{main_site}" rel="noopener">وب‌سایت اصلی نِمو</a></li>
          </ul>
        </div>

        <div>
          <h3 class="footer-col-title">پشتیبانی و قوانین</h3>
          <ul class="footer-links">
            <li><a href="{bp}/faq">سوالات متداول (FAQ)</a></li>
            <li><a href="{bp}/terms">قوانین و مقررات استفاده</a></li>
            <li><a href="{bp}/privacy">سیاست حفظ حریم خصوصی</a></li>
            <li><a href="{bp}/refund">سیاست بازگشت وجه</a></li>
            <li><a href="{bp}/contact">تماس با پشتیبانی</a></li>
          </ul>
        </div>

        <div>
          <h3 class="footer-col-title">تضمین و نماد اعتماد</h3>
          <div class="footer-trust-card">
            {enamad_html}
            <span class="footer-zp-chip">✓ تحویل آنی لایسنس پس از پرداخت</span>
          </div>
        </div>
      </div>

      <div class="footer-bottom">
        <div>© ۱۴۰۵ تمامی حقوق مادی و معنوی سامانه و نرم‌افزار مدیریت ورزشی نِمو محفوظ است.</div>
        <div>پشتیبانی همه‌روزه ۹ تا ۲۱ • ایران</div>
      </div>
    </div>
  </footer>

  <script>
    function toFaDigits(v) {{
      const d = ['۰','۱','۲','۳','۴','۵','۶','۷','۸','۹'];
      return String(v ?? '').replace(/[0-9]/g, c => d[Number(c)]);
    }}
    function normalizeDigits(v) {{
      return String(v ?? '')
        .replace(/[۰-۹]/g, ch => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(ch)))
        .replace(/[٠-٩]/g, ch => String('٠١٢٣٤٥٦٧٨٩'.indexOf(ch)));
    }}
    function normalizePhoneKey(v) {{
      return normalizeDigits(v).replace(/\\D/g, '');
    }}
    function extractRetrySeconds(detail) {{
      const m = normalizeDigits(detail || '').match(/\\d+/);
      return m ? Number(m[0]) : 0;
    }}
    window.setupOtpSender = function(opts) {{
      const phoneInput = document.getElementById(opts.phoneInputId);
      const sendBtn = document.getElementById(opts.sendBtnId);
      if (!phoneInput || !sendBtn) return null;
      const purpose = opts.purpose || 'otp';
      const basePath = opts.basePath || '';
      const defaultLabel = opts.defaultLabel || 'ارسال کد تایید';
      const resendLabel = opts.resendLabel || 'ارسال مجدد کد تایید';
      const onSuccess = typeof opts.onSuccess === 'function' ? opts.onSuccess : () => {{}};
      const onError = typeof opts.onError === 'function' ? opts.onError : () => {{}};

      let inFlight = false;
      let activeEndTs = 0;
      let activePhoneKey = '';
      let intervalId = null;
      let hasSentOnce = false;
      let lastRenderedRemain = -1;

      function storageKey(pk) {{
        return 'nemov_otp_cd_' + purpose + '_' + pk;
      }}
      function readStoredEndTs(pk) {{
        if (!pk) return 0;
        try {{
          const raw = sessionStorage.getItem(storageKey(pk));
          const val = Number(raw || 0);
          return Number.isFinite(val) ? val : 0;
        }} catch (e) {{
          return 0;
        }}
      }}
      function writeStoredEndTs(pk, endTs) {{
        if (!pk) return;
        try {{
          sessionStorage.setItem(storageKey(pk), String(endTs));
        }} catch (e) {{}}
      }}
      function removeStoredEndTs(pk) {{
        if (!pk) return;
        try {{
          sessionStorage.removeItem(storageKey(pk));
        }} catch (e) {{}}
      }}
      function stopTimer(clearStorage) {{
        if (intervalId) {{
          clearInterval(intervalId);
          intervalId = null;
        }}
        if (clearStorage && activePhoneKey) {{
          removeStoredEndTs(activePhoneKey);
        }}
        activeEndTs = 0;
        lastRenderedRemain = -1;
        if (!inFlight) {{
          sendBtn.disabled = false;
          delete sendBtn.dataset.countdownRemaining;
          sendBtn.textContent = hasSentOnce ? resendLabel : defaultLabel;
        }}
      }}
      function renderTick() {{
        if (inFlight) return;
        const remain = Math.ceil((activeEndTs - Date.now()) / 1000);
        if (remain > 0) {{
          sendBtn.disabled = true;
          sendBtn.dataset.countdownRemaining = String(remain);
          if (remain !== lastRenderedRemain) {{
            lastRenderedRemain = remain;
            sendBtn.textContent = 'ارسال مجدد کد (' + toFaDigits(remain) + ' ثانیه)';
          }}
        }} else {{
          stopTimer(true);
        }}
      }}
      function startCountdown(seconds, pk) {{
        const sec = Math.max(1, Math.ceil(Number(seconds) || 60));
        if (intervalId) {{
          clearInterval(intervalId);
          intervalId = null;
        }}
        hasSentOnce = true;
        activePhoneKey = pk;
        activeEndTs = Date.now() + sec * 1000;
        lastRenderedRemain = -1;
        writeStoredEndTs(pk, activeEndTs);
        renderTick();
        intervalId = setInterval(renderTick, 250);
      }}
      function syncForCurrentPhone() {{
        const pk = normalizePhoneKey(phoneInput.value);
        if (pk === activePhoneKey && activeEndTs > Date.now()) {{
          if (!intervalId && !inFlight) {{
            renderTick();
            intervalId = setInterval(renderTick, 250);
          }}
          return;
        }}
        const storedEnd = readStoredEndTs(pk);
        if (storedEnd > Date.now()) {{
          if (intervalId) {{
            clearInterval(intervalId);
            intervalId = null;
          }}
          hasSentOnce = true;
          activePhoneKey = pk;
          activeEndTs = storedEnd;
          lastRenderedRemain = -1;
          renderTick();
          intervalId = setInterval(renderTick, 250);
        }} else {{
          if (storedEnd) removeStoredEndTs(pk);
          activePhoneKey = pk;
          hasSentOnce = false;
          stopTimer(false);
        }}
      }}

      phoneInput.addEventListener('input', syncForCurrentPhone);
      sendBtn.addEventListener('click', async () => {{
        if (inFlight || sendBtn.disabled || activeEndTs > Date.now()) return;
        const phone = (phoneInput.value || '').trim();
        if (!phone) {{
          phoneInput.focus();
          onError('لطفاً شماره موبایل خود را وارد کنید.');
          return;
        }}
        const pk = normalizePhoneKey(phone);
        inFlight = true;
        sendBtn.disabled = true;
        delete sendBtn.dataset.countdownRemaining;
        sendBtn.textContent = 'در حال ارسال کد...';
        let startedTimer = false;
        try {{
          const res = await fetch(basePath + '/api/v1/auth/request-otp', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ phone, purpose }})
          }});
          let data = {{}};
          try {{ data = await res.json(); }} catch (e) {{ data = {{}}; }}
          inFlight = false;
          if (res.status === 429) {{
            const retry = Number(data.retry_after) || extractRetrySeconds(data.detail) || 60;
            startCountdown(retry, pk);
            startedTimer = true;
            onError(toFaDigits(data.detail || ('لطفاً ' + retry + ' ثانیه صبر کنید.')));
            return;
          }}
          if (!res.ok) {{
            sendBtn.disabled = false;
            sendBtn.textContent = hasSentOnce ? resendLabel : defaultLabel;
            onError(data.detail || 'خطا در ارسال کد تایید');
            return;
          }}
          const cd = Number(data.cooldown_seconds) || 60;
          startCountdown(cd, pk);
          startedTimer = true;
          onSuccess(data);
        }} catch (e) {{
          inFlight = false;
          if (!startedTimer) {{
            sendBtn.disabled = false;
            sendBtn.textContent = hasSentOnce ? resendLabel : defaultLabel;
          }}
          onError('خطا در برقراری ارتباط با سرور. لطفاً دوباره تلاش کنید.');
        }} finally {{
          inFlight = false;
        }}
      }});

      syncForCurrentPhone();
      return {{ sync: syncForCurrentPhone, startCountdown }};
    }};
    function escHtml(v) {{
      return String(v ?? '').replace(/[&<>"']/g, ch => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[ch]));
    }}
    function formatTomanFa(n) {{
      return toFaDigits(Number(n || 0).toLocaleString('en-US'));
    }}
    function fallbackCopyText(text) {{
      const ta = document.createElement('textarea');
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
      let ok = false;
      try {{ ok = document.execCommand('copy'); }} catch (e) {{ ok = false; }}
      document.body.removeChild(ta);
      return ok;
    }}
    function markPhoneCopied(btn) {{
      const pill = btn.querySelector('.copy-phone-pill');
      if (btn._copyTimer) clearTimeout(btn._copyTimer);
      btn.classList.add('copied');
      if (pill) pill.textContent = '✓ کپی شد!';
      btn._copyTimer = setTimeout(() => {{
        btn.classList.remove('copied');
        if (pill) pill.textContent = 'کپی شماره';
        btn._copyTimer = null;
      }}, 2400);
    }}
    document.addEventListener('click', (ev) => {{
      const navToggle = ev.target.closest('#store-nav-toggle');
      if (navToggle) {{
        const nav = document.getElementById('store-nav-links');
        if (nav) {{
          const open = nav.classList.toggle('is-open');
          navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        }}
        return;
      }}
      const btn = ev.target.closest('.faq-q');
      if (btn) {{
        const item = btn.closest('.faq-item');
        if (item) {{
          const isOpen = item.classList.toggle('open');
          btn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        }}
        return;
      }}
      const copyBtn = ev.target.closest('[data-copy-phone]');
      if (copyBtn) {{
        const phone = copyBtn.getAttribute('data-copy-phone') || '';
        if (!phone) return;
        if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {{
          navigator.clipboard.writeText(phone).then(() => {{
            markPhoneCopied(copyBtn);
          }}).catch(() => {{
            if (fallbackCopyText(phone)) markPhoneCopied(copyBtn);
          }});
        }} else {{
          if (fallbackCopyText(phone)) markPhoneCopied(copyBtn);
        }}
      }}
    }});
  </script>
  {extra_scripts}
  <script>
    (function () {{
      if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      var root = document.documentElement;
      var ticking = false;
      function updateScrollProgress() {{
        ticking = false;
        var doc = document.documentElement;
        var max = Math.max(1, (doc.scrollHeight || document.body.scrollHeight) - window.innerHeight);
        var p = Math.min(1, Math.max(0, (window.scrollY || doc.scrollTop || 0) / max));
        root.style.setProperty('--scroll-p', p.toFixed(4));
      }}
      function onScroll() {{
        if (!ticking) {{
          ticking = true;
          window.requestAnimationFrame(updateScrollProgress);
        }}
      }}
      window.addEventListener('scroll', onScroll, {{ passive: true }});
      window.addEventListener('resize', onScroll, {{ passive: true }});
      updateScrollProgress();
    }})();
  </script>
</body>
</html>"""


def _render_faq_items_html() -> str:
    parts = []
    for q, a in FAQ_ITEMS:
        parts.append(
            f'<div class="faq-item">'
            f'<button type="button" class="faq-q" aria-expanded="false">'
            f"<span>{html.escape(q)}</span>"
            f'<span class="faq-plus" aria-hidden="true">+</span>'
            f"</button>"
            f'<div class="faq-a"><div class="faq-a-inner"><div class="faq-a-content">{html.escape(a)}</div></div></div>'
            f"</div>"
        )
    return "\n".join(parts)


def render_plans_page(plans: list[dict[str, Any]], settings: Settings, base_path: str = "") -> str:
    bp = (base_path or "").rstrip("/")
    """Renders the main plans & pricing storefront with Bronze/Silver/Gold SVG stars."""
    plans_json = json.dumps(plans, ensure_ascii=False).replace("</", "<\\/")

    cards_html: list[str] = []
    for plan in plans:
        code = html.escape(plan["code"])
        title = html.escape(plan["title_fa"])
        desc = html.escape(plan.get("description_fa", ""))
        star = star_svg(plan.get("star_color", "bronze"), 28)
        max_dev = to_persian_digits(plan["max_devices"])
        features = plan.get("features", {})

        ribbon = ""
        if code == "silver":
            ribbon = '<div class="plan-ribbon ribbon-silver">پیشنهاد پرطرفدار</div>'
        elif code == "gold":
            ribbon = '<div class="plan-ribbon ribbon-gold">کامل‌ترین امکانات</div>'

        prices_by_period = {pr["period_code"]: pr for pr in plan.get("prices", [])}
        default_pr = prices_by_period.get("monthly") or (plan["prices"][0] if plan.get("prices") else None)
        def_price_str = format_toman(default_pr["price_toman"]) if default_pr else "۰"

        feat_items: list[str] = [
            f'<li><span class="check-ok">✓</span><span>پشتیبانی از <strong>{max_dev} دستگاه</strong> هم‌زمان</span></li>'
        ]
        for f_key, f_label in _FEATURE_LABELS:
            enabled = bool(features.get(f_key, False))
            cls = "" if enabled else ' class="disabled"'
            icon = '<span class="check-ok">✓</span>' if enabled else '<span class="check-no">×</span>'
            feat_items.append(f"<li{cls}>{icon}<span>{html.escape(f_label)}</span></li>")

        btn_cls = "btn btn-gold btn-block" if code == "gold" else "btn btn-primary btn-block"
        cards_html.append(
            f"""
            <article class="plan-card plan-{code}" data-plan="{code}">
              {ribbon}
              <div>
                <div class="plan-head">
                  <div class="plan-name-wrap">
                    {star}
                    <h2>پلن {title}</h2>
                  </div>
                  <span class="device-chip">{max_dev} دستگاه</span>
                </div>
                <p class="plan-desc">{desc}</p>
                <div class="price-box">
                  <div class="price-row">
                    <div>
                      <span class="price-value" id="price-val-{code}">{def_price_str}</span>
                      <span class="price-currency">تومان</span>
                    </div>
                    <span class="price-badge hidden" id="price-badge-{code}"></span>
                  </div>
                  <div class="price-sub" id="price-sub-{code}">دوره ماهانه (۳۰ روز اعتبار + ۱ روز مهلت ارفاقی)</div>
                </div>
                <ul class="feature-list">{''.join(feat_items)}</ul>
              </div>
              <a href="{bp}/checkout?plan={code}&amp;period=monthly" id="buy-btn-{code}" class="{btn_cls}">
                انتخاب و خرید پلن {title}
              </a>
            </article>
            """
        )

    table_rows: list[str] = [
        "<tr><td>تعداد دستگاه هم‌زمان</td>"
        + "".join(f"<td>{to_persian_digits(p['max_devices'])} دستگاه</td>" for p in plans)
        + "</tr>"
    ]
    for f_key, f_label in _FEATURE_LABELS:
        tds = []
        for p in plans:
            ok = bool(p.get("features", {}).get(f_key, False))
            tds.append('<td><span class="check-ok">✓</span></td>' if ok else '<td><span class="check-no">—</span></td>')
        table_rows.append(f"<tr><td>{html.escape(f_label)}</td>{''.join(tds)}</tr>")

    body = f"""
    <section class="hero">
      <div class="container">
        <div class="hero-badge">🎁 {to_persian_digits(settings.trial_days)} روز تست رایگان سطح طلایی با اولین ورود در برنامه</div>
        <h1>اشتراک حرفه‌ای نرم‌افزار مدیریت ورزشی نِمو</h1>
        <p>
          بر اساس نیاز باشگاه یا فعالیت مربیگری خود پلن مناسب را انتخاب کنید. پرداخت آنلاین از طریق درگاه امن {_gateway_label_fa(settings)} انجام شده و لایسنس بلافاصله روی حساب کاربری نِمو فعال می‌شود.
        </p>
        <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;margin:14px 0 22px;">
          <a href="/download/latest" class="btn btn-secondary" style="min-height:44px;display:inline-flex;align-items:center;">دانلود نسخه ویندوز ۳.۴.۸ (۵ روز تست رایگان) ↓</a>
        </div>

        <div class="store-steps-strip" aria-label="مراحل خرید و فعال‌سازی اشتراک">
          <div class="store-step-card">
            <div class="store-step-head">
              <span class="store-step-num">۱</span>
              <span class="store-step-title">نصب و ۵ روز تست رایگان</span>
            </div>
            <div class="store-step-desc">ابتدا <a href="/download/latest" class="store-step-link">نسخه ویندوز ۳.۴.۸</a> را رایگان نصب و ۵ روز کامل امتحان کنید.</div>
          </div>
          <div class="store-step-card">
            <div class="store-step-head">
              <span class="store-step-num">۲</span>
              <span class="store-step-title">ورود با شماره موبایل</span>
            </div>
            <div class="store-step-desc">ثبت شماره موبایل مربی با کد تایید ۵ رقمی (بدون نیاز به رمز پیچیده).</div>
          </div>
          <div class="store-step-card">
            <div class="store-step-head">
              <span class="store-step-num">۳</span>
              <span class="store-step-title">انتخاب پلن و پرداخت امن</span>
            </div>
            <div class="store-step-desc">پرداخت آنلاین از طریق درگاه امن {_gateway_label_fa(settings)} با تایید آنی تراکنش.</div>
          </div>
          <div class="store-step-card">
            <div class="store-step-head">
              <span class="store-step-num">۴</span>
              <span class="store-step-title">فعال‌سازی خودکار</span>
            </div>
            <div class="store-step-desc">ورود با همان شماره موبایل در برنامه نِمو ← فعال‌سازی فوری بدون کد لایسنس.</div>
          </div>
        </div>

        <div class="period-switcher" role="tablist" aria-label="دوره اشتراک">
          <button type="button" class="period-btn active" data-period="monthly">ماهانه</button>
          <button type="button" class="period-btn" data-period="quarterly">سه‌ماهه</button>
          <button type="button" class="period-btn" data-period="semiannual">شش‌ماهه</button>
          <button type="button" class="period-btn" data-period="annual">
            <span>سالانه</span>
            <span class="mini-pill">۲ ماه رایگان</span>
          </button>
        </div>
      </div>
    </section>

    <section class="container">
      <div class="plans-grid">{''.join(cards_html)}</div>
    </section>

    <section class="container section-block">
      <h2 class="section-title">جدول مقایسه دقیق امکانات</h2>
      <p class="section-subtitle">همه پلن‌ها بدون محدودیت تعداد شاگرد هستند و داده شما را در سرور امن نِمو پشتیبانی می‌کنند</p>
      <div class="table-wrap">
        <table class="compare-table">
          <thead>
            <tr>
              <th>ویژگی / ماژول</th>
              {''.join(f"<th><div style='display:inline-flex;align-items:center;gap:6px;'>{star_svg(p.get('star_color','bronze'), 20)}<span>{html.escape(p['title_fa'])}</span></div></th>" for p in plans)}
            </tr>
          </thead>
          <tbody>{''.join(table_rows)}</tbody>
        </table>
      </div>
    </section>

    <section class="container section-block" id="faq">
      <h2 class="section-title">سوالات متداول</h2>
      <p class="section-subtitle">پاسخ مهم‌ترین پرسش‌ها پیش از خرید اشتراک</p>
      <div class="faq-list">{_render_faq_items_html()}</div>
    </section>
    """

    scripts = f"""
    <script>
      const BASE_PATH = {json.dumps(bp)};
      const NEMOV_PLANS = {plans_json};
      let currentPeriod = 'monthly';
      function applyPeriod(period) {{
        currentPeriod = period;
        document.querySelectorAll('.period-btn').forEach(btn => {{
          btn.classList.toggle('active', btn.dataset.period === period);
        }});
        NEMOV_PLANS.forEach(plan => {{
          const pr = (plan.prices || []).find(item => item.period_code === period) || (plan.prices || [])[0];
          if (!pr) return;
          const valEl = document.getElementById('price-val-' + plan.code);
          const badgeEl = document.getElementById('price-badge-' + plan.code);
          const subEl = document.getElementById('price-sub-' + plan.code);
          const buyEl = document.getElementById('buy-btn-' + plan.code);
          if (valEl) valEl.textContent = formatTomanFa(pr.price_toman);
          if (badgeEl) {{
            if (pr.badge_text) {{
              badgeEl.textContent = pr.badge_text;
              badgeEl.classList.remove('hidden');
            }} else if (pr.discount_percent > 0) {{
              badgeEl.textContent = toFaDigits(pr.discount_percent) + '٪ تخفیف';
              badgeEl.classList.remove('hidden');
            }} else {{
              badgeEl.classList.add('hidden');
            }}
          }}
          if (subEl) {{
            const months = Math.max(1, Math.round(pr.duration_days / 30));
            const perMonth = Math.round(pr.price_toman / months);
            subEl.textContent = 'دوره ' + pr.title_fa + ' (' + toFaDigits(pr.duration_days) + ' روز + ۱ روز ارفاقی) • معادل ماهی ' + formatTomanFa(perMonth) + ' تومان';
          }}
          if (buyEl) {{
            buyEl.href = BASE_PATH + '/checkout?plan=' + encodeURIComponent(plan.code) + '&period=' + encodeURIComponent(pr.period_code);
          }}
        }});
      }}
      document.querySelectorAll('.period-btn').forEach(btn => {{
        btn.addEventListener('click', () => applyPeriod(btn.dataset.period));
      }});
      applyPeriod('monthly');
    </script>
    """
    return render_layout("پلن‌ها و تعرفه‌ها", body, settings, active_nav="plans", extra_scripts=scripts, base_path=bp)


def render_checkout_page(
    plans: list[dict[str, Any]],
    selected_plan: str,
    selected_period: str,
    settings: Settings,
    base_path: str = "",
) -> str:
    """Renders the OTP login + order summary + Zibal checkout page."""
    bp = (base_path or "").rstrip("/")
    valid_plans = {p["code"] for p in plans}
    safe_plan = selected_plan if selected_plan in valid_plans else "silver"
    valid_periods = {"monthly", "quarterly", "semiannual", "annual"}
    safe_period = selected_period if selected_period in valid_periods else "monthly"
    plans_json = json.dumps(plans, ensure_ascii=False).replace("</", "<\\/")

    body = f"""
    <section class="container" style="padding:36px 20px;">
      <div style="margin-bottom:24px;">
        <h1 style="font-size:1.65rem;margin-bottom:6px;">تکمیل خرید و فعال‌سازی اشتراک نِمو</h1>
        <p style="color:#94a3b8;font-size:0.95rem;">
          اشتراک دقیقاً به شماره موبایل حساب کاربری نِمو شما متصل می‌شود تا بدون نیاز به کد لایسنس روی نرم‌افزار دسکتاپ فعال گردد.
        </p>
      </div>

      <div class="grid-2">
        <div class="card">
          <div id="checkout-alert" class="alert hidden"></div>

          <h2 style="font-size:1.15rem;margin-bottom:14px;">۱. ورود یا ثبت‌نام سریع با شماره موبایل</h2>
          <div id="auth-logged-out">
            <div class="form-group">
              <label class="form-label" for="co-phone">شماره موبایل مربی</label>
              <input id="co-phone" type="tel" class="form-control" placeholder="مثال: 09123456789" required autocomplete="tel" inputmode="tel" />
            </div>

            <div id="otp-fields">
              <div class="form-group">
                <label class="form-label" for="co-name">نام و نام خانوادگی (اختیاری برای حساب جدید)</label>
                <input id="co-name" type="text" class="form-control" placeholder="نام مربی یا باشگاه" />
              </div>
              <div style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;">
                <button type="button" id="send-otp-btn" class="btn btn-secondary">ارسال کد تایید ۵ رقمی</button>
              </div>
              <div id="otp-verify-box" class="hidden" style="margin-top:16px;">
                <div class="form-group">
                  <label class="form-label" for="co-otp">کد تایید ارسال‌شده</label>
                  <input id="co-otp" type="text" class="form-control" placeholder="۵ رقم" maxlength="6" />
                </div>
                <button type="button" id="verify-otp-btn" class="btn btn-primary">تایید و ورود به حساب</button>
              </div>
            </div>
          </div>

          <div id="auth-logged-in" class="hidden">
            <div class="alert alert-success" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
              <div>
                <div>وارد شدید با شماره: <strong id="logged-phone"></strong></div>
                <div style="font-size:0.84rem;color:#cbd5e1;" id="logged-sub-summary"></div>
              </div>
              <button type="button" id="logout-btn" class="btn btn-secondary" style="padding:6px 12px;font-size:0.84rem;">تغییر حساب</button>
            </div>
          </div>

          <hr style="border:none;border-top:1px solid rgba(255,255,255,0.08);margin:24px 0;" />

          <h2 style="font-size:1.15rem;margin-bottom:14px;">۲. انتخاب نهایی پلن و دوره</h2>
          <div class="grid-2" style="gap:14px;">
            <div class="form-group">
              <label class="form-label" for="co-plan">سطح اشتراک</label>
              <select id="co-plan" class="form-control">
                <option value="bronze">پلن برنزی (۱ دستگاه)</option>
                <option value="silver">پلن نقره‌ای (۲ دستگاه)</option>
                <option value="gold">پلن طلایی (۳ دستگاه)</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label" for="co-period">مدت زمان</label>
              <select id="co-period" class="form-control">
                <option value="monthly">ماهانه (۳۰ روز)</option>
                <option value="quarterly">سه‌ماهه (۹۰ روز)</option>
                <option value="semiannual">شش‌ماهه (۱۸۰ روز)</option>
                <option value="annual">سالانه (۳۶۵ روز • ۲ ماه رایگان)</option>
              </select>
            </div>
          </div>
        </div>

        <aside class="card" style="height:fit-content;">
          <h2 style="font-size:1.2rem;margin-bottom:16px;">خلاصه فاکتور سفارش</h2>
          <div id="summary-plan-header" style="display:flex;align-items:center;gap:10px;margin-bottom:14px;"></div>

          <div id="sum-features-wrap" style="margin-bottom:14px;">
            <div style="font-size:0.8rem;color:#94a3b8;font-weight:700;margin-bottom:7px;">امکانات شامل این پلن:</div>
            <ul id="sum-features" class="checkout-feature-list"></ul>
          </div>

          <div style="display:flex;flex-direction:column;gap:12px;background:#171a24;border-radius:14px;padding:16px;margin-bottom:18px;font-size:0.93rem;">
            <div style="display:flex;justify-content:space-between;">
              <span style="color:#94a3b8;">دوره اشتراک:</span>
              <strong id="sum-period">-</strong>
            </div>
            <div style="display:flex;justify-content:space-between;">
              <span style="color:#94a3b8;">ظرفیت دستگاه:</span>
              <strong id="sum-devices">-</strong>
            </div>
            <div style="display:flex;justify-content:space-between;">
              <span style="color:#94a3b8;">درگاه پرداخت:</span>
              <strong id="sum-gateway">{_gateway_label_fa(settings)} (پرداخت امن شتاب)</strong>
            </div>
            <hr style="border:none;border-top:1px solid rgba(255,255,255,0.08);" />
            <div class="form-group" style="margin-bottom:0;">
              <label class="form-label" for="co-discount-code" style="font-size:0.84rem;color:#cbd5e1;">کد تخفیف (اختیاری)</label>
              <div style="display:flex;gap:8px;align-items:center;">
                <input id="co-discount-code" type="text" class="form-control" placeholder="مثال: NEMOV20" maxlength="64" style="direction:ltr;text-align:center;text-transform:uppercase;flex:1;" />
                <button type="button" id="apply-discount-btn" class="btn btn-secondary" style="white-space:nowrap;padding:0 16px;min-height:42px;">اعمال</button>
              </div>
              <div id="discount-msg" style="font-size:0.8rem;margin-top:6px;display:none;"></div>
            </div>
            <div id="discount-breakdown" style="display:none;flex-direction:column;gap:6px;font-size:0.86rem;">
              <div style="display:flex;justify-content:space-between;color:#94a3b8;">
                <span>مبلغ اصلی:</span>
                <span style="text-decoration:line-through;"><span id="sum-original-amount">۰</span> تومان</span>
              </div>
              <div style="display:flex;justify-content:space-between;color:#f59e0b;">
                <span>تخفیف (<span id="sum-discount-label"></span>):</span>
                <span>− <span id="sum-discount-amount">۰</span> تومان</span>
              </div>
            </div>
            <hr style="border:none;border-top:1px solid rgba(255,255,255,0.08);" />
            <div style="display:flex;justify-content:space-between;align-items:center;font-size:1.1rem;">
              <span>مبلغ قابل پرداخت:</span>
              <strong style="color:#4ade80;"><span id="sum-amount">۰</span> تومان</strong>
            </div>
          </div>

          <h3 style="font-size:0.98rem;margin-bottom:10px;">۳. تایید قوانین و پرداخت آنلاین</h3>
          <label for="co-accept-terms" style="display:flex;align-items:flex-start;gap:10px;margin-bottom:14px;padding:10px 12px;border-radius:10px;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);cursor:pointer;font-size:0.84rem;color:#cbd5e1;line-height:1.65;">
            <input type="checkbox" id="co-accept-terms" style="margin-top:4px;width:18px;height:18px;accent-color:#10B981;flex-shrink:0;cursor:pointer;" />
            <span>
              <a href="{bp}/terms" target="_blank" rel="noopener noreferrer" style="color:#6EE7B7;text-decoration:underline;">قوانین و مقررات استفاده</a>
              و
              <a href="{bp}/refund" target="_blank" rel="noopener noreferrer" style="color:#6EE7B7;text-decoration:underline;">سیاست بازگشت وجه</a>
              نِمو را مطالعه کرده و می‌پذیرم.
            </span>
          </label>

          <button type="button" id="pay-btn" class="btn btn-primary btn-block" disabled>
            پرداخت آنلاین و فعال‌سازی آنی اشتراک
          </button>
          <p id="pay-hint" style="color:#94a3b8;font-size:0.82rem;margin-top:10px;text-align:center;">
            ابتدا با شماره موبایل خود وارد شوید تا دکمه پرداخت فعال شود.
          </p>
          <div class="post-pay-guide">
            <div class="post-pay-guide-title">✓ پس از پرداخت چه اتفاقی می‌افتد؟</div>
            <ul>
              <li>اشتراک فوراً و بدون نیاز به کد لایسنس به شماره موبایل شما متصل می‌شود.</li>
              <li>کافیست برنامه ویندوز نِمو را باز کرده و با همین شماره موبایل وارد شوید.</li>
            </ul>
            <a href="/download/latest" class="post-pay-dl-link">هنوز برنامه ویندوز را نصب نکرده‌اید؟ دانلود نسخه ۳.۴.۸ ↓</a>
          </div>
        </aside>
      </div>
    </section>
    """

    scripts = f"""
    <script>
      const BASE_PATH = {json.dumps(bp)};
      const PLANS = {plans_json};
      const FEATURE_LABELS = {json.dumps(_FEATURE_LABELS, ensure_ascii=False)};
      const TOKEN_KEY = 'nemov_license_session_token';
      const STARS = {{
        bronze: `{star_svg('bronze', 26)}`,
        silver: `{star_svg('silver', 26)}`,
        gold: `{star_svg('gold', 26)}`
      }};

      const planSel = document.getElementById('co-plan');
      const periodSel = document.getElementById('co-period');
      const termsCb = document.getElementById('co-accept-terms');
      let isAccountAuthed = false;
      let loggedPhoneRaw = '';
      let currentOriginalToman = 0;
      let appliedDiscountCode = '';
      let appliedDiscountToman = 0;
      let appliedFinalToman = 0;
      planSel.value = {json.dumps(safe_plan)};
      periodSel.value = {json.dumps(safe_period)};

      function resetDiscount(hideMsg=true) {{
        appliedDiscountCode = '';
        appliedDiscountToman = 0;
        appliedFinalToman = currentOriginalToman;
        const bd = document.getElementById('discount-breakdown');
        if (bd) bd.style.display = 'none';
        const msg = document.getElementById('discount-msg');
        if (msg && hideMsg) {{
          msg.style.display = 'none';
          msg.textContent = '';
        }}
        const sumAmt = document.getElementById('sum-amount');
        if (sumAmt) sumAmt.textContent = formatTomanFa(currentOriginalToman);
      }}

      function syncPayButtonState() {{
        const payBtn = document.getElementById('pay-btn');
        const payHint = document.getElementById('pay-hint');
        const termsOk = !!(termsCb && termsCb.checked);
        payBtn.disabled = !(isAccountAuthed && termsOk);
        if (!isAccountAuthed) {{
          payHint.textContent = 'ابتدا با شماره موبایل خود وارد شوید تا دکمه پرداخت فعال شود.';
          payHint.classList.remove('hidden');
        }} else if (!termsOk) {{
          payHint.textContent = 'برای فعال شدن دکمه پرداخت، تیک پذیرش قوانین و مقررات را بزنید.';
          payHint.classList.remove('hidden');
        }} else {{
          payHint.classList.add('hidden');
        }}
      }}

      function showAlert(msg, type='info') {{
        const el = document.getElementById('checkout-alert');
        el.className = 'alert alert-' + type;
        el.textContent = msg;
        el.classList.remove('hidden');
      }}

      function updateSummary() {{
        const p = PLANS.find(x => x.code === planSel.value) || PLANS[0];
        if (!p) return;
        const pr = (p.prices || []).find(x => x.period_code === periodSel.value) || p.prices[0];
        document.getElementById('summary-plan-header').innerHTML =
          (STARS[p.star_color] || '') + '<div><div style="font-weight:700;font-size:1.1rem;">پلن ' + escHtml(p.title_fa) + '</div><div style="font-size:0.8rem;color:#94a3b8;line-height:1.5;">' + escHtml(p.description_fa || 'نرم‌افزار مدیریت ورزشی نِمو') + '</div></div>';
        const featEl = document.getElementById('sum-features');
        if (featEl) {{
          const feats = p.features || {{}};
          const enabledItems = FEATURE_LABELS
            .filter(([key]) => !!feats[key])
            .map(([, label]) => '<li><span class="check-ok">✓</span><span>' + escHtml(label) + '</span></li>');
          featEl.innerHTML = enabledItems.join('');
        }}
        document.getElementById('sum-period').textContent = pr ? (pr.title_fa + ' (' + toFaDigits(pr.duration_days) + ' روز + ۱ روز ارفاقی)') : '-';
        document.getElementById('sum-devices').textContent = toFaDigits(p.max_devices) + ' دستگاه هم‌زمان';
        currentOriginalToman = pr ? Number(pr.price_toman || 0) : 0;
        resetDiscount(true);
      }}

      async function refreshAccountState() {{
        const tok = localStorage.getItem(TOKEN_KEY);
        const outBox = document.getElementById('auth-logged-out');
        const inBox = document.getElementById('auth-logged-in');
        if (!tok) {{
          isAccountAuthed = false;
          outBox.classList.remove('hidden');
          inBox.classList.add('hidden');
          syncPayButtonState();
          return;
        }}
        const res = await fetch(BASE_PATH + '/api/v1/account/me', {{ headers: {{ 'Authorization': 'Bearer ' + tok }} }});
        if (!res.ok) {{
          localStorage.removeItem(TOKEN_KEY);
          isAccountAuthed = false;
          outBox.classList.remove('hidden');
          inBox.classList.add('hidden');
          syncPayButtonState();
          return;
        }}
        const data = await res.json();
        loggedPhoneRaw = data.account.phone || '';
        document.getElementById('logged-phone').textContent = toFaDigits(data.account.phone);
        document.getElementById('logged-sub-summary').textContent = 'وضعیت فعلی: ' + data.subscription.plan_title_fa + ' (' + toFaDigits(data.subscription.days_remaining) + ' روز باقیمانده)';
        isAccountAuthed = true;
        outBox.classList.add('hidden');
        inBox.classList.remove('hidden');
        syncPayButtonState();
      }}

      setupOtpSender({{
        phoneInputId: 'co-phone',
        sendBtnId: 'send-otp-btn',
        purpose: 'checkout',
        basePath: BASE_PATH,
        defaultLabel: 'ارسال کد تایید ۵ رقمی',
        resendLabel: 'ارسال مجدد کد تایید',
        onSuccess: (data) => {{
          document.getElementById('otp-verify-box').classList.remove('hidden');
          showAlert((data.message || 'کد تایید ارسال شد.') + (data.dev_otp ? ' (کد تست: ' + data.dev_otp + ')' : ''), 'success');
        }},
        onError: (msg) => showAlert(msg, 'error')
      }});

      document.getElementById('verify-otp-btn').onclick = async () => {{
        const phone = document.getElementById('co-phone').value;
        const code = document.getElementById('co-otp').value;
        const full_name = document.getElementById('co-name').value;
        const res = await fetch(BASE_PATH + '/api/v1/auth/verify-otp', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ phone, code, full_name }})
        }});
        const data = await res.json();
        if (!res.ok) return showAlert(data.detail || 'کد تایید نامعتبر است', 'error');
        localStorage.setItem(TOKEN_KEY, data.session_token);
        showAlert('ورود با موفقیت انجام شد. می‌توانید پرداخت را تکمیل کنید.', 'success');
        refreshAccountState();
      }};

      document.getElementById('logout-btn').onclick = () => {{
        localStorage.removeItem(TOKEN_KEY);
        loggedPhoneRaw = '';
        refreshAccountState();
      }};

      const applyDiscBtn = document.getElementById('apply-discount-btn');
      if (applyDiscBtn) {{
        applyDiscBtn.onclick = async () => {{
          const codeInput = document.getElementById('co-discount-code');
          const msgEl = document.getElementById('discount-msg');
          const codeVal = (codeInput ? codeInput.value : '').trim();
          if (!codeVal) {{
            resetDiscount(false);
            if (msgEl) {{
              msgEl.textContent = 'لطفاً کد تخفیف را وارد کنید.';
              msgEl.style.color = '#f87171';
              msgEl.style.display = 'block';
            }}
            return;
          }}
          const phoneVal = loggedPhoneRaw || (document.getElementById('co-phone').value || '').trim();
          applyDiscBtn.disabled = true;
          try {{
            const res = await fetch('/api/discount/preview', {{
              method: 'POST',
              headers: {{ 'Content-Type': 'application/json' }},
              body: JSON.stringify({{
                code: codeVal,
                phone: phoneVal,
                order_type: 'license',
                original_toman: currentOriginalToman
              }})
            }});
            const data = await res.json();
            if (!data.valid) {{
              resetDiscount(false);
              if (msgEl) {{
                msgEl.textContent = data.message || 'کد تخفیف معتبر نیست.';
                msgEl.style.color = '#f87171';
                msgEl.style.display = 'block';
              }}
              return;
            }}
            appliedDiscountCode = data.code || codeVal.toUpperCase();
            appliedDiscountToman = Number(data.discount_toman || 0);
            appliedFinalToman = Number(data.final_toman || currentOriginalToman);
            document.getElementById('sum-original-amount').textContent = formatTomanFa(currentOriginalToman);
            document.getElementById('sum-discount-label').textContent = appliedDiscountCode + ' • ' + toFaDigits(data.percent || 0) + '٪';
            document.getElementById('sum-discount-amount').textContent = formatTomanFa(appliedDiscountToman);
            document.getElementById('sum-amount').textContent = formatTomanFa(appliedFinalToman);
            document.getElementById('discount-breakdown').style.display = 'flex';
            if (msgEl) {{
              msgEl.textContent = data.message || 'کد تخفیف با موفقیت اعمال شد.';
              msgEl.style.color = '#4ade80';
              msgEl.style.display = 'block';
            }}
          }} catch (e) {{
            resetDiscount(false);
            if (msgEl) {{
              msgEl.textContent = 'خطا در بررسی کد تخفیف. لطفاً دوباره تلاش کنید.';
              msgEl.style.color = '#f87171';
              msgEl.style.display = 'block';
            }}
          }} finally {{
            applyDiscBtn.disabled = false;
          }}
        }};
      }}

      document.getElementById('pay-btn').onclick = async () => {{
        const tok = localStorage.getItem(TOKEN_KEY);
        if (!tok) return;
        if (!(termsCb && termsCb.checked)) {{
          return showAlert('لطفاً ابتدا تیک پذیرش قوانین و مقررات را بزنید.', 'error');
        }}
        const btn = document.getElementById('pay-btn');
        btn.disabled = true;
        btn.textContent = 'در حال اتصال به درگاه پرداخت...';
        const checkoutPayload = {{ plan_code: planSel.value, period_code: periodSel.value }};
        if (appliedDiscountCode) checkoutPayload.discount_code = appliedDiscountCode;
        const res = await fetch(BASE_PATH + '/api/v1/payments/checkout', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok }},
          body: JSON.stringify(checkoutPayload)
        }});
        const data = await res.json();
        if (!res.ok) {{
          btn.textContent = 'پرداخت آنلاین و فعال‌سازی آنی اشتراک';
          syncPayButtonState();
          return showAlert(data.detail || 'خطا در ایجاد تراکنش', 'error');
        }}
        window.location.href = data.payment_url;
      }};

      if (termsCb) termsCb.onchange = syncPayButtonState;
      planSel.onchange = updateSummary;
      periodSel.onchange = updateSummary;
      updateSummary();
      refreshAccountState();
    </script>
    """
    return render_layout("خرید و پرداخت اشتراک", body, settings, active_nav="plans", extra_scripts=scripts, base_path=bp)


def render_dashboard_page(settings: Settings, base_path: str = "") -> str:
    """Renders the Coach Subscription, Active Devices & Invoice Portal."""
    bp = (base_path or "").rstrip("/")
    home_href = bp or "/"
    body = f"""
    <section class="container" style="padding:36px 20px;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:24px;">
        <div>
          <h1 style="font-size:1.65rem;margin-bottom:4px;">پنل کاربری اشتراک و دستگاه‌های من</h1>
          <p style="color:#94a3b8;font-size:0.92rem;">مشاهده وضعیت اشتراک، آزادسازی دستگاه‌ها و لیست فاکتورهای پرداخت</p>
        </div>
        <a href="{home_href}" class="btn btn-primary">تمدید یا ارتقای اشتراک</a>
      </div>

      <div id="dash-alert" class="alert hidden"></div>

      <div id="dash-login-card" class="card" style="max-width:520px;margin:0 auto;">
        <h2 style="font-size:1.2rem;margin-bottom:8px;">ورود به پنل مربی</h2>
        <p style="color:#94a3b8;font-size:0.86rem;line-height:1.7;margin-bottom:16px;">همان شماره موبایلی را وارد کنید که در برنامه دسکتاپ نِمو یا هنگام خرید اشتراک ثبت کرده‌اید.</p>
        <div class="form-group">
          <label class="form-label" for="dl-phone">شماره موبایل</label>
          <input id="dl-phone" type="tel" class="form-control" placeholder="09123456789" required autocomplete="tel" inputmode="tel" />
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
          <button type="button" id="dl-send-otp" class="btn btn-secondary">ارسال کد پیامکی</button>
        </div>
        <div id="dl-otp-wrap" class="hidden">
          <div class="form-group">
            <label class="form-label" for="dl-otp">کد تایید ۵ رقمی</label>
            <input id="dl-otp" type="text" class="form-control" maxlength="6" placeholder="کد پیامکی" />
          </div>
          <button type="button" id="dl-verify-otp" class="btn btn-primary btn-block">ورود به پنل</button>
        </div>
      </div>

      <div id="dash-content" class="hidden">
        <div class="grid-2" style="margin-bottom:24px;">
          <div class="card">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
              <h2 style="font-size:1.15rem;">وضعیت اشتراک</h2>
              <button type="button" id="dl-logout" class="btn btn-secondary" style="padding:6px 12px;font-size:0.82rem;">خروج از حساب</button>
            </div>
            <div id="dash-sub-box"></div>
          </div>

          <div class="card">
            <h2 style="font-size:1.15rem;margin-bottom:12px;">دستگاه‌های متصل (<span id="dash-dev-cap"></span>)</h2>
            <p style="font-size:0.84rem;color:#94a3b8;margin-bottom:14px;" id="dash-switch-info"></p>
            <div id="dash-devices-list" style="display:flex;flex-direction:column;gap:10px;"></div>
          </div>
        </div>

        <div class="card">
          <h2 style="font-size:1.15rem;margin-bottom:16px;">تاریخچه فاکتورها و پرداخت‌ها</h2>
          <div class="table-wrap">
            <table class="compare-table" style="min-width:560px;">
              <thead>
                <tr>
                  <th>شماره فاکتور</th>
                  <th>پلن و دوره</th>
                  <th>مبلغ (تومان)</th>
                  <th>کد رهگیری</th>
                  <th>تاریخ</th>
                  <th>وضعیت</th>
                </tr>
              </thead>
              <tbody id="dash-payments-body"></tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
    """

    scripts = f"""
    <script>
      const BASE_PATH = {json.dumps(bp)};
      const TOKEN_KEY = 'nemov_license_session_token';
      const STARS = {{
        bronze: `{star_svg('bronze', 26)}`,
        silver: `{star_svg('silver', 26)}`,
        gold: `{star_svg('gold', 26)}`,
        none: ''
      }};

      function dashAlert(msg, type='info') {{
        const el = document.getElementById('dash-alert');
        el.className = 'alert alert-' + type;
        el.textContent = msg;
        el.classList.remove('hidden');
      }}

      async function loadDashboard() {{
        const tok = localStorage.getItem(TOKEN_KEY);
        const loginCard = document.getElementById('dash-login-card');
        const content = document.getElementById('dash-content');
        if (!tok) {{
          loginCard.classList.remove('hidden');
          content.classList.add('hidden');
          return;
        }}

        const [meRes, payRes] = await Promise.all([
          fetch(BASE_PATH + '/api/v1/account/me', {{ headers: {{ 'Authorization': 'Bearer ' + tok }} }}),
          fetch(BASE_PATH + '/api/v1/payments/history', {{ headers: {{ 'Authorization': 'Bearer ' + tok }} }})
        ]);
        if (!meRes.ok) {{
          localStorage.removeItem(TOKEN_KEY);
          loginCard.classList.remove('hidden');
          content.classList.add('hidden');
          return;
        }}
        const me = await meRes.json();
        const pays = payRes.ok ? (await payRes.json()).payments : [];

        loginCard.classList.add('hidden');
        content.classList.remove('hidden');

        const s = me.subscription;
        let stateLabel = 'فعال';
        if (s.state === 'trial') stateLabel = 'دوره تست رایگان ۵ روزه';
        else if (s.state === 'grace_day') stateLabel = '۱ روز مهلت ارفاقی (' + toFaDigits(s.grace_hours_remaining) + ' ساعت باقیمانده)';
        else if (s.is_read_only) stateLabel = 'منقضی‌شده (حالت فقط خواندنی)';

        document.getElementById('dash-sub-box').innerHTML =
          '<div style="display:flex;align-items:center;gap:10px;margin-bottom:12px;">' +
          (STARS[s.star_color] || '') +
          '<div><strong style="font-size:1.15rem;">پلن ' + escHtml(s.plan_title_fa) + '</strong><div style="font-size:0.84rem;color:#94a3b8;">حساب: ' + escHtml(toFaDigits(me.account.phone)) + '</div></div>' +
          '</div>' +
          '<div style="background:#171a24;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px;font-size:0.9rem;">' +
          '<div>وضعیت: <strong>' + escHtml(stateLabel) + '</strong></div>' +
          '<div>روزهای باقی‌مانده: <strong>' + escHtml(toFaDigits(s.days_remaining)) + ' روز</strong></div>' +
          '</div>';

        const d = me.devices;
        document.getElementById('dash-dev-cap').textContent = toFaDigits(d.active_count) + ' از ' + toFaDigits(d.max_devices);
        document.getElementById('dash-switch-info').textContent =
          'جابه‌جایی مجاز ماهانه استفاده‌شده: ' + toFaDigits(d.switches_used_this_month) + ' از ' + toFaDigits(d.switches_limit_per_month) + ' بار';

        const devList = document.getElementById('dash-devices-list');
        if (!d.devices.length) {{
          devList.innerHTML = '<div style="color:#94a3b8;font-size:0.88rem;">هنوز دستگاه دسکتاپی متصل نشده است.</div>';
        }} else {{
          devList.innerHTML = d.devices.map(item =>
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;background:#171a24;padding:12px;border-radius:12px;">' +
            '<div><div style="font-weight:700;">' + escHtml(item.device_name) + '</div><div style="font-size:0.78rem;color:#94a3b8;">' + escHtml(item.os_info || 'دسکتاپ') + '</div></div>' +
            '<button type="button" onclick="deactivateDevice(' + Number(item.id) + ')" class="btn btn-secondary" style="padding:6px 12px;font-size:0.8rem;">خروج دستگاه</button>' +
            '</div>'
          ).join('');
        }}

        const tbody = document.getElementById('dash-payments-body');
        if (!pays.length) {{
          tbody.innerHTML = '<tr><td colspan="6" style="color:#94a3b8;">تراکنشی ثبت نشده است.</td></tr>';
        }} else {{
          tbody.innerHTML = pays.map(p =>
            '<tr><td>' + escHtml(p.invoice_no) + '</td><td>' + escHtml(p.plan_title_fa) + ' (' + escHtml(p.period_title_fa) + ')</td><td>' + formatTomanFa(p.amount_toman) + '</td><td>' + escHtml(p.ref_id || '—') + '</td><td>' + escHtml(p.created_at_shamsi || '—') + '</td><td>' + escHtml(p.status) + '</td></tr>'
          ).join('');
        }}
      }}

      window.deactivateDevice = async (devId) => {{
        const tok = localStorage.getItem(TOKEN_KEY);
        const res = await fetch(BASE_PATH + '/api/v1/devices/' + devId + '/deactivate', {{
          method: 'POST',
          headers: {{ 'Authorization': 'Bearer ' + tok }}
        }});
        const data = await res.json();
        if (!res.ok) return dashAlert(data.detail || 'خطا در خروج دستگاه', 'error');
        dashAlert('دستگاه با موفقیت آزاد شد.', 'success');
        loadDashboard();
      }};

      setupOtpSender({{
        phoneInputId: 'dl-phone',
        sendBtnId: 'dl-send-otp',
        purpose: 'login',
        basePath: BASE_PATH,
        defaultLabel: 'ارسال کد پیامکی',
        resendLabel: 'ارسال مجدد کد پیامکی',
        onSuccess: (data) => {{
          document.getElementById('dl-otp-wrap').classList.remove('hidden');
          dashAlert((data.message || 'کد تایید ارسال شد.') + (data.dev_otp ? ' (کد تست: ' + data.dev_otp + ')' : ''), 'success');
        }},
        onError: (msg) => dashAlert(msg, 'error')
      }});

      document.getElementById('dl-verify-otp').onclick = async () => {{
        const phone = document.getElementById('dl-phone').value;
        const code = document.getElementById('dl-otp').value;
        const res = await fetch(BASE_PATH + '/api/v1/auth/verify-otp', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ phone, code }})
        }});
        const data = await res.json();
        if (!res.ok) return dashAlert(data.detail || 'کد نامعتبر است', 'error');
        localStorage.setItem(TOKEN_KEY, data.session_token);
        dashAlert('خوش آمدید!', 'success');
        loadDashboard();
      }};

      document.getElementById('dl-logout').onclick = () => {{
        localStorage.removeItem(TOKEN_KEY);
        loadDashboard();
      }};

      loadDashboard();
    </script>
    """
    return render_layout("پنل اشتراک من", body, settings, active_nav="dashboard", extra_scripts=scripts, base_path=bp)


def render_payment_result_page(result: dict[str, Any], settings: Settings, base_path: str = "") -> str:
    bp = (base_path or "").rstrip("/")
    home_href = bp or "/"
    """Renders the Zibal payment callback receipt or clean error/retry card."""
    pay = result.get("payment") or {}
    ok = bool(result.get("ok"))
    msg = html.escape(str(result.get("message") or ""))

    if ok:
        star = star_svg(pay.get("star_color", "bronze"), 32)
        inv = html.escape(str(pay.get("invoice_no") or ""))
        ref_id = html.escape(str(pay.get("ref_id") or "—"))
        plan_title = html.escape(str(pay.get("plan_title_fa") or ""))
        period_title = html.escape(str(pay.get("period_title_fa") or ""))
        amount_fa = format_toman(int(pay.get("amount_toman") or 0))
        exp_shamsi = html.escape(str(result.get("expires_at_shamsi") or "ثبت شد"))

        body = f"""
        <section class="container" style="padding:48px 20px;">
          <div class="card" style="max-width:640px;margin:0 auto;border-color:rgba(34,197,94,0.4);">
            <div style="text-align:center;margin-bottom:22px;">
              <div style="display:inline-flex;align-items:center;justify-content:center;width:64px;height:64px;border-radius:50%;background:rgba(34,197,94,0.16);color:#4ade80;font-size:1.8rem;margin-bottom:12px;">✓</div>
              <h1 style="font-size:1.5rem;color:#4ade80;margin-bottom:8px;">پرداخت موفق و فعال‌سازی اشتراک</h1>
              <p style="color:#94a3b8;font-size:0.95rem;">{msg}</p>
            </div>

            <div style="background:#171a24;border-radius:14px;padding:18px;display:flex;flex-direction:column;gap:12px;font-size:0.95rem;margin-bottom:22px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span style="color:#94a3b8;">اشتراک فعال‌شده:</span>
                <span style="display:inline-flex;align-items:center;gap:6px;font-weight:700;">{star} پلن {plan_title} ({period_title})</span>
              </div>
              <div style="display:flex;justify-content:space-between;">
                <span style="color:#94a3b8;">شماره فاکتور:</span>
                <strong>{inv}</strong>
              </div>
              <div style="display:flex;justify-content:space-between;">
                <span style="color:#94a3b8;">کد رهگیری درگاه ({_gateway_label_fa(settings)}):</span>
                <strong>{ref_id}</strong>
              </div>
              <div style="display:flex;justify-content:space-between;">
                <span style="color:#94a3b8;">مبلغ پرداخت‌شده:</span>
                <strong>{amount_fa} تومان</strong>
              </div>
              <div style="display:flex;justify-content:space-between;">
                <span style="color:#94a3b8;">تاریخ پایان اعتبار:</span>
                <strong>{exp_shamsi}</strong>
              </div>
            </div>

            <div class="alert alert-info">
              اکنون نرم‌افزار نِمو را باز کنید (یا در برنامه روی دکمه بررسی مجدد اشتراک بزنید) تا اشتراک جدید به‌صورت خودکار اعمال شود.
            </div>

            <div class="no-print" style="display:flex;gap:12px;flex-wrap:wrap;">
              <a id="nemov-return-btn" href="nemov://payment-return?type=license&amp;status=success&amp;invoice={inv}" data-deep-link="nemov://payment-return?type=license&amp;status=success&amp;invoice={inv}" class="btn btn-primary" style="flex:1;display:none;">بازگشت به نرم‌افزار نِمو</a>
              <a href="{bp}/dashboard" class="btn btn-secondary" style="flex:1;">مشاهده در پنل اشتراک من</a>
              <button type="button" onclick="window.print()" class="btn btn-secondary">چاپ فاکتور</button>
            </div>
          </div>
        </section>
        """
        license_script = """
        <script>
          (function () {
            var isWinDesktop = /Windows/i.test(navigator.userAgent || "") && !/Phone|Mobile|Android/i.test(navigator.userAgent || "");
            if (!isWinDesktop) return;
            var btn = document.getElementById("nemov-return-btn");
            if (!btn) return;
            var dl = btn.getAttribute("data-deep-link") || "";
            if (!dl || dl.indexOf("nemov://") !== 0) return;
            btn.style.display = "inline-flex";
            setTimeout(function () { window.location.href = dl; }, 700);
          })();
        </script>
        """
        return render_layout("رسید پرداخت موفق", body, settings, active_nav="dashboard", extra_scripts=license_script, base_path=bp)

    retry_href = (
        f"{bp}/checkout?plan={html.escape(str(pay['plan_code']))}&amp;period={html.escape(str(pay['period_code']))}"
        if (pay.get("plan_code") and pay.get("period_code"))
        else home_href
    )
    body = f"""
    <section class="container" style="padding:48px 20px;">
      <div class="card" style="max-width:580px;margin:0 auto;border-color:rgba(239,68,68,0.4);text-align:center;">
        <div style="display:inline-flex;align-items:center;justify-content:center;width:64px;height:64px;border-radius:50%;background:rgba(239,68,68,0.16);color:#f87171;font-size:1.8rem;margin-bottom:12px;">!</div>
        <h1 style="font-size:1.45rem;color:#fca5a5;margin-bottom:10px;">تراکنش تکمیل نشد</h1>
        <p style="color:#cbd5e1;font-size:0.95rem;margin-bottom:22px;">{msg}</p>
        <div style="display:flex;gap:12px;justify-content:center;flex-wrap:wrap;">
          <a href="{retry_href}" class="btn btn-primary">تلاش مجدد برای پرداخت</a>
          <a href="{home_href}" class="btn btn-secondary">بازگشت به صفحه پلن‌ها</a>
        </div>
      </div>
    </section>
    """
    return render_layout("نتیجه تراکنش", body, settings, active_nav="plans", base_path=bp)


def render_faq_page(settings: Settings, base_path: str = "") -> str:
    """Renders searchable FAQ page."""
    bp = (base_path or "").rstrip("/")
    body = f"""
    <section class="container" style="padding:42px 20px;">
      <h1 class="section-title">سوالات متداول اشتراک و لایسنس نِمو</h1>
      <p class="section-subtitle">پاسخ کامل به پرسش‌های مربیان درباره خرید، استفاده آفلاین، چند دستگاه و تمدید اشتراک</p>
      <div class="faq-search">
        <input id="faq-filter-input" type="search" class="form-control" placeholder="جستجو در سوالات (مثلاً: آفلاین، دمو، تمدید، چند دستگاه...)" />
      </div>
      <div class="faq-list" id="faq-page-list">{_render_faq_items_html()}</div>
    </section>
    """
    scripts = """
    <script>
      const input = document.getElementById('faq-filter-input');
      if (input) {
        input.addEventListener('input', () => {
          const q = input.value.trim();
          document.querySelectorAll('#faq-page-list .faq-item').forEach(item => {
            item.style.display = (!q || item.textContent.includes(q)) ? '' : 'none';
          });
        });
      }
    </script>
    """
    return render_layout("سوالات متداول", body, settings, active_nav="faq", extra_scripts=scripts, base_path=bp)


def render_terms_page(settings: Settings, base_path: str = "") -> str:
    """Renders Terms & Conditions page aligned with Iranian eNAMAD checklist."""
    bp = (base_path or "").rstrip("/")
    body = f"""
    <section class="container" style="padding:42px 20px;">
      <div class="card" style="max-width:900px;margin:0 auto;">
        <h1 style="font-size:1.55rem;margin-bottom:18px;">قوانین و مقررات استفاده از نرم‌افزار و اشتراک نِمو</h1>
        <p style="color:#cbd5e1;margin-bottom:16px;">
          استفاده از نرم‌افزار مدیریت ورزشی نِمو (Nemov) و خرید اشتراک در سامانه رسمی <strong>nemovapp.ir/license</strong> تابع قوانین جمهوری اسلامی ایران و شرایط زیر است:
        </p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۱. دوره تست رایگان پیش از خرید</h2>
        <p style="color:#94a3b8;">برای اطمینان کامل مربیان، ۵ روز اشتراک رایگان سطح طلایی پیش از خرید ارائه می‌شود تا تمامی قابلیت‌های نرم‌افزار در محیط واقعی بررسی گردد.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۲. نحوه تحویل و فعال‌سازی</h2>
        <p style="color:#94a3b8;">تحویل اشتراک کاملاً الکترونیکی و آنی است. بلافاصله پس از تایید پرداخت در درگاه {_gateway_label_fa(settings)}، اعتبار و دسترسی پلن خریداری‌شده به حساب کاربری مربی اضافه می‌شود.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۳. مالکیت حساب و تعداد دستگاه مجاز</h2>
        <p style="color:#94a3b8;">هر اشتراک متعلق به یک مربی یا باشگاه بوده و طبق سطح انتخاب‌شده (برنزی ۱، نقره‌ای ۲، طلایی ۳ دستگاه) قابل فعال‌سازی هم‌زمان است. انتقال و جابه‌جایی دستگاه از داخل پنل کاربری به‌صورت خودکار انجام می‌شود.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۴. انقضا و حفظ اطلاعات</h2>
        <p style="color:#94a3b8;">دوره تست رایگان ۵ روزه بدون مهلت ارفاقی اضافی است و پس از روز پنجم تا خرید اشتراک وارد حالت فقط‌خواندنی می‌شود. اما پس از اتمام هر اشتراک خریداری‌شده، ۱ روز مهلت ارفاقی رایگان با همان امکانات فعال است و پس از آن داده‌های مربی دست‌نخورده باقی مانده و برنامه در حالت فقط‌خواندنی قرار می‌گیرد.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۵. شرایط بازگشت وجه</h2>
        <p style="color:#94a3b8;">با توجه به ارائه ۵ روز تست رایگان پیش از پرداخت، پس از فعال‌سازی سرویس دیجیتال امکان عودت سلیقه‌ای وجود ندارد؛ اما در صورت بروز هرگونه خطای فنی حل‌نشده از سمت نرم‌افزار یا کسر وجه ناموفق از درگاه، مبلغ مطابق ضوابط شاپرک به‌طور کامل بازگردانده می‌شود.</p>
      </div>
    </section>
    """
    return render_layout("قوانین و مقررات", body, settings, active_nav="terms", base_path=bp)


def render_privacy_page(settings: Settings, base_path: str = "") -> str:
    """Renders Privacy Policy page aligned with eNAMAD checklist."""
    bp = (base_path or "").rstrip("/")
    body = """
    <section class="container" style="padding:42px 20px;">
      <div class="card" style="max-width:900px;margin:0 auto;">
        <h1 style="font-size:1.55rem;margin-bottom:18px;">سیاست حفظ حریم خصوصی کاربران نِمو</h1>
        <p style="color:#cbd5e1;margin-bottom:16px;">
          حفظ محرمانگی اطلاعات مربیان، باشگاه‌ها و پرونده ورزشکاران بالاترین اولویت فنی سامانه نِمو است.
        </p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۱. داده‌های دریافتی در سامانه لایسنس</h2>
        <p style="color:#94a3b8;">برای احراز هویت و فعال‌سازی اشتراک، تنها شماره موبایل، نام انتخابی، تاریخچه فاکتورهای پرداخت و هش غیرقابل بازگشت شناسه دستگاه (HWID Hash) ذخیره می‌شود.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۲. امنیت رمز عبور و ارتباطات</h2>
        <p style="color:#94a3b8;">کلمات عبور با الگوریتم استاندارد PBKDF2-SHA256 هش شده و تمام ارتباطات کلاینت و وب‌سایت روی پروتکل رمزنگاری‌شده HTTPS انجام می‌پذیرد.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۳. حفاظت از داده‌های ورزشکاران و بکاپ ابری</h2>
        <p style="color:#94a3b8;">اطلاعات شاگردان، برنامه‌های تمرینی/غذایی و فایل‌های مالی صرفاً متعلق به مربی بوده و به‌هیچ‌عنوان در اختیار اشخاص ثالث یا تبلیغ‌کنندگان قرار نمی‌گیرد.</p>
      </div>
    </section>
    """
    return render_layout("حریم خصوصی", body, settings, active_nav="privacy", base_path=bp)


def render_refund_page(settings: Settings, base_path: str = "") -> str:
    """Renders Refund & Cancellation Policy page aligned with eNAMAD checklist."""
    bp = (base_path or "").rstrip("/")
    body = """
    <section class="container" style="padding:42px 20px;">
      <div class="card" style="max-width:900px;margin:0 auto;">
        <h1 style="font-size:1.55rem;margin-bottom:18px;">سیاست بازگشت وجه و لغو اشتراک نِمو</h1>
        <p style="color:#cbd5e1;margin-bottom:16px;">
          نِمو متعهد به شفافیت کامل مالی در درگاه پرداخت شاپرک و رضایت مربیان و مدیران باشگاه‌ها است.
        </p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۱. ۵ روز تست رایگان پیش از هرگونه پرداخت</h2>
        <p style="color:#94a3b8;">پیش از پرداخت هیچ وجهی، هر مربی به مدت ۵ روز کامل به سطح طلایی دسترسی رایگان دارد تا کیفیت، سرعت و تطابق نرم‌افزار با نیاز باشگاه خود را ارزیابی کند.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۲. کسر وجه ناموفق در درگاه بانکی</h2>
        <p style="color:#94a3b8;">در صورت بروز اختلال بانکی و کسر وجه بدون تایید نهایی و فعال شدن اشتراک، مبلغ طبق چرخه خودکار شبکه شاپرک (حداکثر تا ۷۲ ساعت کاری) به حساب مبدا عودت داده می‌شود.</p>
        <h2 style="font-size:1.1rem;margin:18px 0 8px;">۳. خطای فنی حل‌نشده و بررسی استرداد تا ۷ روز</h2>
        <p style="color:#94a3b8;">اگر در ۷ روز نخست پس از خرید اشتراک، خطای فنی تاییدشده‌ای مانع از بهره‌برداری نرم‌افزار بر روی سیستم استاندارد ویندوز شود و تیم پشتیبانی نتواند آن را برطرف نماید، امکان بررسی و استرداد وجه با هماهنگی پشتیبانی رسمی وجود دارد.</p>
      </div>
    </section>
    """
    return render_layout("سیاست بازگشت وجه", body, settings, active_nav="refund", base_path=bp)


def _format_support_phone_intl(raw_phone: str) -> tuple[tuple[str, ...], str]:
    """Formats Iranian mobile number into separated display segments (+98, 933, 642, 7711) and compact copy string (+989336427711)."""
    import re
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
    return ((clean,), "".join(clean.split()))


def render_about_page(settings: Settings, base_path: str = "") -> str:
    """Renders About Us page with full business identity, address, postal code, and contact details."""
    bp = (base_path or "").rstrip("/")
    phone_parts, phone_compact = _format_support_phone_intl(settings.support_phone)
    phone_parts_html = "".join(f"<span>{html.escape(part)}</span>" for part in phone_parts)
    email_esc = html.escape(settings.support_email)
    tg_esc = html.escape(settings.support_telegram)
    addr_esc = html.escape(settings.support_address)
    postal_esc = html.escape(to_persian_digits(settings.support_postal_code))
    body = f"""
    <section class="container" style="padding:42px 20px;">
      <div class="card" style="max-width:860px;margin:0 auto;">
        <h1 style="font-size:1.55rem;margin-bottom:14px;">درباره نرم‌افزار مدیریت ورزشی نِمو (Nemov)</h1>
        <p style="color:#cbd5e1;margin-bottom:16px;">
          نِمو یک نرم‌افزار تخصصی دسکتاپ برای مدیریت باشگاه‌های بدنسازی، مربیان حرفه‌ای، طراحی هوشمند برنامه تمرینی و رژیم غذایی، ارزیابی فیزیک و BMR، حسابداری شهریه و سامانه پیامکی است که با معماری ۱۰۰٪ آفلاین و همگام‌سازی ابری امن در ایران توسعه یافته است.
        </p>
        <h2 style="font-size:1.1rem;margin:18px 0 10px;">اطلاعات هویتی و راه‌های ارتباطی رسمی</h2>
        <div style="display:flex;flex-direction:column;gap:14px;background:#171a24;padding:20px;border-radius:14px;font-size:0.96rem;">
          <div><strong>صاحب امتیاز و توسعه‌دهنده:</strong> مهندس ابوالفضل صمدی کوچکسرائی</div>
          <div><strong>آدرس:</strong> {addr_esc}</div>
          <div><strong>کد پستی:</strong> {postal_esc}</div>
          <div><strong>تلفن تماس و پشتیبانی:</strong> <button type="button" class="copy-phone-btn" data-copy-phone="{html.escape(phone_compact)}" aria-label="کپی شماره تماس {html.escape(phone_compact)} در کلیپ‌بورد"><span dir="ltr" style="direction:ltr;unicode-bidi:isolate;display:inline-flex;align-items:center;gap:0.32em;white-space:nowrap;">{phone_parts_html}</span><span class="copy-phone-pill">کپی شماره</span></button></div>
          <div><strong>پست الکترونیک:</strong> <a href="mailto:{email_esc}" style="color:#6EE7B7;" dir="ltr">{email_esc}</a></div>
          <div><strong>پشتیبانی تلگرام:</strong> <a href="{tg_esc}" target="_blank" rel="noopener" style="color:#6EE7B7;" dir="ltr">@AqaSamadi</a></div>
          <div><strong>ساعات پاسخ‌گویی:</strong> همه‌روزه از ساعت ۹ تا ۲۱</div>
        </div>
      </div>
    </section>
    """
    return render_layout("درباره ما", body, settings, active_nav="about", base_path=bp)


def render_contact_page(settings: Settings, base_path: str = "") -> str:
    """Renders Contact & Support page for eNAMAD compliance."""
    bp = (base_path or "").rstrip("/")
    phone_parts, phone_compact = _format_support_phone_intl(settings.support_phone)
    phone_parts_html = "".join(f"<span>{html.escape(part)}</span>" for part in phone_parts)
    email_esc = html.escape(settings.support_email)
    tg_esc = html.escape(settings.support_telegram)
    addr_esc = html.escape(settings.support_address)
    postal_esc = html.escape(to_persian_digits(settings.support_postal_code))
    body = f"""
    <section class="container" style="padding:42px 20px;">
      <div class="card" style="max-width:760px;margin:0 auto;">
        <h1 style="font-size:1.55rem;margin-bottom:14px;">تماس با پشتیبانی رسمی نِمو</h1>
        <p style="color:#94a3b8;margin-bottom:22px;">
          در صورت بروز هرگونه سوال درباره خرید اشتراک، تغییر دستگاه، فاکتور پرداخت یا پشتیبانی فنی نرم‌افزار نِمو از راه‌های زیر با ما در ارتباط باشید:
        </p>
        <div style="display:flex;flex-direction:column;gap:14px;background:#171a24;padding:20px;border-radius:14px;font-size:0.96rem;">
          <div><strong>صاحب امتیاز و توسعه‌دهنده:</strong> مهندس ابوالفضل صمدی کوچکسرائی</div>
          <div><strong>آدرس:</strong> {addr_esc}</div>
          <div><strong>کد پستی:</strong> {postal_esc}</div>
          <div><strong>تلفن تماس و پشتیبانی:</strong> <button type="button" class="copy-phone-btn" data-copy-phone="{html.escape(phone_compact)}" aria-label="کپی شماره تماس {html.escape(phone_compact)} در کلیپ‌بورد"><span dir="ltr" style="direction:ltr;unicode-bidi:isolate;display:inline-flex;align-items:center;gap:0.32em;white-space:nowrap;">{phone_parts_html}</span><span class="copy-phone-pill">کپی شماره</span></button></div>
          <div><strong>پست الکترونیک:</strong> <a href="mailto:{email_esc}" style="color:#6EE7B7;" dir="ltr">{email_esc}</a></div>
          <div><strong>پشتیبانی تلگرام:</strong> <a href="{tg_esc}" target="_blank" rel="noopener" style="color:#6EE7B7;" dir="ltr">@AqaSamadi</a></div>
          <div><strong>ساعات پاسخ‌گویی:</strong> همه‌روزه از ساعت ۹ تا ۲۱</div>
        </div>
      </div>
    </section>
    """
    return render_layout("تماس با ما", body, settings, active_nav="contact", base_path=bp)
