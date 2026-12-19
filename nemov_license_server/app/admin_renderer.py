"""HTML renderer for the completely hidden Owner Admin Console (noindex, CSRF-protected)."""

import html
import json
from typing import Any

from .config import Settings, format_toman, to_persian_digits


def render_admin_login_page(
    admin_prefix: str,
    settings: Settings,
    error_msg: str = "",
    base_path: str = "",
) -> str:
    """Renders hidden owner login page with password + Google Authenticator TOTP input."""
    bp = (base_path or "").rstrip("/")
    prefix_esc = html.escape(f"{bp}{admin_prefix}")
    err_html = (
        f'<div class="alert alert-error">{html.escape(error_msg)}</div>'
        if error_msg
        else ""
    )
    totp_hint = (
        "الزامی — کد ۶ رقمی برنامه Google Authenticator را وارد کنید."
        if settings.admin_totp_secret
        else "اختیاری (در محیط توسعه ADMIN_TOTP_SECRET تنظیم نشده است)"
    )

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="robots" content="noindex, nofollow" />
  <title>کنسول اختصاصی مدیریت نِمو</title>
  <link rel="icon" type="image/webp" href="{bp}/static/nemov_logo.webp" />
  <link rel="stylesheet" href="{bp}/static/store.css" />
</head>
<body style="display:flex;align-items:center;justify-content:center;padding:24px;">
  <div class="card" style="width:100%;max-width:440px;border-color:rgba(220,38,38,0.35);">
    <div style="text-align:center;margin-bottom:22px;">
      <img src="{bp}/static/nemov_logo.webp" alt="Nemov" style="width:56px;height:56px;margin-bottom:10px;" />
      <h1 style="font-size:1.35rem;margin-bottom:4px;">کنسول محرمانه مالک سامانه نِمو</h1>
      <p style="font-size:0.84rem;color:#94a3b8;">دسترسی فقط برای ابوالفضل صمدی</p>
    </div>

    {err_html}

    <form method="POST" action="{prefix_esc}/login">
      <div class="form-group">
        <label class="form-label" for="adm-user">نام کاربری مدیر</label>
        <input id="adm-user" name="username" type="text" class="form-control" required autocomplete="username" />
      </div>
      <div class="form-group">
        <label class="form-label" for="adm-pass">کلمه عبور</label>
        <input id="adm-pass" name="password" type="password" class="form-control" required autocomplete="current-password" />
      </div>
      <div class="form-group">
        <label class="form-label" for="adm-totp">کد دومرحله‌ای (TOTP)</label>
        <input id="adm-totp" name="totp_code" type="text" class="form-control" maxlength="6" placeholder="۶ رقم" autocomplete="one-time-code" />
        <div style="font-size:0.76rem;color:#94a3b8;margin-top:4px;">{html.escape(totp_hint)}</div>
      </div>
      <button type="submit" class="btn btn-primary btn-block">ورود امن به کنسول مدیریت</button>
    </form>
  </div>
</body>
</html>"""


def render_admin_dashboard_page(
    admin_prefix: str,
    csrf_token: str,
    summary: dict[str, Any],
    base_path: str = "",
) -> str:
    """Renders complete Owner Operations Dashboard (KPIs, Coach Management, Live Prices, Payments, Audits)."""
    bp = (base_path or "").rstrip("/")
    home_href = bp or "/"
    prefix_esc = html.escape(f"{bp}{admin_prefix}")
    csrf_esc = html.escape(csrf_token)
    kpis = summary["kpis"]
    summary_json = json.dumps(summary, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="robots" content="noindex, nofollow" />
  <title>کنسول مدیریت مالک | نِمو</title>
  <link rel="icon" type="image/webp" href="{bp}/static/nemov_logo.webp" />
  <link rel="stylesheet" href="{bp}/static/store.css" />
  <style>
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 14px;
      margin-bottom: 24px;
    }}
    @media (max-width: 900px) {{ .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }} }}
    .kpi-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
    }}
    .kpi-label {{ font-size: 0.82rem; color: var(--muted); margin-bottom: 6px; }}
    .kpi-val {{ font-size: 1.4rem; font-weight: 700; color: #fff; }}
    .tabs-bar {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 20px;
    }}
    .small-btn {{
      padding: 6px 10px;
      border-radius: 8px;
      font-size: 0.78rem;
      font-weight: 700;
      border: 1px solid var(--border);
      background: var(--surface-3);
      color: var(--text);
      cursor: pointer;
      font-family: inherit;
    }}
    .small-btn.danger {{ background: rgba(220,38,38,0.2); border-color: rgba(220,38,38,0.45); color: #fca5a5; }}
    .small-btn.ok {{ background: rgba(34,197,94,0.2); border-color: rgba(34,197,94,0.45); color: #86efac; }}
  </style>
</head>
<body>
  <header class="site-header">
    <div class="container header-inner">
      <div class="brand">
        <img src="{bp}/static/nemov_logo.webp" alt="Nemov" />
        <div>
          <div class="brand-title">کنسول مخفی مدیریت لایسنس نِمو</div>
          <div class="brand-sub">کنترل زنده تعرفه‌ها، اشتراک‌ها، دستگاه‌ها و تراکنش‌ها</div>
        </div>
      </div>
      <div style="display:flex;gap:10px;align-items:center;">
        <a href="{home_href}" class="nav-link" target="_blank">مشاهده سایت فروش</a>
        <form method="POST" action="{prefix_esc}/logout" style="margin:0;">
          <input type="hidden" name="csrf_token" value="{csrf_esc}" />
          <button type="submit" class="small-btn danger">خروج امن</button>
        </form>
      </div>
    </div>
  </header>

  <main class="container" style="padding:28px 20px;">
    <div id="adm-alert" class="alert hidden"></div>

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">کل حساب‌های مربی</div><div class="kpi-val" id="k-total">{to_persian_digits(kpis['total_accounts'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">اشتراک پولی فعال</div><div class="kpi-val" style="color:#4ade80;" id="k-paid">{to_persian_digits(kpis['active_paid'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">دمو ۵ روزه فعال</div><div class="kpi-val" style="color:#facc15;" id="k-trial">{to_persian_digits(kpis['active_trial'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">دستگاه‌های فعال متصل</div><div class="kpi-val" id="k-devs">{to_persian_digits(kpis['active_devices'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">در روز ارفاقی</div><div class="kpi-val" style="color:#fbbf24;" id="k-grace">{to_persian_digits(kpis['grace_day'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">منقضی / فقط خواندنی</div><div class="kpi-val" style="color:#fca5a5;" id="k-exp">{to_persian_digits(kpis['expired_readonly'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">درآمد ۳۰ روز اخیر (تومان)</div><div class="kpi-val" style="color:#4ade80;" id="k-r30">{format_toman(kpis['revenue_30d_toman'])}</div></div>
      <div class="kpi-card"><div class="kpi-label">درآمد کل تاییدشده (تومان)</div><div class="kpi-val" style="color:#4ade80;" id="k-rtot">{format_toman(kpis['total_revenue_toman'])}</div></div>
    </div>

    <div class="tabs-bar">
      <button type="button" class="period-btn active" onclick="showTab('tab-coaches', this)">مربیان و اشتراک دستی</button>
      <button type="button" class="period-btn" onclick="showTab('tab-prices', this)">ویرایشگر زنده قیمت‌ها</button>
      <button type="button" class="period-btn" onclick="showTab('tab-payments', this)">تراکنش‌های مالی</button>
      <button type="button" class="period-btn" onclick="showTab('tab-audits', this)">لاگ عملیات مدیر</button>
    </div>

    <section id="tab-coaches" class="admin-tab">
      <div class="grid-2" style="margin-bottom:24px;">
        <div class="card">
          <h2 style="font-size:1.15rem;margin-bottom:14px;">صدور / تمدید / ارتقای دستی اشتراک (کارت‌به‌کارت)</h2>
          <div class="grid-2" style="gap:12px;">
            <div class="form-group">
              <label class="form-label">شماره موبایل مربی</label>
              <input id="g-phone" class="form-control" placeholder="09123456789" />
            </div>
            <div class="form-group">
              <label class="form-label">نام مربی (اختیاری)</label>
              <input id="g-name" class="form-control" placeholder="نام و نام خانوادگی" />
            </div>
            <div class="form-group">
              <label class="form-label">سطح پلن</label>
              <select id="g-plan" class="form-control">
                <option value="bronze">برنزی (۱ دستگاه)</option>
                <option value="silver" selected>نقره‌ای (۲ دستگاه)</option>
                <option value="gold">طلایی (۳ دستگاه)</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">مدت (روز)</label>
              <input id="g-days" type="number" class="form-control" value="30" min="1" max="3650" />
            </div>
            <div class="form-group">
              <label class="form-label">حالت</label>
              <select id="g-mode" class="form-control">
                <option value="replace">فعال‌سازی فوری / تغییر سطح</option>
                <option value="extend">افزودن به انتهای پلن فعلی</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">مبلغ دریافتی ثبتی در فاکتور (تومان)</label>
              <input id="g-amount" type="number" class="form-control" value="0" min="0" />
            </div>
          </div>
          <div class="form-group">
            <label class="form-label">یادداشت / شماره فیش کارت‌به‌کارت</label>
            <input id="g-note" class="form-control" placeholder="مثال: پرداخت کارت به کارت ملت" />
          </div>
          <button type="button" class="btn btn-primary" onclick="grantManualSub()">ثبت و فعال‌سازی اشتراک</button>
        </div>

        <div class="card">
          <h2 style="font-size:1.15rem;margin-bottom:14px;">جستجوی سریع مربیان</h2>
          <div style="display:flex;gap:10px;margin-bottom:14px;">
            <input id="acc-search-q" class="form-control" placeholder="جستجو بر اساس موبایل یا نام مربی..." />
            <button type="button" class="btn btn-secondary" onclick="searchCoaches()">جستجو</button>
          </div>
          <p style="font-size:0.86rem;color:#94a3b8;">
            از جدول زیر می‌توانید برای هر مربی اشتراک دستی صادر یا لغو کنید، دستگاه‌ها را ریست اضطراری کنید، سقف جابه‌جایی ماهانه را صفر کنید یا حساب متخلف را مسدود نمایید.
          </p>
        </div>
      </div>

      <div class="card">
        <div class="table-wrap">
          <table class="compare-table" style="min-width:860px;">
            <thead>
              <tr>
                <th>شناسه / موبایل</th>
                <th>نام مربی</th>
                <th>وضعیت اشتراک</th>
                <th>دستگاه‌ها و جابه‌جایی ماهانه</th>
                <th>عملیات مدیر</th>
              </tr>
            </thead>
            <tbody id="coaches-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="tab-prices" class="admin-tab hidden">
      <div class="card">
        <h2 style="font-size:1.15rem;margin-bottom:16px;">ویرایش زنده قیمت‌ها (تومان) و سقف دستگاه‌ها</h2>
        <div id="prices-editor-wrap" style="display:flex;flex-direction:column;gap:20px;"></div>
      </div>
    </section>

    <section id="tab-payments" class="admin-tab hidden">
      <div class="card">
        <h2 style="font-size:1.15rem;margin-bottom:16px;">آخرین تراکنش‌های درگاه و دستی</h2>
        <div class="table-wrap">
          <table class="compare-table" style="min-width:760px;">
            <thead>
              <tr>
                <th>فاکتور</th>
                <th>موبایل مربی</th>
                <th>پلن</th>
                <th>مبلغ (تومان)</th>
                <th>کد رهگیری</th>
                <th>تاریخ</th>
                <th>وضعیت</th>
              </tr>
            </thead>
            <tbody id="payments-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="tab-audits" class="admin-tab hidden">
      <div class="card">
        <h2 style="font-size:1.15rem;margin-bottom:16px;">تاریخچه تغییرات و عملیات مدیر</h2>
        <div class="table-wrap">
          <table class="compare-table" style="min-width:740px;">
            <thead>
              <tr>
                <th>زمان</th>
                <th>عملیات</th>
                <th>هدف</th>
                <th>جزئیات</th>
                <th>IP</th>
              </tr>
            </thead>
            <tbody id="audits-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>
  </main>

  <script>
    const ADMIN_PREFIX = {json.dumps(admin_prefix)};
    const CSRF_TOKEN = {json.dumps(csrf_token)};
    let STATE = {summary_json};

    function toFaDigits(v) {{
      const d = ['۰','۱','۲','۳','۴','۵','۶','۷','۸','۹'];
      return String(v ?? '').replace(/[0-9]/g, c => d[Number(c)]);
    }}
    function formatTomanFa(n) {{
      return toFaDigits(Number(n || 0).toLocaleString('en-US'));
    }}
    function escHtml(v) {{
      return String(v ?? '').replace(/[&<>"']/g, ch => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[ch]));
    }}
    function admAlert(msg, type='success') {{
      const el = document.getElementById('adm-alert');
      el.className = 'alert alert-' + type;
      el.textContent = msg;
      el.classList.remove('hidden');
    }}
    function showTab(id, btn) {{
      document.querySelectorAll('.admin-tab').forEach(x => x.classList.add('hidden'));
      document.getElementById(id).classList.remove('hidden');
      document.querySelectorAll('.tabs-bar .period-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
    }}

    async function postAdmin(path, body) {{
      const res = await fetch(ADMIN_PREFIX + path, {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF_TOKEN }},
        body: JSON.stringify(body || {{}})
      }});
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'خطا در اجرای عملیات');
      return data;
    }}

    async function refreshSummary() {{
      const res = await fetch(ADMIN_PREFIX + '/api/summary');
      if (res.ok) {{
        STATE = await res.json();
        document.addEventListener('click', (ev) => {{
      const fillBtn = ev.target.closest('.adm-fill-btn');
      if (fillBtn) return fillGrant(fillBtn.dataset.phone || '', fillBtn.dataset.name || '');
      const resetBtn = ev.target.closest('.adm-reset-btn');
      if (resetBtn) return resetDev(Number(resetBtn.dataset.acc), true, true);
      const revBtn = ev.target.closest('.adm-revoke-btn');
      if (revBtn) return revokeSub(Number(revBtn.dataset.acc));
      const blkBtn = ev.target.closest('.adm-block-btn');
      if (blkBtn) return toggleBlock(Number(blkBtn.dataset.acc), blkBtn.dataset.block === 'true');
      const prBtn = ev.target.closest('.adm-price-btn');
      if (prBtn) return savePrice(prBtn.dataset.plan || '', prBtn.dataset.period || '');
    }});

    renderAll();
      }}
    }}

    function renderAll() {{
      const k = STATE.kpis;
      document.getElementById('k-total').textContent = toFaDigits(k.total_accounts);
      document.getElementById('k-paid').textContent = toFaDigits(k.active_paid);
      document.getElementById('k-trial').textContent = toFaDigits(k.active_trial);
      document.getElementById('k-devs').textContent = toFaDigits(k.active_devices);
      document.getElementById('k-grace').textContent = toFaDigits(k.grace_day);
      document.getElementById('k-exp').textContent = toFaDigits(k.expired_readonly);
      document.getElementById('k-r30').textContent = formatTomanFa(k.revenue_30d_toman);
      document.getElementById('k-rtot').textContent = formatTomanFa(k.total_revenue_toman);

      renderAccounts(STATE.accounts);
      renderPrices(STATE.plans);

      document.getElementById('payments-tbody').innerHTML = (STATE.recent_payments || []).map(p =>
        '<tr><td>' + escHtml(p.invoice_no) + '</td><td>' + escHtml(toFaDigits(p.phone)) + '</td><td>' + escHtml(p.plan_title_fa + ' (' + p.period_title_fa + ')') + '</td><td>' + formatTomanFa(p.amount_toman) + '</td><td>' + escHtml(p.ref_id || '—') + '</td><td>' + escHtml(p.created_at_shamsi || '—') + '</td><td>' + escHtml(p.status) + '</td></tr>'
      ).join('') || '<tr><td colspan="7">تراکنشی ثبت نشده است.</td></tr>';

      document.getElementById('audits-tbody').innerHTML = (STATE.recent_audits || []).map(a =>
        '<tr><td>' + escHtml(a.created_at_shamsi || '') + '</td><td>' + escHtml(a.action) + '</td><td>' + escHtml(a.target_type + ':' + a.target_id) + '</td><td style="font-size:0.78rem;direction:ltr;">' + escHtml(JSON.stringify(a.details)) + '</td><td>' + escHtml(a.ip_address) + '</td></tr>'
      ).join('') || '<tr><td colspan="5">لاگی ثبت نشده است.</td></tr>';
    }}

    function renderAccounts(rows) {{
      document.getElementById('coaches-tbody').innerHTML = (rows || []).map(acc => {{
        const s = acc.subscription;
        const d = acc.devices;
        return '<tr>' +
          '<td><strong>' + escHtml(toFaDigits(acc.phone)) + '</strong><div style="font-size:0.76rem;color:#94a3b8;">#' + Number(acc.id) + (acc.is_blocked ? ' • مسدود' : '') + '</div></td>' +
          '<td>' + escHtml(acc.full_name || '—') + '</td>' +
          '<td><strong>' + escHtml(s.plan_title_fa) + '</strong> (' + escHtml(s.state) + ')<div style="font-size:0.78rem;color:#94a3b8;">' + toFaDigits(s.days_remaining) + ' روز باقیمانده</div></td>' +
          '<td>' + toFaDigits(d.active_count) + '/' + toFaDigits(d.max_devices) + ' دستگاه<div style="font-size:0.76rem;color:#94a3b8;">تغییر ماهانه: ' + toFaDigits(d.switches_used_this_month) + '/' + toFaDigits(d.switches_limit_per_month) + '</div></td>' +
          '<td style="display:flex;gap:6px;flex-wrap:wrap;justify-content:center;">' +
            '<button type="button" class="small-btn ok adm-fill-btn" data-phone="' + escHtml(acc.phone) + '" data-name="' + escHtml(acc.full_name) + '">شارژ دستی</button>' +
            '<button type="button" class="small-btn adm-reset-btn" data-acc="' + Number(acc.id) + '">ریست دستگاه و سهمیه</button>' +
            '<button type="button" class="small-btn danger adm-revoke-btn" data-acc="' + Number(acc.id) + '">لغو اشتراک</button>' +
            '<button type="button" class="small-btn ' + (acc.is_blocked ? 'ok' : 'danger') + ' adm-block-btn" data-acc="' + Number(acc.id) + '" data-block="' + (!acc.is_blocked) + '">' + (acc.is_blocked ? 'رفع مسدودی' : 'مسدود') + '</button>' +
          '</td>' +
        '</tr>';
      }}).join('') || '<tr><td colspan="5">مربی یافت نشد.</td></tr>';
    }}

    function renderPrices(plans) {{
      document.getElementById('prices-editor-wrap').innerHTML = (plans || []).map(pl =>
        '<div style="background:#171a24;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:16px;">' +
          '<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px;">' +
            '<strong>پلن ' + escHtml(pl.title_fa) + ' (' + escHtml(pl.code) + ')</strong>' +
            '<div style="display:flex;align-items:center;gap:8px;"><span style="font-size:0.84rem;color:#94a3b8;">سقف دستگاه:</span><input id="md-' + escHtml(pl.code) + '" type="number" class="form-control" style="width:90px;padding:6px 10px;" value="' + Number(pl.max_devices) + '" min="1" max="50" /></div>' +
          '</div>' +
          '<div class="kpi-grid" style="margin-bottom:0;">' +
            (pl.prices || []).map(pr =>
              '<div style="background:#11131a;padding:12px;border-radius:12px;border:1px solid rgba(255,255,255,0.06);">' +
                '<div style="font-weight:700;margin-bottom:6px;">' + escHtml(pr.title_fa) + '</div>' +
                '<input id="pr-' + escHtml(pl.code) + '-' + escHtml(pr.period_code) + '" type="number" class="form-control" style="padding:8px;margin-bottom:8px;" value="' + Number(pr.price_toman) + '" />' +
                '<button type="button" class="small-btn ok adm-price-btn" style="width:100%;" data-plan="' + escHtml(pl.code) + '" data-period="' + escHtml(pr.period_code) + '">ذخیره قیمت</button>' +
              '</div>'
            ).join('') +
          '</div>' +
        '</div>'
      ).join('');
    }}

    window.fillGrant = (phone, name) => {{
      document.getElementById('g-phone').value = phone;
      document.getElementById('g-name').value = name;
      window.scrollTo({{ top: 0, behavior: 'smooth' }});
    }};

    window.grantManualSub = async () => {{
      try {{
        await postAdmin('/api/subscriptions/grant', {{
          phone: document.getElementById('g-phone').value,
          full_name: document.getElementById('g-name').value,
          plan_code: document.getElementById('g-plan').value,
          duration_days: Number(document.getElementById('g-days').value || 30),
          mode: document.getElementById('g-mode').value,
          amount_toman: Number(document.getElementById('g-amount').value || 0),
          note: document.getElementById('g-note').value
        }});
        admAlert('اشتراک دستی با موفقیت ثبت شد.');
        refreshSummary();
      }} catch (e) {{ admAlert(e.message, 'error'); }}
    }};

    window.savePrice = async (planCode, periodCode) => {{
      try {{
        const priceVal = Number(document.getElementById('pr-' + planCode + '-' + periodCode).value);
        const mdVal = Number(document.getElementById('md-' + planCode).value);
        await postAdmin('/api/plans/price', {{
          plan_code: planCode,
          period_code: periodCode,
          price_toman: priceVal,
          max_devices: mdVal
        }});
        admAlert('قیمت ' + planCode + ' (' + periodCode + ') با موفقیت ذخیره شد و هم‌اکنون در سایت فعال است.');
        refreshSummary();
      }} catch (e) {{ admAlert(e.message, 'error'); }}
    }};

    window.resetDev = async (accId, deactAll, resetQuota) => {{
      try {{
        await postAdmin('/api/accounts/' + accId + '/devices/reset', {{
          deactivate_all: deactAll,
          reset_switch_quota: resetQuota
        }});
        admAlert('دستگاه‌ها و سهمیه تعویض حساب #' + accId + ' ریست شد.');
        refreshSummary();
      }} catch (e) {{ admAlert(e.message, 'error'); }}
    }};

    window.revokeSub = async (accId) => {{
      try {{
        await postAdmin('/api/subscriptions/revoke', {{ account_id: accId, reason: 'لغو توسط مالک سیستم' }});
        admAlert('اشتراک حساب #' + accId + ' لغو شد.');
        refreshSummary();
      }} catch (e) {{ admAlert(e.message, 'error'); }}
    }};

    window.toggleBlock = async (accId, blocked) => {{
      try {{
        await postAdmin('/api/accounts/' + accId + '/block', {{ blocked }});
        admAlert(blocked ? 'حساب مسدود شد.' : 'رفع مسدودی انجام شد.');
        refreshSummary();
      }} catch (e) {{ admAlert(e.message, 'error'); }}
    }};

    window.searchCoaches = async () => {{
      const q = document.getElementById('acc-search-q').value;
      const res = await fetch(ADMIN_PREFIX + '/api/accounts?q=' + encodeURIComponent(q));
      if (res.ok) {{
        const data = await res.json();
        renderAccounts(data.accounts);
      }}
    }};

    document.addEventListener('click', (ev) => {{
      const fillBtn = ev.target.closest('.adm-fill-btn');
      if (fillBtn) return fillGrant(fillBtn.dataset.phone || '', fillBtn.dataset.name || '');
      const resetBtn = ev.target.closest('.adm-reset-btn');
      if (resetBtn) return resetDev(Number(resetBtn.dataset.acc), true, true);
      const revBtn = ev.target.closest('.adm-revoke-btn');
      if (revBtn) return revokeSub(Number(revBtn.dataset.acc));
      const blkBtn = ev.target.closest('.adm-block-btn');
      if (blkBtn) return toggleBlock(Number(blkBtn.dataset.acc), blkBtn.dataset.block === 'true');
      const prBtn = ev.target.closest('.adm-price-btn');
      if (prBtn) return savePrice(prBtn.dataset.plan || '', prBtn.dataset.period || '');
    }});

    renderAll();
  </script>
</body>
</html>"""
