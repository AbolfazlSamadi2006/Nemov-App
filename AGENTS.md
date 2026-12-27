# Project Rules: Surgical Scope Isolation & Safety Protocol

1. **Strict Scope Isolation (عدم دستکاری بخش‌های نامربوط)**:
   - Only touch the exact components, functions, or files specified by the user.
   - Never modify unrelated styling, colors, layout, or logic.

2. **Automated Pre-Change Backup (بکاپ‌گیری خودکار قبل از هر تغییر)**:
   - Always run the backup script before making code changes:
     `.\venv\Scripts\python.exe C:\Users\user\.gemini\config\skills\isolated-changes\scripts\create_backup.py -p . -a Nemov -t <change_tag>`
   - Backups reside in: `C:\Users\user\.gemini\antigravity\project_backups`

3. **Pre-Existing / Unrelated Errors Policy**:
   - If unrelated errors or bugs are found, DO NOT fix them automatically; report them to the user and wait for explicit instructions.

4. **Mandatory Indirect Dependencies**:
   - Only apply indirect changes if strictly necessary for the requested feature/fix to work. Document and explain them clearly.

5. **Post-Change Verification**:
   - Verify using `git diff` that no unintended files or lines were touched.

6. **Codebase & API Consistency Verification (تطابق کامل متدها، مدل‌ها و متغیرها با ساختار موجود)**:
   - Always inspect existing definitions, signatures, and usage patterns before calling or referencing them.

7. **Mandatory Post-Change Visual & Functional QA Inspection (بررسی و کنترل کیفیت ظاهری و عملکردی پس از هر تغییر)**:
   - Whenever adding a feature or applying a modification (UI widgets, tables, buttons, PDFs, Excel exports, layouts, or logic), ALWAYS perform an end-to-end visual and functional verification of the modified component before delivering the final result.
   - Check geometry, alignment, margins/padding, clipping/truncation, text direction (RTL/BiDi), and runtime behavior using test renders, geometry checks, or verification scripts.
   - Meticulously inspect all micro and macro details (spacing uniformity between adjacent buttons, padding from cell and container borders, zero clipping of button corners, text or icons, and complete visibility across all resolutions).
   - Proactively detect and fix any visual distortion, overlap, clipping, or bug in the modified target so the delivered output is 100% complete and flawless.

8. **Mandatory Post-Change GitHub Push Confirmation (پرسش اجباری برای پوش به گیتهاب پس از هر تغییر با پیش‌فرض بله)**:
   - After completing each task/change and verifying QA, ALWAYS ask the user whether they want to commit and push the changes (including any newly generated setup installer if requested) to GitHub.
   - The default option/recommendation must always be Yes (بله).

9. **Mandatory Post-Change Unit Testing & Installer Exclusion (تست واحد اجباری پس از هر تغییر و عدم درج در نصاب)**:
   - After every code modification or new feature, ALWAYS write and execute unit tests under `tests/` covering normal, boundary, varied (Persian/English/empty/invalid), and edge-case inputs to guarantee every function and call path works error-free.
   - Unit tests are strictly for developer verification and MUST NEVER be packaged into coach/end-user setup installers (`dist\Nemov` / `Nemov_Setup_v*.exe`); keep `'tests'` excluded in `Nemov.spec` and exclude `tests/` in installer packaging.

10. **Enhanced Qt6 Visual QA & UI Hygiene Standards (استانداردهای تکمیلی کنترل کیفیت بصری و جزئیات Qt6)**:
    - During Visual QA on scrollable views or tall dialogs, ALWAYS capture the **full visible content (including scrolled bottom sections)** and **interactive states (`hover` / `active` / `error`)** — never leave bottom buttons or hover borders uninspected outside the screenshot frame.
    - Never use `border: dashed` on rounded Qt6 widgets/buttons (`border-radius > 0`), because Qt6 renders dashed rounded borders as jagged dots (especially on hover); always use crisp `solid` borders.
    - Always match `setIconSize(QSize(N, N))` 1:1 with `@2x` DPR `QPainter` icon generation size `N` to prevent upscaling blur.
    - Proactively check and fix RTL/BiDi consistency on all Persian labels, buttons, and `QTextEdit`/`QLineEdit` placeholders (avoid mixed Latin tokens or trailing `...` that visually flip in Qt6 RTL), and re-run tests + Visual QA after every fix.

11. **Mandatory Existing-Test Synchronization (همگام‌سازی اجباری تست‌های موجود پس از هر تغییر)**:
    - Whenever modifying, redesigning, or adding any UI component, widget, dialog, or logic, ALWAYS search `tests/` for existing assertions referencing the modified symbols, widgets, object names, or styles and update any outdated test assertions in the same change.
    - Run all affected existing test suites (not only newly added tests) before finishing so subsequent test runs never produce false-positive failures caused by stale assertions.

12. **Mandatory Test Database & Draft Isolation (جداسازی اجباری دیتابیس و پیش‌نویس‌های تست از داده‌های واقعی)**:
    - Never run unit, integration, or QA tests against the production SQLite database (`data/nemov.db`, `%APPDATA%\Nemov\data\nemov.db`) or the real `data/drafts/` folder.
    - Always run tests on an isolated temporary SQLite database (`NEMOV_TEST_DB_PATH`) and isolated temporary drafts directory (`NEMOV_TEST_ISOLATE_DRAFTS=1`), and delete all temporary test artifacts on teardown.
    - Always verify after running tests that `data/nemov.db` (size/hash/mtime) and `data/drafts/` remain 100% untouched.

