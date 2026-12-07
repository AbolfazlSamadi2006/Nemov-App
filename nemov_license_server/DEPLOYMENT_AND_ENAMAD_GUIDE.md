# راهنمای استقرار تولید (`nemov_license_server`), دریافت اینماد و فعال‌سازی زرین‌پال (فاز ۷)

این راهنما مراحل عملی راه‌اندازی سرویس مرکزی لایسنس و پرداخت نِمو روی **Runflare + PostgreSQL**، اتصال دامنه **`license.nemovapp.ir`**، دریافت **اینماد (eNAMAD)** و **درگاه رسمی زرین‌پال (Zarinpal)** و انتشار نسخه جدید نصاب ویندوز را به صورت گام‌به‌گام پوشش می‌دهد.

> **هشدار امنیتی:** هرگز مقادیر `LICENSE_ED25519_PRIVATE_KEY_B64`، `SESSION_SECRET_KEY`، `ADMIN_PASSWORD_HASH`، `ADMIN_TOTP_SECRET` یا توکن‌های پیامک/زرین‌پال را در گیت یا کد کلاینت ذخیره و کامیت نکنید.

---

## ۱. تولید کلیدهای اختصاصی و رمزهای پروداکشن (محلی)

پیش از ساخت سرویس در رانفلر، روی سیستم خود دستور زیر را اجرا کنید:

```powershell
.\venv\Scripts\python.exe nemov_license_server\scripts\generate_prod_secrets.py --admin-username abolfazl
```

خروجی این اسکریپت سه بخش تولید می‌کند:
1. متغیرهای محرمانه سرور لایسنس (`LICENSE_ED25519_PRIVATE_KEY_B64`, `SESSION_SECRET_KEY`, `ADMIN_SECRET_PATH`, `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `ADMIN_TOTP_SECRET`) برای ثبت در **Runflare Env**.
2. کلید عمومی **`NEMOV_LICENSE_PUBLIC_KEY_B64`** برای پین‌کردن درون برنامه دسکتاپ (`config.py`).
3. لینک **`GOOGLE_AUTHENTICATOR_URI`** و رمز عبور ادمین جهت ذخیره در Password Manager و افزودن به برنامه Google Authenticator.

---

## ۲. ساخت سرویس و دیتابیس در Runflare (`nemov_license_server`)

1. در پنل **Runflare** یک دیتابیس **PostgreSQL** جدید بسازید و رشته اتصال آن (`postgres://...` یا `postgresql://...`) را کپی کنید.
2. یک سرویس اپلیکیشن جدید از مخزن GitHub یا آپلود پوشه `nemov_license_server` بسازید:
   - **Root Directory / Build Context:** `nemov_license_server`
   - **Port:** `8000` (در `Dockerfile` با `sh -c` از `${PORT:-8000}` و `--workers 2` استفاده می‌شود و `startup_lock` با قفل `pg_advisory_lock` شروع هم‌زمان چند ورکر را روی PostgreSQL کاملاً ایمن می‌کند).
3. متغیرهای محیطی زیر را در **Runflare Environment Variables** تنظیم کنید:

| متغیر | توضیح / مقدار |
| :--- | :--- |
| `DATABASE_URL` | رشته اتصال PostgreSQL ساخته‌شده در رانفلر |
| `LICENSE_ED25519_PRIVATE_KEY_B64` | خروجی بخش `[1]` اسکریپت `generate_prod_secrets.py` |
| `SESSION_SECRET_KEY` | رشته ۶۴ کاراکتری hex خروجی اسکریپت |
| `SMS_API_KEY` | کلید API سرویس SMS.ir |
| `SMS_OTP_TEMPLATE_ID` | شناسه قالب OTP در SMS.ir (پیش‌فرض: `585804`) |
| `OTP_DEV_ECHO` | حتماً **`false`** در پروداکشن |
| `PUBLIC_BASE_URL` | `https://license.nemovapp.ir` |
| `MAIN_SITE_URL` | `https://nemovapp.ir` |
| `ZARINPAL_SANDBOX` | در تست اولیه **`true`**؛ پس از دریافت درگاه واقعی **`false`** |
| `ZARINPAL_MERCHANT_ID` | مرچنت‌آیدی ۳۶ کاراکتری زرین‌پال |
| `ADMIN_SECRET_PATH` | مسیر تصادفی مخفی خروجی اسکریپت (مسیر `/admin` مسدود است) |
| `ADMIN_USERNAME` | نام کاربری مالک (مثلاً `abolfazl`) |
| `ADMIN_PASSWORD_HASH` | هش PBKDF2 خروجی اسکریپت (`ADMIN_PASSWORD` ساده را در پروداکشن نگذارید) |
| `ADMIN_TOTP_SECRET` | کلید Base32 اختصاصی Google Authenticator |
| `ENAMAD_ID` / `ENAMAD_CODE` | پس از ثبت اینماد تکمیل شود |

---

## ۳. اتصال دامنه `license.nemovapp.ir` و DNS در ArvanCloud

1. در بخش Domains سرویس جدید در Runflare، زیر دامنه `license.nemovapp.ir` را اضافه کنید و مقدار CNAME یا IP ارائه‌شده را بردارید.
2. در پنل DNS سایت **ArvanCloud** برای دامنه `nemovapp.ir`:
   - رکورد `license` از نوع `CNAME` (یا `A`) را به مقصد Runflare اضافه کنید.
   - برای جلوگیری از اختلال گواهی SSL در اولین صدور، ابر نارنجی Arvan را موقتاً خاموش (DNS Only) بگذارید تا گواهی SSL در Runflare صادر شود، سپس تنظیم دلخواه را اعمال کنید.

---

## ۴. تست زنده (Live Smoke Test & Sandbox E2E)

پس از دیپلوی موفق:
1. سلامت و ریسپانس‌های عمومی را چک کنید:
   - `GET https://license.nemovapp.ir/health` ← `{"status": "ok"}`
   - `GET https://license.nemovapp.ir/api/v1/public-key` ← مطابقت دقیق کلید عمومی با `NEMOV_LICENSE_PUBLIC_KEY_B64`
   - `GET https://license.nemovapp.ir/api/v1/plans` ← نمایش سه پلن برنزی، نقره‌ای و طلایی با قیمت‌های مصوب
   - `GET https://license.nemovapp.ir/admin` ← پاسخ `404`
2. با شماره موبایل تست وارد صفحه `https://license.nemovapp.ir/checkout?plan=silver&period=monthly` شوید، کد OTP واقعی پیامک را وارد کنید و فرآیند پرداخت سندباکس (`ZARINPAL_SANDBOX=true`) و بازگشت خودکار به `/dashboard` را یک‌بار کامل تست کنید.
3. از کلاینت دسکتاپ نِمو با نسخه تست به همین حساب متصل شوید و فعال‌سازی دستگاه و سینک کلود را چک کنید.

---

## ۵. دریافت اینماد (eNAMAD) و فعال‌سازی در هر دو سرویس

1. وارد سامانه **enamad.ir** شوید و درخواست ثبت دامنه اصلی **`nemovapp.ir`** (و در صورت نیاز معرفی `license.nemovapp.ir` به عنوان درگاه خرید اشتراک یا ثبت زیر دامنه) را تکمیل کنید.
2. صفحات الزامی برای کارشناسان اینماد هم‌اکنون در هر دو سایت آماده‌اند و در فوتر لینک شده‌اند:
   - قوانین و مقررات: `/terms`
   - حریم خصوصی: `/privacy`
   - شرایط بازپرداخت و گارانتی بازگشت وجه: `/refund`
   - تماس با ما و نشانی پشتیبانی: `/contact`
3. برای تایید مالکیت و نمایش نشان، پس از صدور کد تایید/اسکریپت توسط اینماد:
   - در **هر دو** سرویس Runflare (`nemov_cloud_server` برای `nemovapp.ir` و `nemov_license_server` برای `license.nemovapp.ir`) متغیرهای `ENAMAD_ID` و `ENAMAD_CODE` را قرار دهید.
   - هر دو سرور به صورت خودکار نشان رسمی را با بارگذاری بهینه (`<!-- ENAMAD_SEAL_SLOT -->` / `loading="lazy"`) در فوتر نمایش می‌دهند.

---

## ۶. دریافت درگاه رسمی زرین‌پال (Zarinpal Live Switch)

1. در پنل **zarinpal.com** مدارک و سایت `nemovapp.ir` / `license.nemovapp.ir` را به همراه لینک قوانین و اینماد ثبت کنید.
2. پس از تایید شاپرک و زرین‌پال، **Merchant ID** واقعی را دریافت کنید.
3. در تنظیمات Runflare سرویس `nemov_license_server` این دو متغیر را تغییر دهید و سرویس را Restart کنید:
   - `ZARINPAL_MERCHANT_ID=<Merchant-ID-واقعی>`
   - `ZARINPAL_SANDBOX=false`
4. یک خرید آزمایشی با مبلغ واقعی (یا پلن تست موقت ادمین) انجام دهید و از وریفای موفق و ثبت تراکنش در تب **تراکنش‌ها** در پنل مخفی ادمین مطمئن شوید.

---

## ۷. پین کردن کلید عمومی در کلاینت دسکتاپ و ساخت نصاب جدید ویندوز

1. در فایل [`config.py`](../../config.py)، کلید عمومی تولیدشده در مرحله ۱ را به عنوان مقدار پیش‌فرض `LICENSE_PUBLIC_KEY_B64` تنظیم کنید و حالت اعمال را انتخاب نمایید (`soft` یا `strict`).
2. شماره نسخه را در `config.py`، `installer.nsi`، `README.md` و یادداشت انتشار به‌روزرسانی کنید.
3. مطمئن شوید `Nemov.spec` پوشه‌های توسعه (`tests`, `pytest`, `nemov_license_server`, `nemov_cloud_server`) را از پکیج نهایی حذف (`excludes`) می‌کند.
4. بیلد PyInstaller و سپس ساخت فایل نصاب با NSIS:
   ```powershell
   .\venv\Scripts\pyinstaller.exe Nemov.spec --noconfirm
   & "C:\Program Files (x86)\NSIS\makensis.exe" installer.nsi
   ```
5. نصاب ساخته‌شده (`dist\Nemov_Setup_v*.exe`) را روی محیط تمیز تست کنید و در **GitHub Releases** منتشر نمایید.
