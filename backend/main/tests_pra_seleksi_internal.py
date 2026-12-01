"""Lulus pra-seleksi is an internal admin mark until an admin sends the notification."""

from unittest import mock

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from account.models import ApplicantProfile, CustomUser, UserRole
from main.models import ApplicationStatus, JobApplication, LamaranBatch, LowonganKerja
from main.services import ApplicationService


class PraSeleksiPassedInternalTests(TestCase):
    def setUp(self):
        self.applicant_user = CustomUser.objects.create_user(
            email="pelamar.praseleksi@example.com",
            password="testpass123",
            role=UserRole.APPLICANT,
            full_name="Siti Aminah",
            is_active=True,
            email_verified=True,
        )
        self.profile = ApplicantProfile.objects.create(
            user=self.applicant_user,
            contact_phone="081234567890",
            nik="1271034512990003",
        )
        self.admin = CustomUser.objects.create_user(
            email="admin.praseleksi@example.com",
            password="testpass123",
            role=UserRole.ADMIN,
            is_active=True,
        )
        self.job = LowonganKerja.objects.create(title="Operator", slug="operator-praseleksi")
        self.batch = LamaranBatch.objects.create(job=self.job, name="Tahap 1")
        self.application = JobApplication.objects.create(
            applicant=self.profile,
            job=self.job,
            batch=self.batch,
            status=ApplicationStatus.PRA_SELEKSI,
        )

    def test_mark_passed_does_not_notify_applicant(self):
        with mock.patch(
            "account.services.notification_dispatcher.dispatch"
        ) as dispatch_mock:
            ApplicationService.mark_pra_seleksi_passed(self.application, self.admin)

        self.application.refresh_from_db()
        self.assertTrue(self.application.pra_seleksi_passed)
        dispatch_mock.assert_not_called()

    def test_applicant_api_hides_passed_flag(self):
        ApplicationService.mark_pra_seleksi_passed(self.application, self.admin)

        client = APIClient()
        client.force_authenticate(user=self.applicant_user)
        list_resp = client.get(reverse("main:applicant-me-applications-list"))
        self.assertEqual(list_resp.status_code, 200, list_resp.content)
        item = list_resp.json()[0]
        self.assertIsNone(item["pra_seleksi_passed"])
        self.assertIsNone(item["pra_seleksi_passed_at"])

        detail_resp = client.get(
            reverse(
                "main:applicant-me-applications-detail",
                kwargs={"pk": self.application.pk},
            )
        )
        self.assertEqual(detail_resp.status_code, 200, detail_resp.content)
        self.assertIsNone(detail_resp.json()["pra_seleksi_passed"])

    def test_admin_api_still_sees_passed_flag(self):
        ApplicationService.mark_pra_seleksi_passed(self.application, self.admin)

        client = APIClient()
        client.force_authenticate(user=self.admin)
        resp = client.get(
            reverse("main:job-application-detail", kwargs={"pk": self.application.pk})
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.json()["pra_seleksi_passed"])
        self.assertIsNotNone(resp.json()["pra_seleksi_passed_at"])

    def _notify_url(self):
        return reverse("main:batch-notify-pra-seleksi-passed", kwargs={"pk": self.batch.pk})

    def test_notify_endpoint_sends_once_and_reveals_flag(self):
        ApplicationService.mark_pra_seleksi_passed(self.application, self.admin)
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)

        with mock.patch(
            "account.services.notification_dispatcher.dispatch"
        ) as dispatch_mock:
            resp = admin_client.post(self._notify_url(), {}, format="json")
            self.assertEqual(resp.status_code, 200, resp.content)
            self.assertEqual(resp.json()["data"]["notified_count"], 1)
            self.assertEqual(dispatch_mock.call_count, 1)

            # Second press: nothing left to send.
            resp2 = admin_client.post(
                self._notify_url(),
                {"application_ids": [self.application.pk]},
                format="json",
            )
            self.assertEqual(resp2.json()["data"]["notified_count"], 0)
            self.assertEqual(resp2.json()["data"]["skipped_count"], 1)
            self.assertEqual(dispatch_mock.call_count, 1)

        self.application.refresh_from_db()
        self.assertIsNotNone(self.application.pra_seleksi_passed_notified_at)

        applicant_client = APIClient()
        applicant_client.force_authenticate(user=self.applicant_user)
        item = applicant_client.get(reverse("main:applicant-me-applications-list")).json()[0]
        self.assertTrue(item["pra_seleksi_passed"])

    def test_notify_skips_unmarked_applicants(self):
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        with mock.patch(
            "account.services.notification_dispatcher.dispatch"
        ) as dispatch_mock:
            resp = admin_client.post(
                self._notify_url(),
                {"application_ids": [self.application.pk]},
                format="json",
            )
        self.assertEqual(resp.json()["data"]["notified_count"], 0)
        dispatch_mock.assert_not_called()
