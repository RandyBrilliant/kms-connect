"""Batch announcements sent to applicants an admin picked by hand (e.g. a WhatsApp group link)."""

from unittest import mock

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from account.models import ApplicantProfile, CustomUser, UserRole
from main.models import (
    ApplicationStatus,
    InterviewCohort,
    JobApplication,
    LamaranBatch,
    LowonganKerja,
)


class SelectedRecipientsAnnouncementTests(TestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email="admin-picked@example.com",
            password="x",
            role=UserRole.ADMIN,
            is_active=True,
        )
        self.job = LowonganKerja.objects.create(title="Operator", slug="operator-picked")
        self.batch = LamaranBatch.objects.create(job=self.job, name="Tahap 1")
        self.users = []
        self.apps = []
        for i in range(3):
            user = CustomUser.objects.create_user(
                email=f"pelamar-picked-{i}@example.com",
                password="x",
                role=UserRole.APPLICANT,
                full_name=f"Pelamar {i}",
                is_active=True,
            )
            profile = ApplicantProfile.objects.create(
                user=user, contact_phone=f"08123456789{i}", nik=f"12710345129900{i:02d}"
            )
            self.users.append(user)
            self.apps.append(
                JobApplication.objects.create(
                    applicant=profile,
                    job=self.job,
                    batch=self.batch,
                    status=ApplicationStatus.PRA_SELEKSI,
                )
            )
        self.admin_client = APIClient()
        self.admin_client.force_authenticate(user=self.admin)

    def _create(self, config):
        return self.admin_client.post(
            reverse("main:batch-announcements", kwargs={"pk": self.batch.pk}),
            {
                "title": "Undangan Grup WhatsApp",
                "body": "Gabung: https://chat.whatsapp.com/abc123",
                "recipient_config": config,
            },
            format="json",
        )

    def _applicant_announcements(self, index):
        client = APIClient()
        client.force_authenticate(user=self.users[index])
        resp = client.get(
            reverse(
                "main:applicant-me-applications-announcements",
                kwargs={"pk": self.apps[index].pk},
            )
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()["data"]

    def test_only_picked_applicants_are_notified_and_see_it(self):
        picked = [self.apps[0].pk, self.apps[2].pk]
        with mock.patch(
            "account.services.notification_dispatcher.dispatch_bulk"
        ) as dispatch_mock:
            resp = self._create(
                {"selection_type": "applications", "application_ids": picked + [picked[0]]}
            )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(
            resp.json()["data"]["recipient_config"],
            {"selection_type": "applications", "application_ids": picked},
        )
        self.assertIn("2 pelamar", resp.json()["detail"])

        dispatch_mock.assert_called_once()
        notified = {u.pk for u in dispatch_mock.call_args.kwargs["users"]}
        self.assertEqual(notified, {self.users[0].pk, self.users[2].pk})

        seen = self._applicant_announcements(0)
        self.assertEqual(len(seen), 1)
        # Other applicants' application ids are not exposed.
        self.assertEqual(seen[0]["recipient_config"], {"selection_type": "applications"})
        self.assertEqual(self._applicant_announcements(1), [])

    def test_ids_from_another_batch_are_ignored(self):
        other_batch = LamaranBatch.objects.create(job=self.job, name="Tahap 2")
        self.apps[1].batch = other_batch
        self.apps[1].save(update_fields=["batch"])
        with mock.patch(
            "account.services.notification_dispatcher.dispatch_bulk"
        ) as dispatch_mock:
            resp = self._create(
                {"selection_type": "applications", "application_ids": [self.apps[1].pk]}
            )
        self.assertEqual(resp.status_code, 201, resp.content)
        dispatch_mock.assert_not_called()

    def test_invalid_selected_config_is_rejected(self):
        for config in (
            {"selection_type": "applications"},
            {"selection_type": "applications", "application_ids": []},
            {"selection_type": "applications", "application_ids": ["1"]},
            {"selection_type": "applications", "application_ids": list(range(1, 502))},
        ):
            resp = self._create(config)
            self.assertEqual(resp.status_code, 400, (config, resp.content))

    def test_preview_counts_picked_applicants(self):
        resp = self.admin_client.post(
            reverse(
                "main:batch-announcements-preview-recipients",
                kwargs={"pk": self.batch.pk},
            ),
            {
                "recipient_config": {
                    "selection_type": "applications",
                    "application_ids": [self.apps[0].pk, self.apps[1].pk],
                }
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()["data"]["recipient_count"], 2)

    def test_cohort_announcement_to_picked_accepted_applicants(self):
        cohort = InterviewCohort.objects.create(job=self.job, name="Sesi 1")
        for app in self.apps:
            app.interview_cohort = cohort
            app.status = ApplicationStatus.DITERIMA
            app.save(update_fields=["interview_cohort", "status"])

        with mock.patch(
            "account.services.notification_dispatcher.dispatch_bulk"
        ) as dispatch_mock:
            resp = self.admin_client.post(
                reverse("main:interview-cohort-announcements", kwargs={"pk": cohort.pk}),
                {
                    "title": "Undangan Grup WhatsApp",
                    "body": "Gabung: https://chat.whatsapp.com/xyz",
                    "recipient_config": {
                        "selection_type": "applications",
                        "application_ids": [self.apps[1].pk],
                    },
                },
                format="json",
            )
        self.assertEqual(resp.status_code, 201, resp.content)
        dispatch_mock.assert_called_once()
        self.assertEqual(
            [u.pk for u in dispatch_mock.call_args.kwargs["users"]], [self.users[1].pk]
        )

        seen = [a for a in self._applicant_announcements(1) if a["kind"] == "cohort"]
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["recipient_config"], {"selection_type": "applications"})
        self.assertEqual(
            [a for a in self._applicant_announcements(0) if a["kind"] == "cohort"], []
        )
