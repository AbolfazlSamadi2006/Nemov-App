import os
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication, QPushButton

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from nemov.auth.authentication import CurrentUser
from nemov.services.draft_service import DraftService
from nemov.utils.theme_manager import ThemeManager

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch\draft_ux_qa"
)


class TestDraftUxAndSidebarReadButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_draft_ux_"))
        self.drafts_dir = self.tmp_dir / "drafts"
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir = self.tmp_dir / "backups"
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        self.appdata_dir = self.tmp_dir / "appdata"
        self.appdata_dir.mkdir(parents=True, exist_ok=True)

        self.orig_backups = config.BACKUPS_DIR
        self.orig_appdata = config.APPDATA_DATA_DIR
        config.BACKUPS_DIR = self.backups_dir
        config.APPDATA_DATA_DIR = self.appdata_dir

        self.coach = SimpleNamespace(
            id=1,
            username="coach_ux",
            full_name="مربی تست",
            display_name="مربی تست",
            phone="09120001122",
            role="admin",
            is_admin=True,
        )
        self.mock_member = SimpleNamespace(
            id=10,
            full_name="ورزشکار تست",
            first_name="ورزشکار",
            last_name="تست",
            phone="09123334455",
            trainer_name="مربی تست",
            membership_type="12_sessions",
            membership_expire_shamsi="1405/12/01",
            status="active",
            photo_path="",
            height_cm=178.0,
            initial_weight_kg=76.0,
            birth_date_shamsi="1375/05/10",
            gender="male",
            activity_level="moderately_active",
        )
        self._widgets_to_dispose = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        for w in reversed(getattr(self, "_widgets_to_dispose", [])):
            try:
                binder = getattr(w, "_draft_binder", None)
                if binder is not None:
                    binder.clear_draft(rotate_id=False, emit_signal=False)
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets_to_dispose = []
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        import gc
        gc.collect()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        config.BACKUPS_DIR = self.orig_backups
        config.APPDATA_DATA_DIR = self.orig_appdata
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _service_Isolation_stack(self, pending_update: bool = False, daily_unread=None):
        """Returns an ExitStack isolating drafts dir, DB queries, update checks, and CurrentUser."""
        stack = ExitStack()
        daily_members, daily_exp = daily_unread if daily_unread is not None else ([], [])
        stack.enter_context(
            patch("nemov.services.draft_service._get_drafts_dirs", return_value=[self.drafts_dir])
        )
        stack.enter_context(patch.object(CurrentUser, "get", return_value=self.coach))
        stack.enter_context(
            patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="نمو")
        )
        stack.enter_context(patch("nemov.services.branding_service.BrandingService.save_selected_theme_id"))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_all_members", return_value=[self.mock_member]))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_member_by_id", return_value=self.mock_member))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_health_record", return_value=None))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_medical_documents", return_value=[]))
        stack.enter_context(patch("nemov.services.assessment_service.AssessmentService.get_member_assessments", return_value=[]))
        stack.enter_context(patch("nemov.services.nutrition_service.NutritionService.get_all_foods", return_value=[]))
        stack.enter_context(patch("nemov.services.nutrition_service.NutritionService.get_all_plans", return_value=[]))
        stack.enter_context(patch("nemov.services.workout_service.WorkoutService.get_all_exercises", return_value=[]))
        stack.enter_context(patch("nemov.services.workout_service.WorkoutService.get_all_plans", return_value=[]))
        stack.enter_context(
            patch(
                "nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications",
                return_value=(daily_members, daily_exp),
            )
        )
        stack.enter_context(
            patch("nemov.services.update_service.UpdateService.is_notification_pending", return_value=pending_update)
        )
        stack.enter_context(
            patch("nemov.services.update_service.UpdateService.get_latest_info", return_value={"tag_name": "v3.5.0"})
        )
        return stack

    def test_01_sidebar_mark_all_read_visibility_and_update_seen(self):
        from nemov.views.components.sidebar import Sidebar

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)

        # Case A: Draft-only state -> ✓✓ MUST be hidden
        with self._service_Isolation_stack(pending_update=False, daily_unread=([], [])):
            DraftService.save_draft(
                draft_id="d_only_1",
                section="nutrition_editor",
                section_title="برنامه‌ریزی تغذیه",
                title="برنامه غذایی",
                summary="۲ ماده غذایی",
                payload={"title": "برنامه غذایی"},
            )
            sb = Sidebar()
            self._widgets_to_dispose.append(sb)
            sb.resize(230, 760)
            sb.show()
            self.app.processEvents()

            self.assertFalse(sb.unified_notif_card.isVisible())
            self.assertEqual(sb._total_notifs, 1)
            self.assertEqual(sb.btn_notif_bell._unread_count, 1)
            self.assertTrue(any(it["category"] == "draft" for it in sb._notif_items))
            self.assertTrue(sb.btn_mark_all_read.isHidden())
            sb.grab().save(str(QA_OUT_DIR / "sidebar_draft_only_no_check.png"))
            sb.close()

        # Case B: Daily + update notification alongside draft -> ✓✓ MUST be visible,
        # and clicking it marks both daily & update notifications read while keeping the draft.
        state = {"update_pending": True, "daily": ([], [(self.mock_member, 0, 99)])}
        with (
            patch("nemov.services.draft_service._get_drafts_dirs", return_value=[self.drafts_dir]),
            patch.object(CurrentUser, "get", return_value=self.coach),
            patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="نمو"),
            patch(
                "nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications",
                side_effect=lambda: state["daily"],
            ),
            patch(
                "nemov.services.notification_service.NotificationService.mark_all_as_read",
                side_effect=lambda: state.__setitem__("daily", ([], [])) or 1,
            ),
            patch(
                "nemov.services.update_service.UpdateService.is_notification_pending",
                side_effect=lambda: state["update_pending"],
            ),
            patch(
                "nemov.services.update_service.UpdateService.get_latest_info",
                return_value={"tag_name": "v3.5.0"},
            ),
            patch(
                "nemov.services.update_service.UpdateService.mark_notification_seen",
                side_effect=lambda: state.__setitem__("update_pending", False),
            ) as mock_mark_update,
        ):
            sb = Sidebar()
            self._widgets_to_dispose.append(sb)
            sb.resize(230, 760)
            sb.show()
            self.app.processEvents()

            self.assertFalse(sb.unified_notif_card.isVisible())
            self.assertEqual(sb._total_notifs, 3)
            self.assertEqual(sb.btn_notif_bell._unread_count, 3)
            self.assertFalse(sb.btn_mark_all_read.isHidden())
            sb.grab().save(str(QA_OUT_DIR / "sidebar_with_notif_has_check.png"))

            sb.on_mark_all_notifications_read()
            self.app.processEvents()

            mock_mark_update.assert_called_once()
            self.assertFalse(state["update_pending"])
            self.assertTrue(sb.btn_mark_all_read.isHidden())
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)
            self.assertEqual(len(DraftService.list_drafts()), 1)
            sb.close()

    def test_02_sidebar_x_resets_live_in_memory_editor_and_prevents_resave(self):
        from nemov.views.main_window import MainWindow

        with (
            self._service_Isolation_stack(),
            patch.object(MainWindow, "_trigger_startup_cloud_sync"),
            patch.object(MainWindow, "_trigger_license_heartbeat"),
            patch("nemov.services.autosave_service.AutoSaveManager.flush_local_sync"),
        ):
            mw = MainWindow()
            self._widgets_to_dispose.append(mw)
            try:
                mw.resize(1180, 720)
                mw.show()
                self.app.processEvents()

                # 1. NutritionEditorView: create draft, confirm banner stays hidden during live typing,
                #    then appears upon return, and sidebar ✕ resets live form + banner
                mw.sidebar.navigate("nutrition")
                self.app.processEvents()
                mw.view_nutrition.txt_title.setText("رژیم کات تست")
                mw.view_nutrition._snapshot_change()
                nut_id = mw.view_nutrition.get_active_draft_id()
                self.assertTrue(mw.view_nutrition._draft_binder.flush_now())
                self.assertFalse(mw.view_nutrition.draft_banner.isVisible())

                mw.sidebar.navigate("dashboard")
                self.app.processEvents()
                mw.sidebar.navigate("nutrition")
                self.app.processEvents()
                self.assertTrue(mw.view_nutrition.draft_banner.isVisible())

                mw.sidebar.navigate("dashboard")
                self.app.processEvents()
                self.assertNotIn(nut_id, mw.sidebar._excluded_draft_ids)

                del_btn = next(
                    b for b in mw.sidebar.notif_items_container.findChildren(QPushButton) if b.text() == "✕"
                )
                del_btn.click()
                self.app.processEvents()

                self.assertIsNone(DraftService.get_draft(nut_id))
                self.assertFalse(mw.view_nutrition.has_unfinished_work())
                self.assertFalse(mw.view_nutrition.draft_banner.isVisible())

                # Returning to nutrition and flushing all binders MUST keep 0 drafts
                mw.sidebar.navigate("nutrition")
                mw.sidebar.navigate("dashboard")
                self.assertEqual(DraftService.flush_all_binders(), 0)
                self.assertEqual(DraftService.list_drafts(), [])

                # 2. WorkoutEditorView: same full round-trip
                mw.sidebar.navigate("workouts")
                self.app.processEvents()
                mw.view_workouts.txt_title.setText("برنامه قدرتی تست")
                mw.view_workouts._snapshot_change()
                wrk_id = mw.view_workouts.get_active_draft_id()
                self.assertTrue(mw.view_workouts._draft_binder.flush_now())
                self.assertFalse(mw.view_workouts.draft_banner.isVisible())

                mw.sidebar.navigate("dashboard")
                self.app.processEvents()
                mw.sidebar.navigate("workouts")
                self.app.processEvents()
                self.assertTrue(mw.view_workouts.draft_banner.isVisible())

                mw.sidebar.navigate("dashboard")
                self.app.processEvents()
                del_btn = next(
                    b for b in mw.sidebar.notif_items_container.findChildren(QPushButton) if b.text() == "✕"
                )
                del_btn.click()
                self.app.processEvents()

                self.assertIsNone(DraftService.get_draft(wrk_id))
                self.assertFalse(mw.view_workouts.has_unfinished_work())
                self.assertFalse(mw.view_workouts.draft_banner.isVisible())

                mw.sidebar.navigate("workouts")
                mw.sidebar.navigate("dashboard")
                self.assertEqual(DraftService.flush_all_binders(), 0)
                self.assertEqual(DraftService.list_drafts(), [])

                # 3. HealthRecord & Assessment inside MemberDetailView: discarding resets live form
                mw.open_member_detail(self.mock_member.id)
                detail_w = mw.stack.currentWidget()
                detail_w.view_health.txt_limitations.setText("آسیب زانو موقت")
                h_id = detail_w.view_health.get_active_draft_id()
                self.assertTrue(detail_w.view_health._draft_binder.flush_now())

                detail_w.view_assessment.spin_waist.setValue(84.5)
                a_id = detail_w.view_assessment.get_active_draft_id()
                self.assertTrue(detail_w.view_assessment._draft_binder.flush_now())

                mw.discard_unfinished_draft(h_id)
                mw.discard_unfinished_draft(a_id)
                self.assertFalse(detail_w.view_health.has_unfinished_work())
                self.assertFalse(detail_w.view_assessment.has_unfinished_work())
                self.assertFalse(detail_w.view_health.draft_banner.isVisible())
                self.assertFalse(detail_w.view_assessment.draft_banner.isVisible())
                self.assertEqual(DraftService.flush_all_binders(), 0)
            finally:
                mw.close()

    def test_03_in_form_draft_banner_across_all_editors_and_themes(self):
        from nemov.views.assessment_view import AssessmentView
        from nemov.views.health_record_view import HealthRecordView
        from nemov.views.nutrition_editor_view import NutritionEditorView
        from nemov.views.workout_editor_view import WorkoutEditorView

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with self._service_Isolation_stack():
            # A. NutritionEditorView (plus dark & light Visual QA screenshots)
            nut = NutritionEditorView()
            self._widgets_to_dispose.append(nut)
            nut.resize(980, 620)
            nut.show()
            self.app.processEvents()
            self.assertFalse(nut.draft_banner.isVisible())

            nut.txt_title.setText("رژیم مسابقه")
            nut._snapshot_change()
            nut_id = nut.get_active_draft_id()
            self.assertTrue(nut._draft_binder.flush_now())
            self.app.processEvents()
            # Banner MUST stay hidden while actively typing without leaving
            self.assertFalse(nut.draft_banner.isVisible())
            # Leave and return -> smart banner appears
            nut.hide()
            self.app.processEvents()
            nut.show()
            self.app.processEvents()
            self.assertTrue(nut.draft_banner.isVisible())
            self.assertIn("پیش‌نویس رهاشده", nut.draft_banner.lbl_message.text())
            self.assertIn("صرف‌نظر از پیش‌نویس", nut.draft_banner.btn_discard.text())
            self.assertIn("ادامه ویرایش", nut.draft_banner.btn_dismiss.text())

            dark_qss = nut.draft_banner.styleSheet()
            nut.draft_banner.grab().save(str(QA_OUT_DIR / "draft_banner_dark.png"))

            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            light_qss = nut.draft_banner.styleSheet()
            self.assertNotEqual(dark_qss, light_qss)
            nut.draft_banner.grab().save(str(QA_OUT_DIR / "draft_banner_light.png"))

            nut.draft_banner.btn_discard.click()
            self.app.processEvents()
            self.assertIsNone(DraftService.get_draft(nut_id))
            self.assertFalse(nut.has_unfinished_work())
            self.assertFalse(nut.draft_banner.isVisible())
            nut.close()

            # B. WorkoutEditorView
            wrk = WorkoutEditorView()
            self._widgets_to_dispose.append(wrk)
            wrk.show()
            self.app.processEvents()
            self.assertFalse(wrk.draft_banner.isVisible())
            wrk.txt_title.setText("برنامه حجم")
            wrk._snapshot_change()
            wrk_id = wrk.get_active_draft_id()
            self.assertTrue(wrk._draft_binder.flush_now())
            self.assertFalse(wrk.draft_banner.isVisible())
            wrk.hide()
            self.app.processEvents()
            wrk.show()
            self.app.processEvents()
            self.assertTrue(wrk.draft_banner.isVisible())
            wrk.draft_banner.btn_discard.click()
            self.app.processEvents()
            self.assertIsNone(DraftService.get_draft(wrk_id))
            self.assertFalse(wrk.has_unfinished_work())
            self.assertFalse(wrk.draft_banner.isVisible())
            wrk.close()

            # C. HealthRecordView
            hv = HealthRecordView(member_id=self.mock_member.id)
            self._widgets_to_dispose.append(hv)
            hv.show()
            self.app.processEvents()
            self.assertFalse(hv.draft_banner.isVisible())
            hv.txt_limitations.setText("درد شانه")
            hv_id = hv.get_active_draft_id()
            self.assertTrue(hv._draft_binder.flush_now())
            self.assertFalse(hv.draft_banner.isVisible())
            hv.hide()
            self.app.processEvents()
            hv.show()
            self.app.processEvents()
            self.assertTrue(hv.draft_banner.isVisible())
            hv.draft_banner.btn_discard.click()
            self.app.processEvents()
            self.assertIsNone(DraftService.get_draft(hv_id))
            self.assertFalse(hv.has_unfinished_work())
            self.assertFalse(hv.draft_banner.isVisible())
            hv.close()

            # D. AssessmentView (including restore_draft activation)
            av = AssessmentView(member_id=self.mock_member.id)
            self._widgets_to_dispose.append(av)
            av.show()
            self.app.processEvents()
            self.assertFalse(av.draft_banner.isVisible())
            saved = DraftService.save_draft(
                draft_id=av.get_active_draft_id(),
                section="assessment",
                section_title="ارزیابی فیزیکی و سایز",
                title="ارزیابی ورزشکار تست",
                summary="",
                payload={"waist_circ": 82.0, "weight_kg": 77.0},
                member_id=self.mock_member.id,
                entity_id=self.mock_member.id,
            )
            av.restore_draft(saved)
            self.app.processEvents()
            self.assertTrue(av.draft_banner.isVisible())
            av.draft_banner.btn_discard.click()
            self.app.processEvents()
            self.assertIsNone(DraftService.get_draft(saved["draft_id"]))
            self.assertFalse(av.has_unfinished_work())
            self.assertFalse(av.draft_banner.isVisible())
            self.assertEqual(DraftService.flush_all_binders(), 0)
            av.close()

    def test_04_open_modal_draft_dialogs_hidden_from_sidebar_until_closed_unfinished(self):
        from nemov.views.components.sidebar import Sidebar
        from nemov.views.food_library_dialog import FoodFormDialog
        from nemov.views.member_form_dialog import MemberFormDialog
        from nemov.views.workout_library_view import ExerciseFormDialog

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with self._service_Isolation_stack():
            sb = Sidebar()
            self._widgets_to_dispose.append(sb)
            sb.resize(230, 760)
            sb.show()
            self.app.processEvents()

            # 1. MemberFormDialog: hidden while open & typing, shown only after unfinished close
            mem_dlg = MemberFormDialog()
            self._widgets_to_dispose.append(mem_dlg)
            mem_dlg.show()
            self.app.processEvents()

            mem_dlg.txt_first_name.setText("علی")
            mem_dlg.txt_last_name.setText("تستی")
            mem_dlg.txt_phone.setText("09114444333")
            mem_id = mem_dlg._draft_binder.draft_id
            self.assertTrue(mem_dlg._draft_binder.flush_now())
            self.app.processEvents()

            self.assertIsNotNone(DraftService.get_draft(mem_id))
            self.assertIn(mem_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)
            self.assertFalse(
                any("علی تستی" in (it.get("text") or "") for it in sb._notif_items)
            )
            sb.grab().save(str(QA_OUT_DIR / "sidebar_while_member_dialog_open.png"))

            # Close unfinished via closeEvent (simulates clicking × on window)
            mem_dlg.close()
            self.app.processEvents()

            self.assertNotIn(mem_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 1)
            self.assertEqual(sb.btn_notif_bell._unread_count, 1)
            self.assertTrue(
                any("علی تستی" in (it.get("text") or "") for it in sb._notif_items)
            )
            sb.grab().save(str(QA_OUT_DIR / "sidebar_after_member_dialog_closed_unfinished.png"))

            # Re-open/resume draft -> hidden again; explicit cancel clears forever
            saved_mem = DraftService.get_draft(mem_id)
            self.assertIsNotNone(saved_mem)
            mem_resumed = MemberFormDialog(draft_data=saved_mem)
            self._widgets_to_dispose.append(mem_resumed)
            mem_resumed.show()
            self.app.processEvents()

            self.assertIn(mem_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)

            mem_resumed._on_explicit_cancel()
            self.app.processEvents()
            self.assertIsNone(DraftService.get_draft(mem_id))
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)

            # 2. FoodFormDialog: hidden while open, revealed on unfinished close
            food_dlg = FoodFormDialog()
            self._widgets_to_dispose.append(food_dlg)
            food_dlg.show()
            self.app.processEvents()
            food_dlg.txt_name.setText("سینه مرغ تستی")
            food_id = food_dlg._draft_binder.draft_id
            self.assertTrue(food_dlg._draft_binder.flush_now())
            self.app.processEvents()

            self.assertIn(food_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)

            food_dlg.close()
            self.app.processEvents()
            self.assertNotIn(food_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 1)
            self.assertEqual(sb.btn_notif_bell._unread_count, 1)
            self.assertTrue(
                any("سینه مرغ تستی" in (it.get("text") or "") for it in sb._notif_items)
            )
            DraftService.delete_draft(food_id)
            self.app.processEvents()
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)

            # 3. ExerciseFormDialog: hidden while open, revealed on unfinished close
            ex_dlg = ExerciseFormDialog()
            self._widgets_to_dispose.append(ex_dlg)
            ex_dlg.show()
            self.app.processEvents()
            ex_dlg.txt_name.setText("پرس سینه تستی")
            ex_id = ex_dlg._draft_binder.draft_id
            self.assertTrue(ex_dlg._draft_binder.flush_now())
            self.app.processEvents()

            self.assertIn(ex_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)

            ex_dlg.close()
            self.app.processEvents()
            self.assertNotIn(ex_id, DraftService.get_open_dialog_draft_ids())
            self.assertEqual(sb._total_notifs, 1)
            self.assertEqual(sb.btn_notif_bell._unread_count, 1)
            self.assertTrue(
                any("پرس سینه تستی" in (it.get("text") or "") for it in sb._notif_items)
            )
            DraftService.delete_draft(ex_id)
            self.app.processEvents()
            self.assertEqual(sb._total_notifs, 0)
            self.assertEqual(sb.btn_notif_bell._unread_count, 0)
            sb.close()


if __name__ == "__main__":
    unittest.main()
