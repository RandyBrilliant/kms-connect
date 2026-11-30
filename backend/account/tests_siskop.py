"""Data SISKOP: username + password (encrypted at rest), unlocked after lulus interview."""

from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from account.models import (
    ApplicantProfile,
    ApplicantVerificationStatus,
    CustomUser,
    UserRole,
)
from main.models import ApplicationStatus, JobApplication, LowonganKerja


class SiskopTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = CustomUser.objects.create_user(
            email="pelamar.siskop@example.com",
            password="testpass123",
            role=UserRole.APPLICANT,
            full_name="Siti Aminah",
            is_active=True,
            email_verified=True,
        )
        self.profile = ApplicantProfile.objects.create(
            user=self.user,
            contact_phone="081234567890",
            nik="1271034512990002",
        )
        self.url = reverse(
            "account:applicant-me-profile-detail", kwargs={"pk": self.profile.pk}
        )
        self.client.force_authenticate(user=self.user)
        self.job = LowonganKerja.objects.create(title="Operator", slug="operator-siskop")
        self.application = JobApplication.objects.create(
            applicant=self.profile, job=self.job, status=ApplicationStatus.DITERIMA
        )

    def _siskop(self):
        return {"siskop_username": "siti.aminah99", "siskop_password": "Rahasia#123"}

    def _raw_password_in_db(self) -> str:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT siskop_password FROM account_applicantprofile WHERE id = %s",
                [self.profile.pk],
            )
            return cursor.fetchone()[0]

    def test_locked_until_lulus_interview(self):
        self.application.status = ApplicationStatus.INTERVIEW
        self.application.save()
        response = self.client.patch(self.url, self._siskop(), format="json")
        self.assertEqual(response.status_code, 400)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.siskop_username, "")

    def test_applicant_can_save_and_read_back(self):
        response = self.client.patch(self.url, self._siskop(), format="json")
        self.assertEqual(response.status_code, 200, response.content)
        data = self.client.get(self.url).json()["data"]
        # Username/password are case-sensitive: never uppercased like biodata.
        self.assertEqual(data["siskop_username"], "siti.aminah99")
        self.assertEqual(data["siskop_password"], "Rahasia#123")

    def test_password_encrypted_at_rest(self):
        self.client.patch(self.url, self._siskop(), format="json")
        raw = self._raw_password_in_db()
        self.assertNotIn("Rahasia#123", raw)
        self.assertTrue(raw)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.siskop_password, "Rahasia#123")

    def test_empty_password_stored_empty(self):
        self.profile.siskop_password = ""
        self.profile.save()
        self.assertEqual(self._raw_password_in_db(), "")

    @override_settings(FIELD_ENCRYPTION_KEY="yAzwzu-AYGB4zzRz79_8TZt3gzKJzxW9M9imjrqMcTs=")
    def test_wrong_key_does_not_leak_ciphertext(self):
        self.profile.siskop_password = "Rahasia#123"
        self.profile.save()
        with override_settings(FIELD_ENCRYPTION_KEY="b06K8LUYBcKnzoVnP-oSOLypkDSJfzelGdiM2dt76og="):
            self.profile.refresh_from_db()
            self.assertEqual(self.profile.siskop_password, "")

    def test_accepted_profile_can_still_save_siskop_only(self):
        self.profile.verification_status = ApplicantVerificationStatus.ACCEPTED
        self.profile.verified_at = timezone.now()
        self.profile.save()
        response = self.client.patch(
            self.url,
            {**self._siskop(), "bank": "BRI", "no_rek": "123456"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        response = self.client.patch(
            self.url, {**self._siskop(), "address": "JL. LAIN"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_password_max_length(self):
        response = self.client.patch(
            self.url, {"siskop_password": "x" * 129}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_excel_export_has_siskop_columns_and_no_formula(self):
        from openpyxl import load_workbook

        from account.services.export import generate_applicants_excel

        self.profile.no_id_sisko = "SK-001"
        self.profile.siskop_username = "siti.aminah99"
        self.profile.siskop_password = "=1+1"
        self.profile.save()

        queryset = CustomUser.objects.filter(pk=self.user.pk).select_related(
            "applicant_profile__user"
        )
        sheet = load_workbook(generate_applicants_excel(queryset)).active
        header = [cell.value for cell in sheet[1]]
        row = dict(zip(header, sheet[2]))

        self.assertEqual(
            header[header.index("No. ID SISKO") + 1 : header.index("No. ID SISKO") + 3],
            ["Username SISKOP", "Password SISKOP"],
        )
        self.assertEqual(row["Username SISKOP"].value, "siti.aminah99")
        self.assertEqual(row["Password SISKOP"].value, "=1+1")
        self.assertEqual(row["Password SISKOP"].data_type, "s")
