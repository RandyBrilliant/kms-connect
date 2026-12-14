"""
Serializers untuk konten main app:
- News: berita / pengumuman di halaman utama.
- LowonganKerja: lowongan kerja yang dikelola dari backoffice.
- LamaranBatch: grup penugasan pelamar oleh admin.
- JobApplication: lamaran individual dalam sebuah batch.
"""

from rest_framework import serializers
from django.utils import timezone

from account.models import UserRole
from account.serializers import _staff_rujukan_display_name

from .models import (
    ApplicationStatus,
    ApplicationStatusHistory,
    BatchAnnouncement,
    InterviewCohort,
    InterviewCohortAnnouncement,
    JobApplication,
    JobStatus,
    LamaranBatch,
    LowonganKerja,
    News,
    NewsStatus,
)
from .services import ApplicationService


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------


class NewsSerializer(serializers.ModelSerializer):
    """CRUD berita untuk admin/backoffice."""

    created_by_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = News
        fields = [
            "id",
            "title",
            "slug",
            "summary",
            "content",
            "hero_image",
            "status",
            "is_pinned",
            "published_at",
            "created_by",
            "created_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by", "created_by_name", "created_at", "updated_at"]

    def get_created_by_name(self, obj) -> str | None:
        """
        Nama pembuat berita (Admin/Staff). Menggunakan full_name bila ada,
        jika tidak fallback ke email. Digunakan untuk tampilan metadata di frontend.
        """
        user = getattr(obj, "created_by", None)
        if not user:
            return None
        return user.full_name or user.email

    def create(self, validated_data):
        request = self.context.get("request")
        user = getattr(request, "user", None)

        # Auto-set created_by from request user when available
        if user and getattr(user, "is_authenticated", False):
            validated_data.setdefault("created_by", user)

        # Auto-set published_at when status is PUBLISHED and not provided
        status_value = validated_data.get("status")
        if status_value == NewsStatus.PUBLISHED and not validated_data.get("published_at"):
            validated_data["published_at"] = timezone.now()

        return super().create(validated_data)

    def update(self, instance, validated_data):
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # When moving from non-published to PUBLISHED and published_at is empty, auto-fill timestamp
        if (
            old_status != NewsStatus.PUBLISHED
            and new_status == NewsStatus.PUBLISHED
            and not instance.published_at
            and not validated_data.get("published_at")
        ):
            validated_data["published_at"] = timezone.now()

        return super().update(instance, validated_data)


# ---------------------------------------------------------------------------
# LowonganKerja
# ---------------------------------------------------------------------------


class LowonganKerjaSerializer(serializers.ModelSerializer):
    """CRUD lowongan kerja untuk admin/backoffice."""

    company_name = serializers.SerializerMethodField(read_only=True)
    created_by_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = LowonganKerja
        fields = [
            "id",
            "title",
            "slug",
            "company",
            "company_name",
            "location_country",
            "location_city",
            "description",
            "requirements",
            "employment_type",
            "salary_min",
            "salary_max",
            "currency",
            "status",
            "posted_at",
            "deadline",
            "start_date",
            "quota",
            "created_by",
            "created_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "company_name", "created_by", "created_by_name", "created_at", "updated_at"]

    def get_company_name(self, obj) -> str | None:
        company = getattr(obj, "company", None)
        if not company:
            return None
        return company.company_name

    def get_created_by_name(self, obj) -> str | None:
        user = getattr(obj, "created_by", None)
        if not user:
            return None
        return user.full_name or user.email

    def create(self, validated_data):
        request = self.context.get("request")
        user = getattr(request, "user", None)

        # Auto-set created_by from request user when available
        if user and getattr(user, "is_authenticated", False):
            validated_data.setdefault("created_by", user)

        # Auto-set posted_at when status is OPEN and not provided
        status_value = validated_data.get("status")
        if status_value == JobStatus.OPEN and not validated_data.get("posted_at"):
            validated_data["posted_at"] = timezone.now()

        instance = LowonganKerja(**validated_data)
        self._validate_dates(instance)
        instance.save()
        return instance

    def update(self, instance, validated_data):
        old_status = instance.status
        new_status = validated_data.get("status", old_status)

        # When moving from DRAFT to OPEN and posted_at is empty, auto-fill timestamp
        if (
            old_status != JobStatus.OPEN
            and new_status == JobStatus.OPEN
            and not instance.posted_at
            and not validated_data.get("posted_at")
        ):
            validated_data["posted_at"] = timezone.now()

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        self._validate_dates(instance)
        instance.save()
        return instance

    def _validate_dates(self, instance: LowonganKerja) -> None:
        """
        Ensure deadline is not before posted_at when both are provided.
        """
        posted_at = instance.posted_at
        deadline = instance.deadline
        if posted_at and deadline and deadline < posted_at:
            raise serializers.ValidationError(
                {
                    "deadline": [
                        "Batas akhir lamaran tidak boleh lebih awal dari tanggal mulai diposting."
                    ]
                }
            )


# ---------------------------------------------------------------------------
# JobApplication
# ---------------------------------------------------------------------------


class ApplicationStatusHistorySerializer(serializers.ModelSerializer):
    """Read-only audit trail entry for a single status change."""

    changed_by_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = ApplicationStatusHistory
        fields = [
            "id",
            "from_status",
            "to_status",
            "changed_by",
            "changed_by_name",
            "changed_at",
            "note",
        ]
        read_only_fields = fields

    def get_changed_by_name(self, obj) -> str | None:
        if not obj.changed_by:
            return None
        return obj.changed_by.full_name or obj.changed_by.email


class JobApplicationSerializer(serializers.ModelSerializer):
    """
    Full read serializer for JobApplication.
    Used for all GET responses — includes status_history inline so the
    frontend gets the complete audit trail in a single call.
    """

    applicant_name = serializers.SerializerMethodField(read_only=True)
    applicant_email = serializers.SerializerMethodField(read_only=True)
    job_title = serializers.SerializerMethodField(read_only=True)
    company_name = serializers.SerializerMethodField(read_only=True)
    assigned_by_name = serializers.SerializerMethodField(read_only=True)
    batch_name = serializers.SerializerMethodField(read_only=True)
    batch_tahap_order = serializers.IntegerField(
        source="batch.tahap_order", read_only=True, allow_null=True,
    )
    batch_tahap_label = serializers.SerializerMethodField(read_only=True)
    interview_cohort_name = serializers.SerializerMethodField(read_only=True)
    pra_seleksi_date = serializers.DateTimeField(
        source="batch.pra_seleksi_date", read_only=True
    )
    pra_seleksi_location = serializers.CharField(
        source="batch.pra_seleksi_location", read_only=True
    )
    pra_seleksi_notes = serializers.CharField(
        source="batch.pra_seleksi_notes", read_only=True
    )
    # Interview info: prefer InterviewCohort, fall back to legacy batch fields.
    # Keeps mobile JSON shape stable so older app builds keep working.
    interview_date = serializers.SerializerMethodField(read_only=True)
    interview_location = serializers.SerializerMethodField(read_only=True)
    interview_notes = serializers.SerializerMethodField(read_only=True)
    cooldown_eligible_date = serializers.SerializerMethodField(read_only=True)
    status_history = serializers.SerializerMethodField(read_only=True)
    applicant_nik = serializers.SerializerMethodField(read_only=True)
    referrer_display_name = serializers.SerializerMethodField(read_only=True)
    referrer_code = serializers.SerializerMethodField(read_only=True)
    applicant_user = serializers.SerializerMethodField(read_only=True)
    attendance_by_stage = serializers.SerializerMethodField(read_only=True)
    attendance_marked_at_by_stage = serializers.SerializerMethodField(read_only=True)
    reached_stages = serializers.SerializerMethodField(read_only=True)
    document_collection_progress = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_complete = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_confirmed_at = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_ready_for_departure = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_pending_items = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_pending_labels = serializers.SerializerMethodField(read_only=True)
    diterima_step_confirmations = serializers.SerializerMethodField(read_only=True)
    diterima_current_step = serializers.CharField(read_only=True)
    # Admin process snapshot (ApplicantProfile) — used by job detail DITERIMA / Medical table.
    tgl_medical = serializers.SerializerMethodField(read_only=True)
    hasil_medical = serializers.SerializerMethodField(read_only=True)
    tgl_bayar_sml = serializers.SerializerMethodField(read_only=True)
    tgl_fwcm_psikotes = serializers.SerializerMethodField(read_only=True)
    tgl_bayar_psikotes = serializers.SerializerMethodField(read_only=True)
    no_id_sisko = serializers.SerializerMethodField(read_only=True)
    # Paspor snapshot (profil + berkas tipe "paspor") — tab DITERIMA / Buat Paspor.
    has_passport = serializers.SerializerMethodField(read_only=True)
    passport_number = serializers.SerializerMethodField(read_only=True)
    passport_issue_date = serializers.SerializerMethodField(read_only=True)
    passport_expiry_date = serializers.SerializerMethodField(read_only=True)
    passport_issue_place = serializers.SerializerMethodField(read_only=True)
    passport_file_url = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = JobApplication
        fields = [
            "id",
            "applicant",
            "applicant_user",
            "applicant_name",
            "applicant_email",
            "applicant_nik",
            "referrer_display_name",
            "referrer_code",
            "job",
            "job_title",
            "company_name",
            "batch",
            "batch_name",
            "batch_tahap_order",
            "batch_tahap_label",
            "interview_cohort",
            "interview_cohort_name",
            "status",
            "pra_seleksi_date",
            "pra_seleksi_location",
            "pra_seleksi_notes",
            "interview_date",
            "interview_location",
            "interview_notes",
            "pra_seleksi_confirmed_at",
            "pra_seleksi_passed",
            "pra_seleksi_passed_at",
            "pra_seleksi_passed_notified_at",
            "transferred_from",
            "transferred_to",
            "transferred_at",
            "transfer_note",
            "interview_confirmed_at",
            "applied_at",
            "placement_end_date",
            "cooldown_eligible_date",
            "assigned_by",
            "assigned_by_name",
            "notes",
            "status_history",
            "attendance_by_stage",
            "attendance_marked_at_by_stage",
            "reached_stages",
            "document_collection_progress",
            "pengumpulan_dokumen_complete",
            "pengumpulan_dokumen_confirmed_at",
            "pengumpulan_dokumen_ready_for_departure",
            "pengumpulan_dokumen_pending_items",
            "pengumpulan_dokumen_pending_labels",
            "diterima_step_confirmations",
            "diterima_current_step",
            "tgl_medical",
            "hasil_medical",
            "tgl_bayar_sml",
            "tgl_fwcm_psikotes",
            "tgl_bayar_psikotes",
            "no_id_sisko",
            "has_passport",
            "passport_number",
            "passport_issue_date",
            "passport_expiry_date",
            "passport_issue_place",
            "passport_file_url",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "applicant_user",
            "applicant_name",
            "applicant_email",
            "applicant_nik",
            "referrer_display_name",
            "referrer_code",
            "job_title",
            "company_name",
            "batch_name",
            "batch_tahap_order",
            "batch_tahap_label",
            "interview_cohort",
            "interview_cohort_name",
            "cooldown_eligible_date",
            "pra_seleksi_confirmed_at",
            "pra_seleksi_passed",
            "pra_seleksi_passed_at",
            "pra_seleksi_passed_notified_at",
            "transferred_from",
            "transferred_to",
            "transferred_at",
            "transfer_note",
            "interview_confirmed_at",
            "pra_seleksi_notes",
            "interview_notes",
            "status_history",
            "attendance_by_stage",
            "attendance_marked_at_by_stage",
            "reached_stages",
            "document_collection_progress",
            "pengumpulan_dokumen_complete",
            "pengumpulan_dokumen_confirmed_at",
            "pengumpulan_dokumen_ready_for_departure",
            "pengumpulan_dokumen_pending_items",
            "pengumpulan_dokumen_pending_labels",
            "diterima_step_confirmations",
            "diterima_current_step",
            "tgl_medical",
            "hasil_medical",
            "tgl_bayar_sml",
            "tgl_fwcm_psikotes",
            "tgl_bayar_psikotes",
            "no_id_sisko",
            "has_passport",
            "passport_number",
            "passport_issue_date",
            "passport_expiry_date",
            "passport_issue_place",
            "passport_file_url",
            "applied_at",
            "created_at",
            "updated_at",
        ]

    def _is_applicant_requester(self) -> bool:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return bool(
            user
            and getattr(user, "is_authenticated", False)
            and getattr(user, "role", None) == UserRole.APPLICANT
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # "Lulus pra-seleksi" is an internal admin mark (verified against Excel
        # before announcing) — hide it from the applicant until an admin sends
        # the notification (pra_seleksi_passed_notified_at).
        if self._is_applicant_requester() and not instance.pra_seleksi_passed_notified_at:
            for key in (
                "pra_seleksi_passed",
                "pra_seleksi_passed_at",
                "pra_seleksi_passed_notified_at",
            ):
                if key in data:
                    data[key] = None
        return data

    def _applicant_profile_for_job_app(self, obj):
        # JobApplication.applicant is an ApplicantProfile FK (not CustomUser).
        return getattr(obj, "applicant", None)

    def get_tgl_medical(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p or p.tgl_medical is None:
            return None
        return p.tgl_medical

    def get_hasil_medical(self, obj) -> str:
        p = self._applicant_profile_for_job_app(obj)
        if not p:
            return ""
        return (p.hasil_medical or "").strip()

    def get_tgl_bayar_sml(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p or p.tgl_bayar_sml is None:
            return None
        return p.tgl_bayar_sml

    def get_tgl_fwcm_psikotes(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p or p.tgl_fwcm_psikotes is None:
            return None
        return p.tgl_fwcm_psikotes

    def get_tgl_bayar_psikotes(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p or p.tgl_bayar_psikotes is None:
            return None
        return p.tgl_bayar_psikotes

    def get_no_id_sisko(self, obj) -> str:
        p = self._applicant_profile_for_job_app(obj)
        if not p:
            return ""
        return (getattr(p, "no_id_sisko", None) or "").strip()

    def get_has_passport(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p:
            return None
        return getattr(p, "has_passport", None)

    def get_passport_number(self, obj) -> str:
        p = self._applicant_profile_for_job_app(obj)
        if not p:
            return ""
        return (getattr(p, "passport_number", None) or "").strip()

    def get_passport_issue_place(self, obj) -> str:
        p = self._applicant_profile_for_job_app(obj)
        if not p:
            return ""
        return (getattr(p, "passport_issue_place", None) or "").strip()

    def get_passport_issue_date(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p or p.passport_issue_date is None:
            return None
        return p.passport_issue_date

    def get_passport_expiry_date(self, obj):
        p = self._applicant_profile_for_job_app(obj)
        if not p or p.passport_expiry_date is None:
            return None
        return p.passport_expiry_date

    def get_passport_file_url(self, obj) -> str | None:
        from account.document_file_access import document_view_endpoint
        from account.models import ApplicantDocument

        p = self._applicant_profile_for_job_app(obj)
        if not p:
            return None
        doc = None
        all_docs = getattr(p, "_prefetched_all_docs", None)
        if all_docs is not None:
            doc = next(
                (
                    d
                    for d in all_docs
                    if getattr(getattr(d, "document_type", None), "code", None) == "paspor"
                ),
                None,
            )
        else:
            pref = getattr(p, "_prefetched_paspor_docs", None)
            if pref is not None:
                doc = pref[0] if pref else None
            else:
                doc = (
                    ApplicantDocument.objects.filter(
                        applicant_profile=p, document_type__code="paspor"
                    )
                    .only("file")
                    .first()
                )
        if not doc or not doc.file:
            return None
        # The authenticated endpoint, not doc.file.url: the object URL is a
        # permanent public link, and these documents are passports.
        return document_view_endpoint(
            p.user_id, doc.pk, request=self.context.get("request")
        )

    def get_applicant_user(self, obj) -> int | None:
        applicant = getattr(obj, "applicant", None)
        if not applicant:
            return None
        uid = getattr(applicant, "user_id", None)
        return int(uid) if uid is not None else None

    def get_applicant_name(self, obj) -> str:
        applicant = getattr(obj, "applicant", None)
        if not applicant:
            return ""
        try:
            user = applicant.user
        except Exception:
            return ""
        if not user:
            return ""
        return user.full_name or ""

    def get_applicant_email(self, obj) -> str:
        applicant = getattr(obj, "applicant", None)
        if not applicant:
            return ""
        try:
            user = applicant.user
        except Exception:
            return ""
        if not user:
            return ""
        return user.email or ""

    def get_applicant_nik(self, obj) -> str:
        applicant = getattr(obj, "applicant", None)
        if not applicant:
            return ""
        return (getattr(applicant, "nik", None) or "").strip()

    def get_referrer_display_name(self, obj) -> str:
        applicant = getattr(obj, "applicant", None)
        if not applicant or not getattr(applicant, "referrer_id", None):
            return ""
        ref = applicant.referrer
        if not ref:
            return ""
        raw_name = (getattr(ref, "full_name", None) or "").strip()
        email = getattr(ref, "email", None) or ""
        return _staff_rujukan_display_name(full_name=raw_name, email=email)

    def get_referrer_code(self, obj) -> str:
        applicant = getattr(obj, "applicant", None)
        if not applicant or not getattr(applicant, "referrer_id", None):
            return ""
        ref = applicant.referrer
        if not ref:
            return ""
        return (getattr(ref, "referral_code", None) or "").strip()

    def get_job_title(self, obj) -> str:
        job = getattr(obj, "job", None)
        if not job:
            return ""
        return getattr(job, "title", "") or ""

    def get_company_name(self, obj) -> str:
        job = getattr(obj, "job", None)
        if not job:
            return ""
        company = getattr(job, "company", None)
        if not company:
            return ""
        return getattr(company, "company_name", "") or ""

    def get_assigned_by_name(self, obj) -> str | None:
        if not obj.assigned_by:
            return None
        return obj.assigned_by.full_name or obj.assigned_by.email

    def get_batch_name(self, obj) -> str | None:
        batch = getattr(obj, "batch", None)
        if not batch:
            return None
        return getattr(batch, "name", None)

    def get_batch_tahap_label(self, obj) -> str | None:
        batch = getattr(obj, "batch", None)
        if not batch:
            return None
        # `display_tahap_label` falls back to "Pra-Seleksi {tahap_order}".
        return batch.display_tahap_label

    def get_interview_cohort_name(self, obj) -> str | None:
        cohort = getattr(obj, "interview_cohort", None)
        if not cohort:
            return None
        return getattr(cohort, "name", None)

    def _interview_field(self, obj, field: str):
        """
        Resolve interview metadata with cohort-first / batch-fallback rule.

        - If the application has an interview_cohort, return its value.
        - Otherwise, fall back to the legacy field on the batch (kept for
          backward compatibility with old data and old mobile builds).
        """
        cohort = getattr(obj, "interview_cohort", None)
        if cohort is not None:
            return getattr(cohort, field, None)
        batch = getattr(obj, "batch", None)
        if batch is None:
            return None
        return getattr(batch, field, None)

    def get_interview_date(self, obj):
        return self._interview_field(obj, "interview_date")

    def get_interview_location(self, obj) -> str:
        value = self._interview_field(obj, "interview_location")
        return value or ""

    def get_interview_notes(self, obj) -> str:
        value = self._interview_field(obj, "interview_notes")
        return value or ""

    def get_cooldown_eligible_date(self, obj):
        """Serializable version of the model property."""
        return obj.cooldown_eligible_date

    def get_status_history(self, obj):
        include = bool(self.context.get("include_status_history"))
        if not include:
            return []
        return ApplicationStatusHistorySerializer(
            obj.status_history.all(),
            many=True,
            context=self.context,
        ).data

    def get_reached_stages(self, obj) -> list[str]:
        reached: list[str] = []
        seen = set()
        for item in obj.status_history.all():
            code = item.to_status
            if code and code not in seen:
                seen.add(code)
                reached.append(code)
        if obj.status and obj.status not in seen:
            reached.append(obj.status)
        return reached

    def get_attendance_marked_at_by_stage(self, obj) -> dict[str, str | None]:
        raw = obj.attendance_by_stage if isinstance(obj.attendance_by_stage, dict) else {}
        out: dict[str, str | None] = {
            code: raw.get(code) if isinstance(raw.get(code), str) else None
            for code in JobApplication.ATTENDANCE_TRACKED_STATUSES
        }

        # Backward compatibility for historical data before JSON field existed.
        if out.get(ApplicationStatus.PRA_SELEKSI) is None and obj.pra_seleksi_confirmed_at:
            out[ApplicationStatus.PRA_SELEKSI] = obj.pra_seleksi_confirmed_at.isoformat()
        if out.get(ApplicationStatus.INTERVIEW) is None and obj.interview_confirmed_at:
            out[ApplicationStatus.INTERVIEW] = obj.interview_confirmed_at.isoformat()
        return out

    def get_attendance_by_stage(self, obj) -> dict[str, bool]:
        marked_at = self.get_attendance_marked_at_by_stage(obj)
        return {code: bool(marked_at.get(code)) for code in JobApplication.ATTENDANCE_TRACKED_STATUSES}

    def get_document_collection_progress(self, obj) -> dict:
        cached = getattr(obj, "_job_app_doc_progress", None)
        if cached is not None:
            return cached
        if obj.status != ApplicationStatus.DITERIMA:
            result = {
                "items": [],
                "done_count": 0,
                "total_count": 0,
                "is_complete": False,
            }
        else:
            result = ApplicationService.get_document_collection_progress(obj)
        obj._job_app_doc_progress = result
        return result

    def get_pengumpulan_dokumen_complete(self, obj) -> bool:
        return bool(self.get_document_collection_progress(obj).get("is_complete"))

    def get_pengumpulan_dokumen_confirmed_at(self, obj):
        raw = obj.attendance_by_stage if isinstance(obj.attendance_by_stage, dict) else {}
        return raw.get("DITERIMA")

    def get_pengumpulan_dokumen_ready_for_departure(self, obj) -> bool:
        complete = self.get_pengumpulan_dokumen_complete(obj)
        confirmed = bool(self.get_pengumpulan_dokumen_confirmed_at(obj))
        return complete and confirmed

    def get_pengumpulan_dokumen_pending_items(self, obj) -> list[dict]:
        progress = self.get_document_collection_progress(obj)
        items = progress.get("items") if isinstance(progress, dict) else None
        if not isinstance(items, list):
            return []
        pending: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("done"):
                continue
            pending.append(
                {
                    "code": item.get("code", ""),
                    "label": item.get("label", ""),
                }
            )
        return pending

    def get_pengumpulan_dokumen_pending_labels(self, obj) -> list[str]:
        return [
            item.get("label", "")
            for item in self.get_pengumpulan_dokumen_pending_items(obj)
            if item.get("label")
        ]

    def get_diterima_step_confirmations(self, obj) -> dict[str, str | None]:
        """
        Returns a map of step_code → ISO-8601 timestamp (or None) for all
        9 document-collection steps, so the frontend always gets a complete
        predictable shape regardless of which steps have been confirmed.
        """
        raw = (
            dict(obj.diterima_step_confirmations)
            if isinstance(obj.diterima_step_confirmations, dict)
            else {}
        )
        return {
            code: raw.get(code) or None
            for code, _ in ApplicationService.DOCUMENT_COLLECTION_STEP_ORDER
        }


class ApplicationDocumentStepConfirmSerializer(serializers.Serializer):
    """
    Input serializer for POST /api/applicants/me/applications/{id}/confirm-step/.
    Pelamar confirms a single document-collection step within the DITERIMA stage.
    """

    step = serializers.ChoiceField(
        choices=[(code, label) for code, label in [
            ("MASUK_BERKAS_ASLI", "Masuk Berkas Asli"),
            ("MEDICAL", "Medical"),
            ("BUAT_ID_PEKERJA", "Buat ID Pekerja"),
            ("BUAT_PASPOR", "Buat Paspor"),
            ("FWCMS", "FWCMS"),
            ("PSIKOLOGI_TEST", "Psikologi Test"),
            ("PAP_BP3MI", "PAP BP3MI"),
            ("PDO_KILANG", "PDO Kilang"),
            ("PERSIAPAN_KEBERANGKATAN", "Persiapan Keberangkatan"),
        ]],
        help_text="Kode langkah yang dikonfirmasi oleh pelamar.",
    )


class ApplicationTransitionSerializer(serializers.Serializer):
    """
    Input serializer for PATCH /api/applications/{id}/transition/.
    Admin provides the desired next status and an optional note.
    Valid transitions (admin only):
      PRA_SELEKSI → INTERVIEW | DITOLAK
      INTERVIEW   → DITERIMA  | DITOLAK
      DITERIMA    → BERANGKAT | DITOLAK
      BERANGKAT   → SELESAI

    `interview_cohort` is required when target = INTERVIEW.
    """

    status = serializers.ChoiceField(
        choices=ApplicationStatus.choices,
        help_text="Status tujuan transisi.",
    )
    note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="Catatan opsional untuk perubahan status ini.",
    )
    placement_end_date = serializers.DateField(
        required=False,
        allow_null=True,
        help_text="Wajib diisi saat transisi ke SELESAI. Default: hari ini.",
    )
    interview_cohort = serializers.PrimaryKeyRelatedField(
        queryset=InterviewCohort.objects.all(),
        required=False,
        allow_null=True,
        help_text=(
            "ID InterviewCohort tujuan. Wajib saat status tujuan = INTERVIEW. "
            "Cohort harus di lowongan yang sama dengan lamaran."
        ),
    )

    def validate(self, attrs):
        target_status = attrs.get("status")
        cohort = attrs.get("interview_cohort")
        if target_status == ApplicationStatus.INTERVIEW and cohort is None:
            raise serializers.ValidationError({
                "interview_cohort": (
                    "Wajib diisi saat memindahkan pelamar ke tahap Interview. "
                    "Pilih sesi interview yang akan menerima pelamar."
                )
            })
        return attrs


class BulkApplicationTransitionSerializer(ApplicationTransitionSerializer):
    """
    Input serializer for POST /api/applications/bulk-transition/.
    Transitions selected application IDs in a single request.
    """

    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
        help_text="Daftar ID JobApplication yang akan ditransisikan.",
    )

    def validate_application_ids(self, value):
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


class ApplicationAttendanceConfirmSerializer(serializers.Serializer):
    """
    Input serializer for POST /api/applicants/me/applications/{id}/confirm/.
    If stage is omitted, current application status is used.
    """

    stage = serializers.ChoiceField(
        choices=ApplicationStatus.choices,
        required=False,
        help_text="Tahap yang dikonfirmasi hadirnya. Default: tahap status saat ini.",
    )


# ---------------------------------------------------------------------------
# LamaranBatch
# ---------------------------------------------------------------------------


class LamaranBatchSerializer(serializers.ModelSerializer):
    """
    Full read serializer for LamaranBatch.
    Returned by GET /api/batches/ and GET /api/batches/{id}/.

    Note: `interview_date / interview_location / interview_notes` are
    DEPRECATED on the batch. Interview metadata now lives on
    `InterviewCohort`. They are still serialized for backward compatibility
    with older clients.
    """

    job_title = serializers.SerializerMethodField(read_only=True)
    created_by_name = serializers.SerializerMethodField(read_only=True)
    display_tahap_label = serializers.CharField(read_only=True)
    applicant_count = serializers.SerializerMethodField(read_only=True)
    pra_seleksi_count = serializers.SerializerMethodField(read_only=True)
    rejected_count = serializers.SerializerMethodField(read_only=True)
    advanced_count = serializers.SerializerMethodField(read_only=True)
    confirmed_pra_seleksi_count = serializers.SerializerMethodField(read_only=True)
    passed_pra_seleksi_count = serializers.SerializerMethodField(read_only=True)
    transferred_count = serializers.SerializerMethodField(read_only=True)
    confirmed_interview_count = serializers.SerializerMethodField(read_only=True)
    diterima_count = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_confirmed_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = LamaranBatch
        fields = [
            "id",
            "job",
            "job_title",
            "name",
            "notes",
            # Tahapan
            "tahap_order",
            "tahap_label",
            "display_tahap_label",
            # Pra-seleksi schedule
            "pra_seleksi_date",
            "pra_seleksi_location",
            "pra_seleksi_notes",
            # Deprecated interview schedule (kept for backward compat)
            "interview_date",
            "interview_location",
            "interview_notes",
            # Stats
            "applicant_count",
            "pra_seleksi_count",
            "advanced_count",
            "rejected_count",
            "confirmed_pra_seleksi_count",
            "passed_pra_seleksi_count",
            "transferred_count",
            "confirmed_interview_count",
            "diterima_count",
            "pengumpulan_dokumen_confirmed_count",
            # Meta
            "created_by",
            "created_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "job_title",
            "display_tahap_label",
            "created_by",
            "created_by_name",
            "applicant_count",
            "pra_seleksi_count",
            "advanced_count",
            "rejected_count",
            "confirmed_pra_seleksi_count",
            "passed_pra_seleksi_count",
            "transferred_count",
            "confirmed_interview_count",
            "diterima_count",
            "pengumpulan_dokumen_confirmed_count",
            "created_at",
            "updated_at",
        ]

    def get_job_title(self, obj) -> str:
        return obj.job.title if obj.job else ""

    def get_created_by_name(self, obj) -> str | None:
        if not obj.created_by:
            return None
        return obj.created_by.full_name or obj.created_by.email

    def get_applicant_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_applicant_count", None)
        if annotated is not None:
            return int(annotated)
        return int(getattr(obj, "applicant_count", 0))

    def get_confirmed_pra_seleksi_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_confirmed_pra_seleksi_count", None)
        if annotated is not None:
            return int(annotated)
        return int(getattr(obj, "confirmed_pra_seleksi_count", 0))

    def get_passed_pra_seleksi_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_passed_pra_seleksi_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.applications.filter(
            status=ApplicationStatus.PRA_SELEKSI,
            pra_seleksi_passed=True,
        ).count()

    def get_confirmed_interview_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_confirmed_interview_count", None)
        if annotated is not None:
            return int(annotated)
        return int(getattr(obj, "confirmed_interview_count", 0))

    def get_pra_seleksi_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_pra_seleksi_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.applications.filter(
            status=ApplicationStatus.PRA_SELEKSI,
            pra_seleksi_passed__isnull=True,
        ).count()

    def get_advanced_count(self, obj) -> int:
        """Pelamar yang sudah lanjut ke tahap interview atau berikutnya."""
        annotated = getattr(obj, "_annotated_advanced_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.applications.filter(status__in=[
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.DITERIMA,
            ApplicationStatus.BERANGKAT,
            ApplicationStatus.SELESAI,
        ]).count()

    def get_rejected_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_rejected_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.applications.filter(status=ApplicationStatus.DITOLAK).count()

    def get_transferred_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_transferred_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.applications.filter(status=ApplicationStatus.TRANSFERRED).count()

    def get_diterima_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_diterima_count", None)
        if annotated is not None:
            return int(annotated)
        return obj.applications.filter(status=ApplicationStatus.DITERIMA).count()

    def get_pengumpulan_dokumen_confirmed_count(self, obj) -> int:
        """
        Number of DITERIMA-stage applications where applicant already clicked
        "Dokumen Selesai" (stored in attendance_by_stage['DITERIMA']).
        """
        annotated = getattr(obj, "_annotated_pengumpulan_dokumen_confirmed_count", None)
        if annotated is not None:
            return int(annotated)
        applications = obj.applications.filter(status=ApplicationStatus.DITERIMA).only(
            "attendance_by_stage"
        )
        count = 0
        for app in applications:
            attendance_map = app.attendance_by_stage if isinstance(app.attendance_by_stage, dict) else {}
            if attendance_map.get(ApplicationStatus.DITERIMA):
                count += 1
        return count


class LamaranBatchCreateSerializer(serializers.Serializer):
    """
    Input serializer for POST /api/batches/.
    Admin creates a new batch (one tahapan pra-seleksi) for a specific job.
    """

    job = serializers.PrimaryKeyRelatedField(
        queryset=LowonganKerja.objects.all(),
        help_text="ID lowongan kerja (semua status kecuali draf dapat dipakai operasional).",
    )
    name = serializers.CharField(
        max_length=100,
        help_text="Nama batch, misalnya 'Batch Maret 2026' (maks. 100 karakter).",
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Catatan umum untuk batch ini.",
    )
    tahap_order = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=50,
        help_text=(
            "Urutan tahapan pra-seleksi (1 = tahap pertama). Boleh sama dengan "
            "batch lain pada lowongan yang sama jika tahap dibagi paralel."
        ),
    )
    tahap_label = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=120,
        help_text="Label tahapan (mis. 'Psikotes', 'FGD'). Opsional.",
    )


class LamaranBatchUpdateSerializer(serializers.ModelSerializer):
    """Input serializer for PATCH /api/batches/{id}/ — name/notes/tahapan."""

    class Meta:
        model = LamaranBatch
        fields = ["name", "notes", "tahap_order", "tahap_label"]
        extra_kwargs = {
            "name": {"required": False},
            "notes": {"required": False, "allow_blank": True},
            "tahap_order": {"required": False, "min_value": 1, "max_value": 50},
            "tahap_label": {"required": False, "allow_blank": True},
        }


class GroupAssignSerializer(serializers.Serializer):
    """
    Input serializer for POST /api/batches/{id}/assign/.
    Admin picks applicants from the search/table result and submits their IDs in bulk.

    Workflow:
    1. Admin opens a batch detail page.
    2. Admin searches the applicant table by name or NIK/ID.
    3. Admin selects one or more rows (checkboxes).
    4. Admin clicks "Tambah ke Batch" → this serializer is submitted.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from account.models import ApplicantProfile
        self.fields["applicant_ids"] = serializers.PrimaryKeyRelatedField(
            queryset=ApplicantProfile.objects.select_related("user").filter(
                user__is_active=True
            ),
            many=True,
            help_text=(
                "Daftar ID ApplicantProfile yang akan ditambahkan ke batch ini. "
                "Maksimal 200 pelamar per permintaan."
            ),
        )

    note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="Catatan penugasan yang akan disimpan di riwayat status semua pelamar.",
    )

    def validate_applicant_ids(self, value):
        if len(value) == 0:
            raise serializers.ValidationError("Pilih minimal 1 pelamar.")
        if len(value) > 200:
            raise serializers.ValidationError("Maksimal 200 pelamar per permintaan.")
        return value


class BatchCheckEligibilitySerializer(serializers.Serializer):
    """
    Input serializer for POST /api/batches/{id}/check-eligibility/.
    Dry-run: returns eligibility status for each applicant without persisting anything.
    Used so the admin can see which selected applicants are eligible BEFORE assigning.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from account.models import ApplicantProfile
        self.fields["applicant_ids"] = serializers.PrimaryKeyRelatedField(
            queryset=ApplicantProfile.objects.select_related("user").filter(
                user__is_active=True
            ),
            many=True,
            help_text="Daftar ID ApplicantProfile untuk dicek kelayakannya.",
        )

    def validate_applicant_ids(self, value):
        if len(value) == 0:
            raise serializers.ValidationError("Pilih minimal 1 pelamar.")
        if len(value) > 200:
            raise serializers.ValidationError("Maksimal 200 pelamar per permintaan.")
        return value


class BatchScheduleSerializer(serializers.Serializer):
    """
    Input serializer for PATCH /api/batches/{id}/schedule/.
    Admin sets the date, location, and notes for pra_seleksi or interview stage.
    Both stages share this serializer; the 'stage' field determines which fields are written.
    """

    STAGE_CHOICES = [
        ("pra_seleksi", "Pra-Seleksi"),
        ("interview", "Interview"),
    ]

    stage = serializers.ChoiceField(
        choices=STAGE_CHOICES,
        help_text="Tahap yang dijadwalkan: 'pra_seleksi' atau 'interview'.",
    )
    date = serializers.DateTimeField(
        help_text="Tanggal dan waktu pelaksanaan tahap.",
    )
    location = serializers.CharField(
        max_length=255,
        help_text="Lokasi pelaksanaan (alamat lengkap atau nama gedung).",
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Informasi tambahan untuk peserta (dress code, dokumen yang dibawa, dll.).",
    )


# ---------------------------------------------------------------------------
# Applicant search (used by admin batch assignment table)
# ---------------------------------------------------------------------------


class ApplicantSearchSerializer(serializers.Serializer):
    """
    Read serializer for a single applicant row in the batch-assignment search table.
    Returned by GET /api/batches/{id}/eligible-applicants/?q=...

    Each row shows enough info for the admin to identify the applicant and
    decide whether to include them in the batch.
    """

    id = serializers.IntegerField(source="pk")
    nik = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()
    email = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()
    domicile = serializers.SerializerMethodField()
    # Whether this applicant passes all eligibility rules for the target batch/job.
    is_eligible = serializers.BooleanField(default=True)
    # Human-readable reason when is_eligible=False.
    ineligible_reason = serializers.CharField(allow_null=True, default=None)

    def get_nik(self, obj) -> str:
        return getattr(obj, "nik", "") or ""

    def get_full_name(self, obj) -> str:
        return obj.user.full_name if obj.user else ""

    def get_email(self, obj) -> str:
        return obj.user.email if obj.user else ""

    def get_phone(self, obj) -> str:
        return obj.user.phone_number if obj.user else ""

    def get_domicile(self, obj) -> str:
        """Kelurahan / Kecamatan / city concatenated for display."""
        parts = [
            getattr(obj, "domicile_kelurahan", None),
            getattr(obj, "domicile_kecamatan", None),
            getattr(obj, "domicile_city", None),
        ]
        return ", ".join(p for p in parts if p)


# ---------------------------------------------------------------------------
# BatchAnnouncement — broadcast pengumuman admin ke seluruh batch
# ---------------------------------------------------------------------------


class BatchAnnouncementSerializer(serializers.ModelSerializer):
    """
    Serializer baca untuk pengumuman batch.
    Digunakan oleh admin (list dan detail) dan pelamar (hanya baca).
    """

    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = BatchAnnouncement
        fields = [
            "id",
            "batch",
            "title",
            "body",
            "recipient_config",
            "created_by",
            "created_by_name",
            "created_at",
        ]
        read_only_fields = fields

    def get_created_by_name(self, obj) -> str | None:
        if obj.created_by:
            return obj.created_by.full_name or obj.created_by.email
        return None


class BatchAnnouncementCreateSerializer(serializers.Serializer):
    """
    Input serializer untuk admin membuat pengumuman batch baru.
    POST /api/batches/{id}/announcements/
    """

    title = serializers.CharField(
        max_length=200,
        help_text="Judul singkat pengumuman.",
    )
    body = serializers.CharField(
        help_text="Isi lengkap pengumuman yang akan dibaca pelamar.",
    )
    recipient_config = serializers.JSONField(
        required=False,
        help_text=(
            'Penerima: {"selection_type":"all_active"} atau '
            '{"selection_type":"statuses","statuses":["PRA_SELEKSI","INTERVIEW"]} atau '
            '{"selection_type":"applications","application_ids":[1,2,3]}.'
        ),
    )

    def validate(self, attrs):
        from .batch_announcement_recipients import (
            default_recipient_config,
            normalize_recipient_config,
            validate_recipient_config,
        )

        config = attrs.get("recipient_config")
        if config is None:
            attrs["recipient_config"] = default_recipient_config()
        else:
            ok, err = validate_recipient_config(config)
            if not ok:
                raise serializers.ValidationError({"recipient_config": err})
            attrs["recipient_config"] = normalize_recipient_config(config)
        return attrs


# ---------------------------------------------------------------------------
# InterviewCohort — sesi interview untuk lowongan
# ---------------------------------------------------------------------------


class InterviewCohortSerializer(serializers.ModelSerializer):
    """
    Read serializer for InterviewCohort.

    Stats are computed from `applications` related manager (status grouping)
    so a single endpoint hit is enough to render the cohort dashboard card.
    """

    job_title = serializers.SerializerMethodField(read_only=True)
    created_by_name = serializers.SerializerMethodField(read_only=True)
    applicant_count = serializers.SerializerMethodField(read_only=True)
    confirmed_interview_count = serializers.SerializerMethodField(read_only=True)
    interview_count = serializers.SerializerMethodField(read_only=True)
    cadangan_count = serializers.SerializerMethodField(read_only=True)
    diterima_count = serializers.SerializerMethodField(read_only=True)
    berangkat_count = serializers.SerializerMethodField(read_only=True)
    selesai_count = serializers.SerializerMethodField(read_only=True)
    ditolak_count = serializers.SerializerMethodField(read_only=True)
    pengumpulan_dokumen_confirmed_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = InterviewCohort
        fields = [
            "id",
            "job",
            "job_title",
            "name",
            "notes",
            "interview_date",
            "interview_location",
            "interview_notes",
            "is_active",
            "applicant_count",
            "interview_count",
            "cadangan_count",
            "diterima_count",
            "berangkat_count",
            "selesai_count",
            "ditolak_count",
            "confirmed_interview_count",
            "pengumpulan_dokumen_confirmed_count",
            "created_by",
            "created_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "job_title",
            "created_by",
            "created_by_name",
            "applicant_count",
            "interview_count",
            "cadangan_count",
            "diterima_count",
            "berangkat_count",
            "selesai_count",
            "ditolak_count",
            "confirmed_interview_count",
            "pengumpulan_dokumen_confirmed_count",
            "created_at",
            "updated_at",
        ]

    def get_job_title(self, obj) -> str:
        return obj.job.title if obj.job else ""

    def get_created_by_name(self, obj) -> str | None:
        if not obj.created_by:
            return None
        return obj.created_by.full_name or obj.created_by.email

    def get_applicant_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_applicant_count", None)
        if annotated is not None:
            return int(annotated)
        return int(getattr(obj, "applicant_count", 0))

    def get_confirmed_interview_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_confirmed_interview_count", None)
        if annotated is not None:
            return int(annotated)
        return int(getattr(obj, "confirmed_interview_count", 0))

    def _count_for(self, obj, status_value: str) -> int:
        annotated_field = {
            ApplicationStatus.INTERVIEW: "_annotated_interview_count",
            ApplicationStatus.CADANGAN: "_annotated_cadangan_count",
            ApplicationStatus.DITERIMA: "_annotated_diterima_count",
            ApplicationStatus.BERANGKAT: "_annotated_berangkat_count",
            ApplicationStatus.SELESAI: "_annotated_selesai_count",
            ApplicationStatus.DITOLAK: "_annotated_ditolak_count",
        }.get(status_value)
        if annotated_field:
            annotated = getattr(obj, annotated_field, None)
            if annotated is not None:
                return int(annotated)
        return obj.applications.filter(status=status_value).count()

    def get_interview_count(self, obj) -> int:
        return self._count_for(obj, ApplicationStatus.INTERVIEW)

    def get_cadangan_count(self, obj) -> int:
        return self._count_for(obj, ApplicationStatus.CADANGAN)

    def get_diterima_count(self, obj) -> int:
        return self._count_for(obj, ApplicationStatus.DITERIMA)

    def get_berangkat_count(self, obj) -> int:
        return self._count_for(obj, ApplicationStatus.BERANGKAT)

    def get_selesai_count(self, obj) -> int:
        return self._count_for(obj, ApplicationStatus.SELESAI)

    def get_ditolak_count(self, obj) -> int:
        return self._count_for(obj, ApplicationStatus.DITOLAK)

    def get_pengumpulan_dokumen_confirmed_count(self, obj) -> int:
        annotated = getattr(obj, "_annotated_pengumpulan_dokumen_confirmed_count", None)
        if annotated is not None:
            return int(annotated)
        applications = obj.applications.filter(status=ApplicationStatus.DITERIMA).only(
            "attendance_by_stage"
        )
        count = 0
        for app in applications:
            attendance_map = app.attendance_by_stage if isinstance(app.attendance_by_stage, dict) else {}
            if attendance_map.get(ApplicationStatus.DITERIMA):
                count += 1
        return count


class JobApplicationListSerializer(JobApplicationSerializer):
    """
    Lightweight list serializer for admin application tables.
    `status_history` stays empty here to avoid large payload and expensive
    relation prefetch on list endpoints.
    """


class InterviewCohortCreateSerializer(serializers.Serializer):
    """Input serializer for POST /api/interview-cohorts/."""

    job = serializers.PrimaryKeyRelatedField(
        queryset=LowonganKerja.objects.all(),
        help_text="ID lowongan yang menjadi induk sesi interview.",
    )
    name = serializers.CharField(
        max_length=120,
        help_text="Nama sesi, mis. 'Interview 5 Mei 2026 — Sesi Pagi'.",
    )
    notes = serializers.CharField(required=False, allow_blank=True)
    interview_date = serializers.DateTimeField(required=False, allow_null=True)
    interview_location = serializers.CharField(
        required=False, allow_blank=True, max_length=255,
    )
    interview_notes = serializers.CharField(required=False, allow_blank=True)


class InterviewCohortUpdateSerializer(serializers.ModelSerializer):
    """Input serializer for PATCH /api/interview-cohorts/{id}/."""

    class Meta:
        model = InterviewCohort
        fields = [
            "name", "notes",
            "interview_date", "interview_location", "interview_notes",
            "is_active",
        ]
        extra_kwargs = {
            "name": {"required": False},
            "notes": {"required": False, "allow_blank": True},
            "interview_date": {"required": False, "allow_null": True},
            "interview_location": {"required": False, "allow_blank": True},
            "interview_notes": {"required": False, "allow_blank": True},
            "is_active": {"required": False},
        }


class InterviewCohortScheduleSerializer(serializers.Serializer):
    """Input serializer for PATCH /api/interview-cohorts/{id}/schedule/."""

    interview_date = serializers.DateTimeField(
        required=False, allow_null=True,
        help_text="Tanggal & waktu interview.",
    )
    interview_location = serializers.CharField(
        required=False, allow_blank=True, max_length=255,
        help_text="Lokasi interview.",
    )
    interview_notes = serializers.CharField(
        required=False, allow_blank=True,
        help_text="Informasi tambahan untuk pelamar (dress code, dokumen, dll.).",
    )


class CohortBulkTransitionSerializer(serializers.Serializer):
    """Input serializer for POST /api/interview-cohorts/{id}/bulk-transition/."""

    status = serializers.ChoiceField(
        choices=[
            (ApplicationStatus.CADANGAN, ApplicationStatus.CADANGAN.label),
            (ApplicationStatus.DITERIMA, ApplicationStatus.DITERIMA.label),
            (ApplicationStatus.BERANGKAT, ApplicationStatus.BERANGKAT.label),
            (ApplicationStatus.SELESAI, ApplicationStatus.SELESAI.label),
            (ApplicationStatus.DITOLAK, ApplicationStatus.DITOLAK.label),
        ],
        help_text=(
            "Status tujuan. Cohort menangani transisi dari INTERVIEW ke "
            "CADANGAN / DITERIMA / BERANGKAT / SELESAI / DITOLAK."
        ),
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)
    placement_end_date = serializers.DateField(required=False, allow_null=True)


class MarkPraSeleksiPassedSerializer(serializers.Serializer):
    """Input for marking applicants as passed pra-seleksi (sub-status)."""

    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=False,
        help_text=(
            "Subset opsional (default: semua PRA_SELEKSI di batch yang belum ditandai). "
            "Maks. 500."
        ),
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_application_ids(self, value):
        if value is None:
            return value
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


class NotifyPraSeleksiPassedSerializer(serializers.Serializer):
    """Input for sending the "lulus pra-seleksi" notification."""

    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=False,
        help_text=(
            "Subset opsional (default: semua pelamar lulus pra-seleksi di batch "
            "yang belum dikirimi notifikasi). Maks. 500."
        ),
    )

    def validate_application_ids(self, value):
        if value is None:
            return value
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


class TransferPraSeleksiToInterviewSerializer(serializers.Serializer):
    """
    POST /api/batches/{id}/transfer-to-interview/
    Tutup lamaran pra-seleksi (TRANSFERRED) dan buka INTERVIEW di lowongan lain.
    """

    target_job = serializers.PrimaryKeyRelatedField(
        queryset=LowonganKerja.objects.all(),
        help_text="Lowongan tujuan (harus berbeda dari lowongan lamaran sumber).",
    )
    interview_cohort = serializers.PrimaryKeyRelatedField(
        queryset=InterviewCohort.objects.filter(is_active=True),
        help_text="Sesi interview pada lowongan tujuan.",
    )
    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=False,
        help_text="Subset pelamar PRA_SELEKSI di batch (default: tidak dipakai — wajib kirim IDs).",
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_application_ids(self, value):
        if value is None:
            return value
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


class BatchAdvanceToCohortSerializer(serializers.Serializer):
    """
    Input serializer for POST /api/batches/{id}/advance-to-interview/.
    Routes survivors of this batch into the chosen interview cohort.
    """

    interview_cohort = serializers.PrimaryKeyRelatedField(
        queryset=InterviewCohort.objects.filter(is_active=True),
        help_text="ID InterviewCohort tujuan (harus aktif & lowongan yang sama).",
    )
    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=False,
        help_text=(
            "Subset opsional: hanya pindahkan pelamar dengan ID ini "
            "(default: semua pelamar PRA_SELEKSI di batch). Maks. 500."
        ),
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_application_ids(self, value):
        if value is None:
            return value
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


class MoveApplicationsToBatchSerializer(serializers.Serializer):
    """Re-batch (still PRA_SELEKSI) — shift survivors to the next tahapan."""

    target_batch = serializers.PrimaryKeyRelatedField(
        queryset=LamaranBatch.objects.all(),
        help_text="ID batch tujuan (lowongan yang sama).",
    )
    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
        help_text="Daftar ID JobApplication yang dipindah. Maks. 500.",
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_application_ids(self, value):
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


class MoveApplicationsToCohortSerializer(serializers.Serializer):
    """Re-cohort (status >= INTERVIEW) — shift applicants between cohorts."""

    target_cohort = serializers.PrimaryKeyRelatedField(
        queryset=InterviewCohort.objects.all(),
        help_text="ID InterviewCohort tujuan (harus lowongan yang sama).",
    )
    application_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
        help_text="Daftar ID JobApplication yang dipindah. Maks. 500.",
    )
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_application_ids(self, value):
        deduped = list(dict.fromkeys(value))
        if len(deduped) > 500:
            raise serializers.ValidationError("Maksimal 500 lamaran per permintaan.")
        return deduped


# ---------------------------------------------------------------------------
# InterviewCohortAnnouncement
# ---------------------------------------------------------------------------


class InterviewCohortAnnouncementSerializer(serializers.ModelSerializer):
    """Read serializer for cohort announcements."""

    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = InterviewCohortAnnouncement
        fields = [
            "id",
            "cohort",
            "title",
            "body",
            "recipient_config",
            "created_by",
            "created_by_name",
            "created_at",
        ]
        read_only_fields = fields

    def get_created_by_name(self, obj) -> str | None:
        if obj.created_by:
            return obj.created_by.full_name or obj.created_by.email
        return None


class InterviewCohortAnnouncementCreateSerializer(serializers.Serializer):
    """Input serializer for POST /api/interview-cohorts/{id}/announcements/."""

    title = serializers.CharField(max_length=200)
    body = serializers.CharField()
    recipient_config = serializers.JSONField(required=False)

    def validate(self, attrs):
        from .batch_announcement_recipients import (
            default_recipient_config,
            normalize_recipient_config,
            validate_recipient_config,
        )

        config = attrs.get("recipient_config")
        if config is None:
            attrs["recipient_config"] = default_recipient_config()
        else:
            ok, err = validate_recipient_config(config)
            if not ok:
                raise serializers.ValidationError({"recipient_config": err})
            attrs["recipient_config"] = normalize_recipient_config(config)
        return attrs
