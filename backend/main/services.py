"""
Service layer untuk LamaranBatch dan JobApplication.

Mengandung seluruh business logic lamaran kerja:
  - Eligibility checks: verification_status in (SUBMITTED/ACCEPTED) + no active lamaran.
  - Group assignment: admin menambah banyak pelamar ke satu batch sekaligus.
  - FSM transitions: siapa boleh pindah ke status apa.
  - Applicant confirmation: pelamar mengkonfirmasi kehadiran pra-seleksi/interview.
  - Batch scheduling: admin menetapkan tanggal/lokasi pra-seleksi atau interview.
  - Re-apply policy for terminal statuses.

Semua fungsi yang mengubah status harus melalui ApplicationService,
bukan langsung update model di views/serializers.
Setiap perubahan status ditulis atomically bersama baris ApplicationStatusHistory.
"""
from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import TYPE_CHECKING, NamedTuple

from django.db import transaction
from django.utils import timezone

from account.models import ApplicantVerificationStatus, UserRole

from .models import (
    ApplicationStatus,
    ApplicationStatusHistory,
    InterviewCohort,
    JobApplication,
    LamaranBatch,
    LowonganKerja,
)

if TYPE_CHECKING:
    from account.models import ApplicantProfile, CustomUser


def _audit_status_change(
    *,
    actor: "CustomUser",
    resource_type: str,
    resource_id,
    resource_label: str,
    summary: str,
    metadata: dict | None = None,
) -> None:
    """Best-effort audit emit; never raises into business logic."""
    from audit.models import AuditAction
    from audit.services import emit

    emit(
        action=AuditAction.STATUS_CHANGE,
        resource_type=resource_type,
        resource_id=resource_id,
        resource_label=resource_label,
        summary=summary,
        actor=actor,
        metadata=metadata or {},
    )


# ---------------------------------------------------------------------------
# FSM Transition table
# Key: (current_status, actor_role) → list[allowed_next_status]
# ---------------------------------------------------------------------------

_ADMIN_ROLES = frozenset(
    {UserRole.MASTER_ADMIN, UserRole.ADMIN, UserRole.STAFF}
)

TRANSITIONS: dict[tuple[str, str], list[str]] = {
    ("PRA_SELEKSI", "admin"): ["INTERVIEW", "DITOLAK"],
    ("INTERVIEW",   "admin"): ["DITERIMA", "CADANGAN", "DITOLAK"],
    ("CADANGAN",    "admin"): ["DITERIMA", "DITOLAK"],
    ("DITERIMA",    "admin"): ["BERANGKAT", "DITOLAK"],
    ("BERANGKAT",   "admin"): ["SELESAI"],
    # DITOLAK and SELESAI are terminal — no transitions out
}

_ACTIVE_STATUSES = frozenset(JobApplication.ACTIVE_STATUSES)
_ELIGIBLE_VERIFICATION_STATUSES = frozenset({
    ApplicantVerificationStatus.SUBMITTED,
    ApplicantVerificationStatus.ACCEPTED,
})


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


class EligibilityResult(NamedTuple):
    """Result of a single applicant eligibility check."""
    applicant_id: int
    eligible: bool
    reason: str | None  # None when eligible


class BatchAssignResult(NamedTuple):
    """Summary returned from group_assign."""
    assigned: list[JobApplication]
    skipped: list[EligibilityResult]  # ineligible applicants not assigned


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------


class CooldownError(Exception):
    """Raised when applicant is within the 2-year re-assign cooldown."""

    def __init__(self, eligible_date: date) -> None:
        self.eligible_date = eligible_date
        super().__init__(
            f"Pelamar dalam masa cooldown. Dapat diikutsertakan kembali mulai {eligible_date}."
        )


class TransitionError(Exception):
    """Raised when a status transition is not permitted for the actor's role."""
    pass


class EligibilityError(Exception):
    """Raised when an applicant is not eligible for assignment."""
    pass


# ---------------------------------------------------------------------------
# ApplicationService
# ---------------------------------------------------------------------------


class ApplicationService:
    """
    Central service for all LamaranBatch and JobApplication state changes.

    All mutating methods are @transaction.atomic to guarantee the main row
    update and the ApplicationStatusHistory entry are always written together.
    Never call JobApplication.save() for status changes outside this class.
    """

    REAPPLY_COOLDOWN_YEARS = JobApplication.REAPPLY_COOLDOWN_YEARS
    DOCUMENT_COLLECTION_STEP_ORDER: tuple[tuple[str, str], ...] = (
        ("MASUK_BERKAS_ASLI", "Masuk Berkas Asli"),
        ("MEDICAL", "Medical"),
        ("BUAT_ID_PEKERJA", "Buat ID Pekerja"),
        ("BUAT_PASPOR", "Buat Paspor"),
        ("FWCMS", "FWCMS"),
        ("PSIKOLOGI_TEST", "Psikologi Test"),
        ("PAP_BP3MI", "PAP BP3MI"),
        ("PDO_KILANG", "PDO Kilang"),
        ("PERSIAPAN_KEBERANGKATAN", "Persiapan Keberangkatan"),
    )

    # ------------------------------------------------------------------
    # Eligibility helpers
    # ------------------------------------------------------------------

    @classmethod
    def can_reapply(
        cls,
        applicant_profile: "ApplicantProfile",
    ) -> tuple[bool, date | None]:
        """
        Re-apply policy:
        Applicants in terminal outcomes (including SELESAI / DITOLAK)
        can be re-assigned immediately.
        """
        _ = applicant_profile
        return True, None

    @classmethod
    def check_eligibility(
        cls,
        applicant_profile: "ApplicantProfile",
    ) -> EligibilityResult:
        """
        Single applicant full eligibility check for batch assignment.

        Three conditions must all pass:
          1. verification_status in (SUBMITTED, ACCEPTED)
          2. No active application in any job
          3. Re-apply is allowed for terminal statuses
        """
        # 1. Verification status
        if applicant_profile.verification_status not in _ELIGIBLE_VERIFICATION_STATUSES:
            return EligibilityResult(
                applicant_id=applicant_profile.pk,
                eligible=False,
                reason=(
                    f"Status verifikasi pelamar adalah "
                    f"'{applicant_profile.get_verification_status_display()}', "
                    f"harus Dikirim atau Diterima untuk bisa diikutsertakan."
                ),
            )

        # 2. No active application in any job
        active = (
            JobApplication.objects
            .filter(applicant=applicant_profile, status__in=_ACTIVE_STATUSES)
            .select_related("job")
            .first()
        )
        if active:
            return EligibilityResult(
                applicant_id=applicant_profile.pk,
                eligible=False,
                reason=(
                    f"Pelamar sudah memiliki lamaran aktif di lowongan "
                    f"'{active.job.title}' (status: {active.get_status_display()})."
                ),
            )

        # 3. Re-apply policy (terminal statuses are allowed)
        can_apply, eligible_date = cls.can_reapply(applicant_profile)
        if not can_apply:
            return EligibilityResult(
                applicant_id=applicant_profile.pk,
                eligible=False,
                reason=(
                    f"Pelamar dalam masa cooldown. "
                    f"Dapat diikutsertakan kembali mulai {eligible_date}."
                ),
            )

        return EligibilityResult(applicant_id=applicant_profile.pk, eligible=True, reason=None)

    @classmethod
    def bulk_check_eligibility(
        cls,
        applicant_profiles: list["ApplicantProfile"],
    ) -> list[EligibilityResult]:
        """
        Efficient eligibility check for a list of applicants.
        Uses 2 queries total regardless of list size — safe at scale.

        Returns a list of EligibilityResult in the same order as input.
        """
        if not applicant_profiles:
            return []

        profile_ids = [p.pk for p in applicant_profiles]

        # Query 1: all who have active applications (any job)
        active_qs = (
            JobApplication.objects
            .filter(applicant_id__in=profile_ids, status__in=_ACTIVE_STATUSES)
            .select_related("job")
            .values("applicant_id", "job__title", "status")
        )
        active_map: dict[int, dict] = {}
        for row in active_qs:
            if row["applicant_id"] not in active_map:
                active_map[row["applicant_id"]] = row

        results: list[EligibilityResult] = []

        for profile in applicant_profiles:
            pid = profile.pk

            # 1. Verification
            if profile.verification_status not in _ELIGIBLE_VERIFICATION_STATUSES:
                results.append(EligibilityResult(
                    applicant_id=pid,
                    eligible=False,
                    reason=(
                        f"Status verifikasi '{profile.get_verification_status_display()}', "
                        f"harus Draf, Dikirim, atau Diterima."
                    ),
                ))
                continue

            # 2. Active application
            if pid in active_map:
                row = active_map[pid]
                results.append(EligibilityResult(
                    applicant_id=pid,
                    eligible=False,
                    reason=(
                        f"Sudah memiliki lamaran aktif di '{row['job__title']}' "
                        f"(status: {row['status']})."
                    ),
                ))
                continue

            results.append(EligibilityResult(applicant_id=pid, eligible=True, reason=None))

        return results

    # ------------------------------------------------------------------
    # Batch operations
    # ------------------------------------------------------------------

    @classmethod
    @transaction.atomic
    def create_batch(
        cls,
        job: LowonganKerja,
        name: str,
        created_by: "CustomUser",
        notes: str = "",
    ) -> LamaranBatch:
        """
        Create a new LamaranBatch for a job.
        No applicants are added yet — call group_assign() next.
        """
        return LamaranBatch.objects.create(
            job=job,
            name=name,
            notes=notes,
            created_by=created_by,
        )

    @classmethod
    @transaction.atomic
    def group_assign(
        cls,
        batch: LamaranBatch,
        applicant_profiles: list["ApplicantProfile"],
        assigned_by: "CustomUser",
        note: str = "",
        skip_ineligible: bool = True,
    ) -> BatchAssignResult:
        """
        Assign a group of applicants to a batch at PRA_SELEKSI status.

        Uses bulk_create for performance — safe for thousands of applicants.
        Runs eligibility check first; ineligible applicants are either skipped
        (skip_ineligible=True) or raise EligibilityError (skip_ineligible=False).

        Returns BatchAssignResult with assigned applications and skipped list.
        """
        if not applicant_profiles:
            return BatchAssignResult(assigned=[], skipped=[])

        now = timezone.now()
        assign_note = note or f"Ditugaskan ke batch '{batch.name}' oleh admin."

        # Run bulk eligibility check (2 queries)
        results = cls.bulk_check_eligibility(applicant_profiles)
        eligible_profiles = []
        skipped: list[EligibilityResult] = []

        for result, profile in zip(results, applicant_profiles):
            if result.eligible:
                eligible_profiles.append(profile)
            else:
                if not skip_ineligible:
                    raise EligibilityError(
                        f"Pelamar ID {result.applicant_id} tidak memenuhi syarat: {result.reason}"
                    )
                skipped.append(result)

        if not eligible_profiles:
            return BatchAssignResult(assigned=[], skipped=skipped)

        # Bulk create applications (no N+1 insertions)
        applications_to_create = [
            JobApplication(
                applicant=profile,
                job=batch.job,
                batch=batch,
                status=ApplicationStatus.PRA_SELEKSI,
                assigned_by=assigned_by,
                reviewed_by=assigned_by,
                reviewed_at=now,
            )
            for profile in eligible_profiles
        ]
        created_applications = JobApplication.objects.bulk_create(
            applications_to_create,
            ignore_conflicts=False,
        )

        # Bulk create status history (no N+1 insertions)
        ApplicationStatusHistory.objects.bulk_create([
            ApplicationStatusHistory(
                application=app,
                from_status="",
                to_status=ApplicationStatus.PRA_SELEKSI,
                changed_by=assigned_by,
                note=assign_note,
            )
            for app in created_applications
        ])

        # bulk_create does NOT fire post_save signals, so we dispatch
        # APPLICATION_ASSIGNED notifications manually for each new applicant.
        # OPTIMIZED: Use dispatch_bulk() for better performance
        try:
            from account.services.notification_dispatcher import dispatch_bulk, build_application_context
            from account.services.notification_events import NotificationEvent

            # Reload with all related objects needed for context in one query
            loaded_apps = list(
                JobApplication.objects
                .filter(pk__in=[app.pk for app in created_applications])
                .select_related(
                    "job__company",
                    "batch",
                    "applicant__user",
                    "applicant__user__notification_preference",
                )
            )
            
            # Collect active users and build shared context
            users = []
            for app in loaded_apps:
                user = app.applicant.user
                if user and user.is_active:
                    users.append(user)
            
            if users:
                # Use first app for shared context (same batch/job for all)
                first_app = loaded_apps[0]
                ctx = build_application_context(first_app)
                
                # Dispatch to all users at once
                dispatch_bulk(
                    event=NotificationEvent.APPLICATION_ASSIGNED,
                    users=users,
                    context=ctx,
                    action_url=f"/batch/{batch.pk}",
                    action_label="Lihat Detail",
                    deduplicate=False,
                )
        except Exception:
            # Notification failure must never break the assignment transaction
            import logging
            logging.getLogger(__name__).exception(
                "Failed to send APPLICATION_ASSIGNED notifications for batch %s", batch.pk
            )

        from audit.models import AuditResourceType

        _audit_status_change(
            actor=assigned_by,
            resource_type=AuditResourceType.BATCH,
            resource_id=batch.pk,
            resource_label=batch.name,
            summary=(
                f"Menugaskan {len(created_applications)} pelamar ke batch '{batch.name}'"
            ),
            metadata={
                "count": len(created_applications),
                "skipped": len(skipped),
                "to_status": ApplicationStatus.PRA_SELEKSI,
            },
        )

        return BatchAssignResult(assigned=list(created_applications), skipped=skipped)

    @classmethod
    @transaction.atomic
    def schedule_stage(
        cls,
        batch: LamaranBatch,
        stage: str,
        stage_date,
        location: str = "",
        notes: str = "",
    ) -> LamaranBatch:
        """
        Set or update the pra-seleksi or interview schedule on a batch.
        Stage must be 'pra_seleksi' or 'interview'.
        """
        if stage == "pra_seleksi":
            batch.pra_seleksi_date = stage_date
            batch.pra_seleksi_location = location
            batch.pra_seleksi_notes = notes
            update_fields = [
                "pra_seleksi_date", "pra_seleksi_location", "pra_seleksi_notes", "updated_at",
            ]
        elif stage == "interview":
            batch.interview_date = stage_date
            batch.interview_location = location
            batch.interview_notes = notes
            update_fields = [
                "interview_date", "interview_location", "interview_notes", "updated_at",
            ]
        else:
            raise ValueError(
                f"Stage tidak valid: '{stage}'. Harus 'pra_seleksi' atau 'interview'."
            )

        batch.save(update_fields=update_fields)
        return batch

    # ------------------------------------------------------------------
    # Individual application operations
    # ------------------------------------------------------------------

    @staticmethod
    @lru_cache(maxsize=1)
    def _required_post_interview_document_type_ids() -> tuple[int, ...]:
        from account.models import DocumentType

        return tuple(
            DocumentType.objects.filter(
                phase=DocumentType.PHASE_POST_INTERVIEW,
                is_required=True,
            ).values_list("id", flat=True)
        )

    @classmethod
    def get_document_collection_progress(cls, application: JobApplication) -> dict:
        """
        Build checklist progress for the DITERIMA-stage document collection flow.

        Each item now contains:
          - code: step code string
          - label: human-readable label
          - done: whether the underlying data requirement is satisfied (admin-filled)
          - confirmed: whether the pelamar has explicitly confirmed this step
          - confirmed_at: ISO-8601 timestamp of confirmation, or None
        """
        from account.models import ApplicantDocument

        # Step confirmations by pelamar
        step_confirmations = (
            dict(application.diterima_step_confirmations)
            if isinstance(application.diterima_step_confirmations, dict)
            else {}
        )

        profile = getattr(application, "applicant", None)
        if not profile:
            items = [
                {
                    "code": code,
                    "label": label,
                    "done": False,
                    "confirmed": False,
                    "confirmed_at": None,
                }
                for code, label in cls.DOCUMENT_COLLECTION_STEP_ORDER
            ]
            return {"items": items, "done_count": 0, "total_count": len(items), "is_complete": False}

        required_post_doc_ids = cls._required_post_interview_document_type_ids()
        uploaded_required_ids = set()
        prefetched = getattr(profile, "_prefetched_all_docs", None)
        if prefetched is not None:
            uploaded_required_ids = {
                d.document_type_id
                for d in prefetched
                if d.document_type_id in required_post_doc_ids
            }
        elif (
            hasattr(profile, "_prefetched_objects_cache")
            and "documents" in profile._prefetched_objects_cache
        ):
            uploaded_required_ids = {
                d.document_type_id
                for d in profile.documents.all()
                if d.document_type_id in required_post_doc_ids
            }
        else:
            uploaded_required_ids = set(
                ApplicantDocument.objects.filter(
                    applicant_profile=profile,
                    document_type_id__in=required_post_doc_ids,
                ).values_list("document_type_id", flat=True)
            )
        post_docs_complete = all(doc_id in uploaded_required_ids for doc_id in required_post_doc_ids)
        medical_result = (getattr(profile, "hasil_medical", "") or "").strip().upper()

        checks = {
            "MASUK_BERKAS_ASLI": post_docs_complete,
            "MEDICAL": medical_result == "FIT",
            "BUAT_ID_PEKERJA": bool((getattr(profile, "no_id_sisko", "") or "").strip()),
            "BUAT_PASPOR": bool((getattr(profile, "passport_number", "") or "").strip()),
            "FWCMS": bool(getattr(profile, "tgl_fwcm_psikotes", None)),
            "PSIKOLOGI_TEST": bool(getattr(profile, "tgl_fwcm_psikotes", None)),
            "PAP_BP3MI": bool((getattr(profile, "no_sip", "") or "").strip()),
            "PDO_KILANG": bool(getattr(profile, "tgl_kirim_bio_ke_mly", None)),
            "PERSIAPAN_KEBERANGKATAN": bool(getattr(profile, "tgl_calling_visa", None))
            and bool((getattr(profile, "no_calling_visa", "") or "").strip()),
        }
        items = []
        for code, label in cls.DOCUMENT_COLLECTION_STEP_ORDER:
            confirmed_at = step_confirmations.get(code) or None
            items.append({
                "code": code,
                "label": label,
                "done": bool(checks.get(code)),
                "confirmed": bool(confirmed_at),
                "confirmed_at": confirmed_at,
            })
        done_count = sum(1 for item in items if item["done"])
        total_count = len(items)
        return {
            "items": items,
            "done_count": done_count,
            "total_count": total_count,
            "is_complete": done_count == total_count,
        }

    @classmethod
    @transaction.atomic
    def confirm_document_step(
        cls,
        application: JobApplication,
        applicant_user: "CustomUser",
        step_code: str,
    ) -> JobApplication:
        """
        Pelamar confirms a single document-collection step within the DITERIMA stage.

        Rules:
          - Only the owner applicant may confirm.
          - Application must currently be at DITERIMA status.
          - step_code must be a valid DOCUMENT_COLLECTION_STEP_ORDER key.
          - step_code must match the current active DITERIMA sub-step.
          - The underlying data for the step must already be satisfied (admin has
            filled in the required fields / uploaded required documents) before
            the pelamar can confirm it.
          - Confirming is idempotent on already-confirmed steps (returns 200, no change).

        Raises:
          TransitionError — unauthorized or wrong stage.
          ValueError      — invalid step code or data not yet ready.
        """
        try:
            profile = applicant_user.applicant_profile
        except Exception:
            raise TransitionError("Hanya pelamar yang dapat mengkonfirmasi langkah ini.")

        if application.applicant_id != profile.pk:
            raise TransitionError("Anda tidak berhak mengkonfirmasi lamaran ini.")

        if application.status != ApplicationStatus.DITERIMA:
            raise TransitionError(
                "Konfirmasi langkah hanya tersedia saat lamaran berada di tahap Diterima."
            )

        valid_codes = {code for code, _ in cls.DOCUMENT_COLLECTION_STEP_ORDER}
        if step_code not in valid_codes:
            raise ValueError(
                f"Kode langkah '{step_code}' tidak valid. "
                f"Pilihan: {', '.join(c for c, _ in cls.DOCUMENT_COLLECTION_STEP_ORDER)}."
            )
        current_step = application.diterima_current_step or cls.DOCUMENT_COLLECTION_STEP_ORDER[0][0]
        if step_code != current_step:
            raise TransitionError(
                "Langkah ini belum aktif untuk Anda. "
                "Konfirmasi hanya bisa dilakukan pada sub-tahapan yang sedang berjalan."
            )

        # Check whether underlying data is ready for this step
        progress = cls.get_document_collection_progress(application)
        step_item = next((i for i in progress["items"] if i["code"] == step_code), None)
        if step_item is None:
            raise ValueError(f"Langkah '{step_code}' tidak ditemukan dalam daftar progress.")

        if not step_item["done"]:
            label = step_item["label"]
            raise ValueError(
                f"Langkah '{label}' belum siap dikonfirmasi. "
                "Admin harus melengkapi data terlebih dahulu."
            )

        # Idempotent: already confirmed → no-op
        if step_item["confirmed"]:
            return application

        now = timezone.now()
        step_confirmations = (
            dict(application.diterima_step_confirmations)
            if isinstance(application.diterima_step_confirmations, dict)
            else {}
        )
        step_confirmations[step_code] = now.isoformat()
        application.diterima_step_confirmations = step_confirmations
        application.save(update_fields=["diterima_step_confirmations", "updated_at"])
        return application

    @classmethod
    @transaction.atomic
    def admin_advance_diterima_step(
        cls,
        application: JobApplication,
        actor: "CustomUser",
    ) -> JobApplication:
        """
        Admin advances a single application to the next DITERIMA sub-step.

        The 9 sub-steps are sequential. Advancing past the last step
        (PERSIAPAN_KEBERANGKATAN) is not allowed here; use the normal
        ``transition(BERANGKAT)`` call from the PERSIAPAN_KEBERANGKATAN tab.

        Pelamar does not need to confirm each sub-step from the mobile app;
        admin may advance the sequence at any time while status is DITERIMA.

        Raises:
            TransitionError: Actor is not admin, wrong status, or already at
                the last step.
        """
        actor_role = (
            "admin"
            if (actor.role in _ADMIN_ROLES or actor.is_superuser)
            else "applicant"
        )
        if actor_role != "admin":
            raise TransitionError(
                "Hanya admin/staff yang dapat memindahkan sub-tahapan Diterima."
            )

        if application.status != ApplicationStatus.DITERIMA:
            raise TransitionError(
                "Lamaran tidak berada di tahap Diterima. "
                "Perpindahan sub-tahapan hanya berlaku di tahap Diterima."
            )

        step_order = [code for code, _ in cls.DOCUMENT_COLLECTION_STEP_ORDER]
        current = application.diterima_current_step or step_order[0]

        if current not in step_order:
            # Defensive: unknown step → reset to first
            current = step_order[0]

        current_idx = step_order.index(current)

        if current_idx >= len(step_order) - 1:
            last_label = cls.DOCUMENT_COLLECTION_STEP_ORDER[-1][1]
            raise TransitionError(
                f"Pelamar sudah berada di langkah terakhir ({last_label}). "
                "Gunakan aksi 'Pindahkan ke Berangkat' untuk melanjutkan."
            )

        step_confirmations = (
            dict(application.diterima_step_confirmations)
            if isinstance(application.diterima_step_confirmations, dict)
            else {}
        )
        # Same JSON as pelamar confirmations: stamp the sub-step being completed
        # when admin advances, so downstream (inbound PDF / biaya) has tanggal
        # even without mobile confirm. Pelamar confirm keeps existing timestamp.
        if current not in step_confirmations:
            step_confirmations[current] = timezone.now().isoformat()
        application.diterima_step_confirmations = step_confirmations

        next_step = step_order[current_idx + 1]
        application.diterima_current_step = next_step
        application.save(
            update_fields=[
                "diterima_current_step",
                "diterima_step_confirmations",
                "updated_at",
            ],
        )
        return application

    @classmethod
    def _ensure_document_collection_complete(cls, application: JobApplication) -> None:
        progress = cls.get_document_collection_progress(application)
        if progress["is_complete"]:
            return
        pending = [item["label"] for item in progress["items"] if not item["done"]]
        raise TransitionError(
            "Tahap Pengumpulan Dokumen belum lengkap. "
            f"Selesaikan terlebih dahulu: {', '.join(pending)}."
        )

    @classmethod
    @transaction.atomic
    def transition(
        cls,
        application: JobApplication,
        new_status: str,
        actor: "CustomUser",
        note: str = "",
        placement_end_date: date | None = None,
        interview_cohort: "InterviewCohort | None" = None,
    ) -> JobApplication:
        """
        Validate and apply a single status transition (admin only).

        When transitioning **PRA_SELEKSI → INTERVIEW**, `interview_cohort`
        is required: it routes the applicant into the cohort that owns the
        rest of the lifecycle. The cohort must belong to the same job.

        Raises:
          TransitionError — if the move is not allowed.
        """
        actor_role = (
            "admin"
            if (actor.role in _ADMIN_ROLES or actor.is_superuser)
            else "applicant"
        )

        if actor_role != "admin":
            raise TransitionError("Hanya admin/staff yang dapat memindahkan status lamaran.")

        key = (application.status, actor_role)
        allowed = TRANSITIONS.get(key, [])

        if new_status not in allowed:
            raise TransitionError(
                f"Transisi dari '{application.get_status_display()}' ke "
                f"'{ApplicationStatus(new_status).label}' tidak diizinkan."
            )

        # ── Cohort routing rules (PRA_SELEKSI → INTERVIEW) ───────────────
        # When moving to INTERVIEW we must know which cohort owns the
        # applicant from this point on. Same job constraint is enforced.
        if (
            application.status == ApplicationStatus.PRA_SELEKSI
            and new_status == ApplicationStatus.INTERVIEW
            and not application.pra_seleksi_passed
        ):
            raise TransitionError(
                "Tandai pelamar sebagai diterima pra-seleksi terlebih dahulu "
                "sebelum memindahkan ke interview."
            )

        if new_status == ApplicationStatus.INTERVIEW:
            if interview_cohort is None:
                raise TransitionError(
                    "Pilih sesi interview (cohort) sebelum memindahkan pelamar "
                    "ke tahap INTERVIEW."
                )
            if interview_cohort.job_id != application.job_id:
                raise TransitionError(
                    "Sesi interview yang dipilih bukan untuk lowongan yang sama."
                )
            if not interview_cohort.is_active:
                raise TransitionError(
                    "Sesi interview yang dipilih sudah ditandai non-aktif."
                )
        # ─────────────────────────────────────────────────────────────────

        # ── Quota enforcement (only when moving to DITERIMA) ──────────────
        if new_status == ApplicationStatus.DITERIMA:
            job = application.job
            if job.quota is not None:
                accepted_count = JobApplication.objects.filter(
                    job=job,
                    status__in=[ApplicationStatus.DITERIMA, ApplicationStatus.BERANGKAT],
                ).exclude(pk=application.pk).count()
                if accepted_count >= job.quota:
                    raise TransitionError(
                        f"Kuota penerimaan lowongan '{job.title}' sudah penuh "
                        f"({job.quota} pelamar diterima)."
                    )
        # ─────────────────────────────────────────────────────────────────

        old_status = application.status
        update_fields = ["status", "reviewed_by", "reviewed_at", "updated_at"]

        application.status = new_status
        application.reviewed_by = actor
        application.reviewed_at = timezone.now()

        if new_status == ApplicationStatus.INTERVIEW and interview_cohort is not None:
            application.interview_cohort = interview_cohort
            update_fields.append("interview_cohort")

        # When entering DITERIMA, reset sub-step to the beginning of the
        # 9-step sequential flow so the admin can advance from step 1.
        if new_status == ApplicationStatus.DITERIMA:
            application.diterima_current_step = cls.DOCUMENT_COLLECTION_STEP_ORDER[0][0]
            update_fields.append("diterima_current_step")

        # SELESAI requires placement_end_date for cooldown calculation
        if new_status == ApplicationStatus.SELESAI:
            application.placement_end_date = placement_end_date or timezone.now().date()
            update_fields.append("placement_end_date")

        application.save(update_fields=update_fields)

        ApplicationStatusHistory.objects.create(
            application=application,
            from_status=old_status,
            to_status=new_status,
            changed_by=actor,
            note=note,
        )

        from audit.models import AuditResourceType

        applicant_user = getattr(
            getattr(application, "applicant", None), "user", None
        )
        label = (
            (getattr(applicant_user, "email", None) or "")
            or f"lamaran:{application.pk}"
        )
        _audit_status_change(
            actor=actor,
            resource_type=AuditResourceType.APPLICATION,
            resource_id=application.pk,
            resource_label=label,
            summary=f"Mengubah status lamaran {label}: {old_status} → {new_status}",
            metadata={
                "from_status": old_status,
                "to_status": new_status,
                "job_id": application.job_id,
                "batch_id": application.batch_id,
            },
        )
        return application

    @classmethod
    @transaction.atomic
    def bulk_transition(
        cls,
        batch: LamaranBatch,
        new_status: str,
        actor: "CustomUser",
        note: str = "",
        placement_end_date: date | None = None,
        interview_cohort: "InterviewCohort | None" = None,
    ) -> list[JobApplication]:
        """
        Bulk transition for the **PRA_SELEKSI** scope of a batch.

        Allowed `new_status` values from a pra-seleksi batch:
          - INTERVIEW (requires `interview_cohort` of the same job)
          - DITOLAK
          - PRA_SELEKSI (no-op via this method — re-batching is done by
            `move_applications_to_batch`)

        Other downstream transitions (DITERIMA / BERANGKAT / SELESAI) are
        scoped to a cohort, see `cohort_bulk_transition`.

        Uses bulk UPDATE + bulk INSERT for history.
        """
        actor_role = "admin" if (actor.role in _ADMIN_ROLES or actor.is_superuser) else "applicant"
        if actor_role != "admin":
            raise TransitionError("Hanya admin/staff yang dapat memindahkan status batch.")

        if new_status not in (ApplicationStatus.INTERVIEW, ApplicationStatus.DITOLAK):
            raise TransitionError(
                "Aksi batch hanya mendukung transisi ke INTERVIEW atau DITOLAK. "
                "Untuk DITERIMA/BERANGKAT/SELESAI, gunakan aksi pada sesi interview (cohort)."
            )

        if new_status == ApplicationStatus.INTERVIEW:
            if interview_cohort is None:
                raise TransitionError(
                    "Pilih sesi interview (cohort) sebelum memindahkan batch "
                    "ke tahap INTERVIEW."
                )
            if interview_cohort.job_id != batch.job_id:
                raise TransitionError(
                    "Sesi interview yang dipilih bukan untuk lowongan yang sama "
                    "dengan batch ini."
                )
            if not interview_cohort.is_active:
                raise TransitionError(
                    "Sesi interview yang dipilih sudah ditandai non-aktif."
                )

        # Apps still in PRA_SELEKSI are the only valid source from a batch.
        apps = list(
            batch.applications.filter(status=ApplicationStatus.PRA_SELEKSI)
            .select_related("applicant__user", "job", "batch", "interview_cohort")
        )

        if not apps:
            return []

        # INTERVIEW: per-app transition (pra_seleksi_passed gate + notifications).
        if new_status == ApplicationStatus.INTERVIEW:
            updated: list[JobApplication] = []
            for app in apps:
                cls.transition(
                    application=app,
                    new_status=ApplicationStatus.INTERVIEW,
                    actor=actor,
                    note=note,
                    interview_cohort=interview_cohort,
                )
                updated.append(app)
            return updated

        now = timezone.now()
        update_kwargs: dict = {
            "status": new_status,
            "reviewed_by": actor,
            "reviewed_at": now,
        }

        old_statuses = {app.pk: app.status for app in apps}

        batch.applications.filter(pk__in=[a.pk for a in apps]).update(**update_kwargs)

        ApplicationStatusHistory.objects.bulk_create([
            ApplicationStatusHistory(
                application=app,
                from_status=old_statuses[app.pk],
                to_status=new_status,
                changed_by=actor,
                note=note,
            )
            for app in apps
        ])

        # Reflect new state on in-memory objects so callers see updated rows.
        for app in apps:
            app.status = new_status

        from audit.models import AuditResourceType

        _audit_status_change(
            actor=actor,
            resource_type=AuditResourceType.BATCH,
            resource_id=batch.pk,
            resource_label=batch.name,
            summary=(
                f"Bulk ubah status {len(apps)} lamaran di batch '{batch.name}' "
                f"ke {new_status}"
            ),
            metadata={
                "count": len(apps),
                "to_status": new_status,
                "job_id": batch.job_id,
            },
        )

        return apps

    # ------------------------------------------------------------------
    # Interview Cohort operations
    # ------------------------------------------------------------------

    @classmethod
    @transaction.atomic
    def create_cohort(
        cls,
        job: LowonganKerja,
        name: str,
        created_by: "CustomUser",
        notes: str = "",
        interview_date=None,
        interview_location: str = "",
        interview_notes: str = "",
    ) -> InterviewCohort:
        """Create an interview cohort for a job. No applicants yet."""
        return InterviewCohort.objects.create(
            job=job,
            name=name,
            notes=notes,
            interview_date=interview_date,
            interview_location=interview_location,
            interview_notes=interview_notes,
            created_by=created_by,
            is_active=True,
        )

    @classmethod
    @transaction.atomic
    def schedule_cohort(
        cls,
        cohort: InterviewCohort,
        interview_date=None,
        interview_location: str = "",
        interview_notes: str = "",
    ) -> InterviewCohort:
        """Set or update the interview schedule on a cohort."""
        cohort.interview_date = interview_date
        cohort.interview_location = interview_location
        cohort.interview_notes = interview_notes
        cohort.save(update_fields=[
            "interview_date",
            "interview_location",
            "interview_notes",
            "updated_at",
        ])
        return cohort

    @classmethod
    @transaction.atomic
    def cohort_bulk_transition(
        cls,
        cohort: InterviewCohort,
        new_status: str,
        actor: "CustomUser",
        note: str = "",
        placement_end_date: date | None = None,
    ) -> list[JobApplication]:
        """
        Bulk transition all eligible applications **in a cohort** at once.

        Valid targets from cohort scope:
          - DITERIMA  (from INTERVIEW; quota-checked at job level)
          - BERANGKAT (from DITERIMA)
          - SELESAI   (from BERANGKAT)
          - DITOLAK   (from INTERVIEW or DITERIMA)

        Used by the new admin UX: from interview onwards, every status
        change is scoped to the cohort (the operational unit), not to the
        original pra-seleksi batch.
        """
        actor_role = "admin" if (actor.role in _ADMIN_ROLES or actor.is_superuser) else "applicant"
        if actor_role != "admin":
            raise TransitionError("Hanya admin/staff yang dapat memindahkan status sesi interview.")

        # Valid source statuses for this target, restricted to non-PRA_SELEKSI
        # because cohorts only own INTERVIEW+ lifecycle.
        valid_froms = [
            current for (current, role), targets in TRANSITIONS.items()
            if role == "admin"
            and current != ApplicationStatus.PRA_SELEKSI
            and new_status in targets
        ]
        if not valid_froms:
            raise TransitionError(
                f"Status '{new_status}' tidak valid sebagai tujuan transisi dari sesi interview."
            )

        now = timezone.now()
        update_kwargs: dict = {
            "status": new_status,
            "reviewed_by": actor,
            "reviewed_at": now,
        }
        if new_status == ApplicationStatus.SELESAI:
            update_kwargs["placement_end_date"] = placement_end_date or now.date()

        apps = list(
            cohort.applications.filter(status__in=valid_froms)
            .select_related("applicant__user")
        )

        if new_status == ApplicationStatus.DITERIMA:
            job = cohort.job
            if job.quota is not None:
                already_accepted = JobApplication.objects.filter(
                    job=job,
                    status__in=[ApplicationStatus.DITERIMA, ApplicationStatus.BERANGKAT],
                ).exclude(pk__in=[a.pk for a in apps]).count()
                remaining_slots = job.quota - already_accepted
                if remaining_slots <= 0:
                    raise TransitionError(
                        f"Kuota penerimaan lowongan '{job.title}' sudah penuh "
                        f"({job.quota} pelamar diterima)."
                    )
                apps = apps[:remaining_slots]

        if not apps:
            return []

        old_statuses = {app.pk: app.status for app in apps}

        # When bulk-transitioning into DITERIMA, also reset the sub-step so
        # the admin begins advancing from MASUK_BERKAS_ASLI.
        if new_status == ApplicationStatus.DITERIMA:
            update_kwargs["diterima_current_step"] = (
                cls.DOCUMENT_COLLECTION_STEP_ORDER[0][0]
            )

        cohort.applications.filter(pk__in=[a.pk for a in apps]).update(**update_kwargs)

        ApplicationStatusHistory.objects.bulk_create([
            ApplicationStatusHistory(
                application=app,
                from_status=old_statuses[app.pk],
                to_status=new_status,
                changed_by=actor,
                note=note,
            )
            for app in apps
        ])

        for app in apps:
            app.status = new_status
            if new_status == ApplicationStatus.SELESAI:
                app.placement_end_date = update_kwargs["placement_end_date"]
            if new_status == ApplicationStatus.DITERIMA:
                app.diterima_current_step = update_kwargs["diterima_current_step"]

        from audit.models import AuditResourceType

        _audit_status_change(
            actor=actor,
            resource_type=AuditResourceType.COHORT,
            resource_id=cohort.pk,
            resource_label=cohort.name,
            summary=(
                f"Bulk ubah status {len(apps)} lamaran di sesi '{cohort.name}' "
                f"ke {new_status}"
            ),
            metadata={
                "count": len(apps),
                "to_status": new_status,
                "job_id": cohort.job_id,
            },
        )

        return apps

    @classmethod
    @transaction.atomic
    def move_applications_to_batch(
        cls,
        applications: list[JobApplication],
        target_batch: LamaranBatch,
        actor: "CustomUser",
    ) -> list[JobApplication]:
        """
        Re-batch applications within the **PRA_SELEKSI** stage of a job.
        Used to advance survivors from one tahapan to the next.

        Status is NOT changed — this is a container move only.
        Source and target batches must belong to the same job.
        """
        if not applications:
            return []

        actor_role = "admin" if (actor.role in _ADMIN_ROLES or actor.is_superuser) else "applicant"
        if actor_role != "admin":
            raise TransitionError("Hanya admin/staff yang dapat memindahkan batch pelamar.")

        ids: list[int] = []
        for app in applications:
            if app.status != ApplicationStatus.PRA_SELEKSI:
                raise TransitionError(
                    f"Pelamar '{app.applicant_id}' tidak lagi di tahap pra-seleksi."
                )
            if app.job_id != target_batch.job_id:
                raise TransitionError(
                    "Batch tujuan bukan milik lowongan yang sama."
                )
            ids.append(app.pk)

        JobApplication.objects.filter(pk__in=ids).update(
            batch=target_batch,
            pra_seleksi_passed=None,
            pra_seleksi_passed_at=None,
            pra_seleksi_passed_by=None,
            pra_seleksi_passed_notified_at=None,
            updated_at=timezone.now(),
        )
        for app in applications:
            app.batch = target_batch
            app.pra_seleksi_passed = None
            app.pra_seleksi_passed_at = None
            app.pra_seleksi_passed_by = None
            app.pra_seleksi_passed_notified_at = None

        return applications

    @classmethod
    @transaction.atomic
    def mark_pra_seleksi_passed(
        cls,
        application: JobApplication,
        actor: "CustomUser",
        note: str = "",
    ) -> JobApplication:
        """
        Admin marks applicant as passed pra-seleksi (sub-status).
        Status stays PRA_SELEKSI until advanced to INTERVIEW.

        Internal only: the applicant is not notified and does not see this
        flag until an admin calls notify_pra_seleksi_passed()
        (see JobApplicationSerializer.to_representation).
        """
        actor_role = (
            "admin"
            if (actor.role in _ADMIN_ROLES or actor.is_superuser)
            else "applicant"
        )
        if actor_role != "admin":
            raise TransitionError(
                "Hanya admin/staff yang dapat menandai hasil pra-seleksi."
            )
        if application.status != ApplicationStatus.PRA_SELEKSI:
            raise TransitionError(
                "Hanya pelamar di tahap Pra-Seleksi yang dapat ditandai diterima."
            )
        if application.pra_seleksi_passed:
            return application

        now = timezone.now()
        application.pra_seleksi_passed = True
        application.pra_seleksi_passed_at = now
        application.pra_seleksi_passed_by = actor
        application.reviewed_by = actor
        application.reviewed_at = now
        application.save(
            update_fields=[
                "pra_seleksi_passed",
                "pra_seleksi_passed_at",
                "pra_seleksi_passed_by",
                "reviewed_by",
                "reviewed_at",
                "updated_at",
            ]
        )

        history_note = note.strip() or "Diterima pada tahap pra-seleksi."
        ApplicationStatusHistory.objects.create(
            application=application,
            from_status=application.status,
            to_status=application.status,
            changed_by=actor,
            note=history_note,
        )

        # No applicant notification here: "lulus pra-seleksi" is an internal
        # admin mark (admins cross-check it against their Excel first). Admins
        # announce it explicitly via notify_pra_seleksi_passed().
        return application

    @classmethod
    def notify_pra_seleksi_passed(
        cls,
        applications: list[JobApplication],
        actor: "CustomUser",
    ) -> tuple[list[JobApplication], list[dict]]:
        """
        Send the "Lulus Pra-Seleksi" notification to applicants an admin has
        already marked passed, and record when it was sent. Once sent, the
        applicant can also see the passed flag in the app.

        Returns (notified, skipped). Already-notified applications are skipped
        so pressing the button twice never double-sends.
        """
        actor_role = (
            "admin"
            if (actor.role in _ADMIN_ROLES or actor.is_superuser)
            else "applicant"
        )
        if actor_role != "admin":
            raise TransitionError(
                "Hanya admin/staff yang dapat mengirim notifikasi pra-seleksi."
            )

        notified: list[JobApplication] = []
        skipped: list[dict] = []
        for app in applications:
            if app.status != ApplicationStatus.PRA_SELEKSI or not app.pra_seleksi_passed:
                skipped.append({
                    "application_id": app.pk,
                    "reason": "Pelamar belum ditandai diterima pra-seleksi.",
                })
                continue
            if app.pra_seleksi_passed_notified_at:
                skipped.append({
                    "application_id": app.pk,
                    "reason": "Notifikasi sudah pernah dikirim.",
                })
                continue

            # Mark first (conditional update) so concurrent clicks can't double-send.
            now = timezone.now()
            claimed = JobApplication.objects.filter(
                pk=app.pk, pra_seleksi_passed_notified_at__isnull=True
            ).update(pra_seleksi_passed_notified_at=now, updated_at=now)
            if not claimed:
                skipped.append({
                    "application_id": app.pk,
                    "reason": "Notifikasi sudah pernah dikirim.",
                })
                continue
            app.pra_seleksi_passed_notified_at = now
            cls._dispatch_pra_seleksi_passed(app)
            notified.append(app)
        return notified, skipped

    @classmethod
    def _dispatch_pra_seleksi_passed(cls, application: JobApplication) -> None:
        from account.services.notification_dispatcher import (
            build_application_context,
            dispatch,
        )
        from account.services.notification_events import NotificationEvent

        try:
            user = application.applicant.user
        except Exception:
            return
        if not user or not user.is_active:
            return

        ctx = build_application_context(application)
        ctx["user_name"] = user.full_name or user.email

        dispatch(
            event=NotificationEvent.APPLICATION_PRA_SELEKSI_PASSED,
            user=user,
            context=ctx,
            action_url=f"/lamaran/{application.pk}",
            action_label="Lihat Detail",
            deduplicate=False,
        )

    @classmethod
    @transaction.atomic
    def bulk_mark_pra_seleksi_passed(
        cls,
        applications: list[JobApplication],
        actor: "CustomUser",
        note: str = "",
    ) -> tuple[list[JobApplication], list[dict]]:
        """Mark many applications as passed pra-seleksi. Returns (updated, failed)."""
        updated: list[JobApplication] = []
        failed: list[dict] = []
        for app in applications:
            try:
                updated.append(cls.mark_pra_seleksi_passed(app, actor, note=note))
            except TransitionError as e:
                failed.append({"application_id": app.pk, "reason": str(e)})
        return updated, failed

    @classmethod
    @transaction.atomic
    def transfer_pra_seleksi_to_interview(
        cls,
        application: JobApplication,
        target_job: LowonganKerja,
        interview_cohort: InterviewCohort,
        actor: "CustomUser",
        note: str = "",
    ) -> tuple[JobApplication, JobApplication]:
        """
        Close pra-seleksi on the source lowongan (TRANSFERRED) and open a new
        lamaran on another lowongan directly at INTERVIEW + cohort.

        Konfirmasi hadir / pra_seleksi_passed are not required.
        """
        actor_role = (
            "admin"
            if (actor.role in _ADMIN_ROLES or actor.is_superuser)
            else "applicant"
        )
        if actor_role != "admin":
            raise TransitionError(
                "Hanya admin/staff yang dapat memindahkan pelamar ke lowongan lain."
            )

        if application.status != ApplicationStatus.PRA_SELEKSI:
            raise TransitionError(
                "Hanya pelamar di tahap Pra-Seleksi yang dapat dipindahkan ke "
                "interview lowongan lain."
            )
        if application.transferred_to_id:
            raise TransitionError("Lamaran ini sudah pernah dipindahkan ke lowongan lain.")
        if target_job.pk == application.job_id:
            raise TransitionError(
                "Lowongan tujuan harus berbeda dari lowongan saat ini. "
                "Gunakan aksi pindah sesi interview pada lowongan yang sama."
            )
        if interview_cohort.job_id != target_job.pk:
            raise TransitionError(
                "Sesi interview yang dipilih bukan untuk lowongan tujuan."
            )
        if not interview_cohort.is_active:
            raise TransitionError("Sesi interview yang dipilih sudah ditandai non-aktif.")

        now = timezone.now()
        transfer_note = (note or "").strip() or (
            f"Dipindahkan ke lowongan «{target_job.title}» — sesi «{interview_cohort.name}»."
        )

        old_status = application.status
        application.status = ApplicationStatus.TRANSFERRED
        application.reviewed_by = actor
        application.reviewed_at = now
        application.transferred_at = now
        application.transferred_by = actor
        application.transfer_note = transfer_note
        application.save(
            update_fields=[
                "status",
                "reviewed_by",
                "reviewed_at",
                "transferred_at",
                "transferred_by",
                "transfer_note",
                "updated_at",
            ]
        )

        ApplicationStatusHistory.objects.create(
            application=application,
            from_status=old_status,
            to_status=ApplicationStatus.TRANSFERRED,
            changed_by=actor,
            note=transfer_note,
        )

        new_app = JobApplication.objects.create(
            applicant=application.applicant,
            job=target_job,
            batch=None,
            interview_cohort=interview_cohort,
            status=ApplicationStatus.INTERVIEW,
            assigned_by=actor,
            reviewed_by=actor,
            reviewed_at=now,
            applied_at=now,
            transferred_from=application,
            transferred_at=now,
            transferred_by=actor,
            transfer_note=transfer_note,
        )

        application.transferred_to = new_app
        application.save(update_fields=["transferred_to", "updated_at"])

        ApplicationStatusHistory.objects.create(
            application=new_app,
            from_status="",
            to_status=ApplicationStatus.INTERVIEW,
            changed_by=actor,
            note=(
                f"Lamaran dibuat dari transfer pra-seleksi lamaran #{application.pk} "
                f"({application.job.title})."
            ),
        )

        cls._notify_transferred_to_interview(
            source=application,
            new_application=new_app,
            note=transfer_note,
        )

        return application, new_app

    @classmethod
    def _notify_transferred_to_interview(
        cls,
        *,
        source: JobApplication,
        new_application: JobApplication,
        note: str,
    ) -> None:
        from account.services.notification_dispatcher import (
            build_application_context,
            dispatch,
        )
        from account.services.notification_events import NotificationEvent

        try:
            user = source.applicant.user
        except Exception:
            return
        if not user or not user.is_active:
            return

        src_ctx = build_application_context(source)
        src_ctx["user_name"] = user.full_name or user.email
        src_ctx["target_job_title"] = new_application.job.title
        src_ctx["notes"] = note
        dispatch(
            event=NotificationEvent.APPLICATION_TRANSFERRED,
            user=user,
            context=src_ctx,
            action_url=f"/lamaran/{new_application.pk}",
            action_label="Lihat Lamaran Baru",
            deduplicate=False,
        )

    @classmethod
    @transaction.atomic
    def bulk_transfer_pra_seleksi_to_interview(
        cls,
        applications: list[JobApplication],
        target_job: LowonganKerja,
        interview_cohort: InterviewCohort,
        actor: "CustomUser",
        note: str = "",
    ) -> tuple[list[tuple[JobApplication, JobApplication]], list[dict]]:
        """Returns ([(source, new), ...], failed)."""
        results: list[tuple[JobApplication, JobApplication]] = []
        failed: list[dict] = []
        for app in applications:
            try:
                pair = cls.transfer_pra_seleksi_to_interview(
                    application=app,
                    target_job=target_job,
                    interview_cohort=interview_cohort,
                    actor=actor,
                    note=note,
                )
                results.append(pair)
            except TransitionError as e:
                failed.append({"application_id": app.pk, "reason": str(e)})
        return results, failed

    @classmethod
    @transaction.atomic
    def move_applications_to_cohort(
        cls,
        applications: list[JobApplication],
        target_cohort: InterviewCohort,
        actor: "CustomUser",
    ) -> list[JobApplication]:
        """
        Re-cohort applications within the **INTERVIEW+** stages of a job.
        Status is NOT changed — only the cohort assignment.
        Used when the admin reschedules an applicant to another interview
        session, or moves them between cohorts before/after interview.
        """
        if not applications:
            return []

        actor_role = "admin" if (actor.role in _ADMIN_ROLES or actor.is_superuser) else "applicant"
        if actor_role != "admin":
            raise TransitionError("Hanya admin/staff yang dapat memindahkan cohort pelamar.")

        if not target_cohort.is_active:
            raise TransitionError("Sesi interview tujuan sudah ditandai non-aktif.")

        eligible_statuses = {
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.DITERIMA,
            ApplicationStatus.BERANGKAT,
            ApplicationStatus.SELESAI,
            ApplicationStatus.DITOLAK,
        }

        ids: list[int] = []
        for app in applications:
            if app.status not in eligible_statuses:
                raise TransitionError(
                    "Pelamar belum mencapai tahap interview, tidak bisa dipindah ke cohort."
                )
            if app.job_id != target_cohort.job_id:
                raise TransitionError(
                    "Cohort tujuan bukan milik lowongan yang sama."
                )
            ids.append(app.pk)

        JobApplication.objects.filter(pk__in=ids).update(
            interview_cohort=target_cohort,
            updated_at=timezone.now(),
        )
        for app in applications:
            app.interview_cohort = target_cohort

        return applications

    @classmethod
    @transaction.atomic
    def confirm_attendance(
        cls,
        application: JobApplication,
        applicant_user: "CustomUser",
        stage: str | None = None,
    ) -> JobApplication:
        """
        Applicant confirms attendance for a stage.
        If stage is omitted, current status is used.

        Raises:
          TransitionError — if wrong stage or unauthorized user.
          ValueError      — if already confirmed.
        """
        try:
            profile = applicant_user.applicant_profile
        except Exception:
            raise TransitionError("Hanya pelamar yang dapat mengkonfirmasi kehadiran.")

        if application.applicant_id != profile.pk:
            raise TransitionError("Anda tidak berhak mengkonfirmasi lamaran ini.")

        now = timezone.now()
        target_stage = stage or application.status
        if target_stage not in JobApplication.ATTENDANCE_TRACKED_STATUSES:
            raise ValueError("Tahap konfirmasi hadir tidak valid.")

        reached = set(
            application.status_history.values_list("to_status", flat=True)
        )
        reached.add(application.status)
        if target_stage not in reached:
            raise TransitionError(
                "Konfirmasi hadir hanya dapat dilakukan untuk tahapan yang sudah dicapai."
            )

        if target_stage == ApplicationStatus.DITERIMA:
            cls._ensure_document_collection_complete(application)

        attendance_map = (
            dict(application.attendance_by_stage)
            if isinstance(application.attendance_by_stage, dict)
            else {}
        )
        if attendance_map.get(target_stage):
            raise ValueError("Kehadiran untuk tahapan ini sudah dikonfirmasi sebelumnya.")
        attendance_map[target_stage] = now.isoformat()
        application.attendance_by_stage = attendance_map

        update_fields = ["attendance_by_stage", "updated_at"]

        # Keep legacy fields in sync for existing UI/queries.
        if target_stage == ApplicationStatus.PRA_SELEKSI and not application.pra_seleksi_confirmed_at:
            application.pra_seleksi_confirmed_at = now
            update_fields.append("pra_seleksi_confirmed_at")
        elif target_stage == ApplicationStatus.INTERVIEW and not application.interview_confirmed_at:
            application.interview_confirmed_at = now
            update_fields.append("interview_confirmed_at")

        application.save(update_fields=update_fields)

        return application

    @classmethod
    @transaction.atomic
    def mark_placement_completed(
        cls,
        application: JobApplication,
        applicant_user: "CustomUser",
        note: str = "Pelamar mengkonfirmasi telah selesai bekerja dan kembali ke Indonesia.",
    ) -> JobApplication:
        """
        Applicant self-service completion:
        BERANGKAT -> SELESAI.
        """
        try:
            profile = applicant_user.applicant_profile
        except Exception:
            raise TransitionError("Hanya pelamar yang dapat mengkonfirmasi status selesai.")

        if application.applicant_id != profile.pk:
            raise TransitionError("Anda tidak berhak mengubah lamaran ini.")

        if application.status != ApplicationStatus.BERANGKAT:
            raise TransitionError(
                "Konfirmasi selesai hanya tersedia saat status lamaran masih Berangkat."
            )

        old_status = application.status
        now = timezone.now()
        application.status = ApplicationStatus.SELESAI
        application.reviewed_at = now
        application.placement_end_date = now.date()
        application.save(update_fields=[
            "status",
            "reviewed_at",
            "placement_end_date",
            "updated_at",
        ])

        ApplicationStatusHistory.objects.create(
            application=application,
            from_status=old_status,
            to_status=ApplicationStatus.SELESAI,
            changed_by=applicant_user,
            note=note,
        )
        return application


