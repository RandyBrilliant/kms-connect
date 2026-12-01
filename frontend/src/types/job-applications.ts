/**
 * Job Applications types — matches backend main.JobApplicationSerializer.
 *
 * FSM (admin-only transitions):
 *   PRA_SELEKSI → INTERVIEW | DITOLAK
 *   INTERVIEW   → DITERIMA | CADANGAN | DITOLAK
 *   CADANGAN    → DITERIMA | DITOLAK
 *   DITERIMA    → BERANGKAT | DITOLAK
 *   BERANGKAT   → SELESAI
 *   DITOLAK / SELESAI = terminal
 *
 * Applicant actions:
 *   - PRA_SELEKSI: confirm attendance → pra_seleksi_confirmed_at
 *   - INTERVIEW:   confirm attendance → interview_confirmed_at
 */

export type ApplicationStatus =
  | "PRA_SELEKSI"
  | "INTERVIEW"
  | "CADANGAN"
  | "DITERIMA"
  | "DITOLAK"
  | "TRANSFERRED"
  | "BERANGKAT"
  | "SELESAI"

/** Statuses that block re-assignment to another job */
export const ACTIVE_APPLICATION_STATUSES: ApplicationStatus[] = [
  "PRA_SELEKSI",
  "INTERVIEW",
  "CADANGAN",
  "DITERIMA",
  "BERANGKAT",
]

export const TERMINAL_APPLICATION_STATUSES: ApplicationStatus[] = [
  "DITOLAK",
  "TRANSFERRED",
  "SELESAI",
]

export interface ApplicationStatusHistoryEntry {
  id: number
  from_status: string
  to_status: ApplicationStatus
  changed_by: number | null
  changed_by_name: string | null
  changed_at: string
  note: string
}

export interface JobApplication {
  id: number
  applicant: number
  /** CustomUser id for PATCH /api/applicants/:id/ (admin pelamar) */
  applicant_user?: number | null
  applicant_name: string
  applicant_email: string
  /** NIK from applicant profile — for admin search/display in batch tahapan tables */
  applicant_nik: string
  /** Staff rujukan display label (same logic as daftar pelamar) */
  referrer_display_name: string
  /** Referrer referral code when set */
  referrer_code: string
  job: number
  job_title: string
  company_name: string
  /** ID of the LamaranBatch (pra-seleksi tahapan) this application belongs to */
  batch: number | null
  batch_name: string | null
  /** tahap_order of the current batch (1, 2, 3, ...). null when no batch. */
  batch_tahap_order?: number | null
  /** Display label for current batch tahapan ("Pra-Seleksi 1: CV Screening"). */
  batch_tahap_label?: string | null
  /** ID of the InterviewCohort owning this app from INTERVIEW onwards */
  interview_cohort?: number | null
  interview_cohort_name?: string | null
  status: ApplicationStatus
  /**
   * Pra-seleksi schedule resolved from the application's batch.
   * Kept on this shape for backward compatibility with mobile clients.
   */
  pra_seleksi_date?: string | null
  pra_seleksi_location?: string
  pra_seleksi_notes?: string
  /**
   * Interview schedule resolved from the application's interview_cohort
   * (with fallback to the legacy batch.interview_* columns for old data).
   */
  interview_date?: string | null
  interview_location?: string
  interview_notes?: string
  pra_seleksi_confirmed_at: string | null
  /** Sub-status: admin marked passed pra-seleksi (still status PRA_SELEKSI until interview). */
  pra_seleksi_passed?: boolean | null
  pra_seleksi_passed_at?: string | null
  /** When admin sent the "lulus pra-seleksi" notification. Null = not yet announced (internal). */
  pra_seleksi_passed_notified_at?: string | null
  /** Set when closed as TRANSFERRED or opened from another lowongan. */
  transferred_from?: number | null
  transferred_to?: number | null
  transferred_at?: string | null
  transfer_note?: string
  interview_confirmed_at: string | null
  applied_at: string
  placement_end_date: string | null
  cooldown_eligible_date: string | null
  assigned_by: number | null
  assigned_by_name: string | null
  notes: string
  status_history: ApplicationStatusHistoryEntry[]
  attendance_by_stage?: Partial<Record<ApplicationStatus, boolean>>
  attendance_marked_at_by_stage?: Partial<Record<ApplicationStatus, string | null>>
  reached_stages?: ApplicationStatus[]
  document_collection_progress?: {
    items: Array<{
      code: string
      label: string
      done: boolean
      /** Whether the pelamar has explicitly confirmed this step */
      confirmed: boolean
      /** ISO-8601 timestamp when confirmed, or null */
      confirmed_at: string | null
    }>
    done_count: number
    total_count: number
    is_complete: boolean
  }
  pengumpulan_dokumen_complete?: boolean
  pengumpulan_dokumen_confirmed_at?: string | null
  pengumpulan_dokumen_ready_for_departure?: boolean
  pengumpulan_dokumen_pending_items?: Array<{ code: string; label: string }>
  pengumpulan_dokumen_pending_labels?: string[]
  /**
   * Per-step confirmation timestamps from pelamar for the 9 document-collection steps.
   * Keys are step codes (e.g. "MEDICAL", "BUAT_PASPOR").
   * Value is ISO-8601 timestamp when confirmed, or null if not yet confirmed.
   */
  diterima_step_confirmations?: Record<string, string | null>
  /**
   * The sub-step the applicant is currently at within the DITERIMA flow.
   * Admin advances this through bulk-advance-diterima-step.
   * Null/absent for applications not yet in DITERIMA.
   */
  diterima_current_step?: DocumentCollectionStepCode | null
  /** Resolved label for UI (when API sends it); otherwise derive from `diterima_current_step`. */
  diterima_sub_stage_label?: string | null
  /** ApplicantProfile admin fields (same job-application list payload when backend joins profile). */
  tgl_medical?: string | null
  hasil_medical?: string | null
  tgl_bayar_sml?: string | null
  tgl_fwcm_psikotes?: string | null
  tgl_bayar_psikotes?: string | null
  /** No. ID SISKO / ID pekerja (admin ApplicantProfile). */
  no_id_sisko?: string | null
  /** Paspor — dari profil pelamar + URL berkas dokumen tipe Paspor jika ada. */
  has_passport?: boolean | null
  passport_number?: string | null
  passport_issue_date?: string | null
  passport_expiry_date?: string | null
  passport_issue_place?: string | null
  passport_file_url?: string | null
  created_at: string
  updated_at: string
}

export type DocumentCollectionStepCode =
  | "MASUK_BERKAS_ASLI"
  | "MEDICAL"
  | "BUAT_ID_PEKERJA"
  | "BUAT_PASPOR"
  | "FWCMS"
  | "PSIKOLOGI_TEST"
  | "PAP_BP3MI"
  | "PDO_KILANG"
  | "PERSIAPAN_KEBERANGKATAN"

export const DOCUMENT_COLLECTION_STEP_LABELS: Record<DocumentCollectionStepCode, string> = {
  MASUK_BERKAS_ASLI: "Masuk Berkas Asli",
  MEDICAL: "Medical",
  BUAT_ID_PEKERJA: "Buat ID Pekerja",
  BUAT_PASPOR: "Buat Paspor",
  FWCMS: "FWCMS",
  PSIKOLOGI_TEST: "Psikologi Test",
  PAP_BP3MI: "PAP BP3MI",
  PDO_KILANG: "PDO Kilang",
  PERSIAPAN_KEBERANGKATAN: "Persiapan Keberangkatan",
}

/** Ordered list of the 9 DITERIMA sub-steps, first → last. */
export const DOCUMENT_COLLECTION_STEP_ORDER: DocumentCollectionStepCode[] = [
  "MASUK_BERKAS_ASLI",
  "MEDICAL",
  "BUAT_ID_PEKERJA",
  "BUAT_PASPOR",
  "FWCMS",
  "PSIKOLOGI_TEST",
  "PAP_BP3MI",
  "PDO_KILANG",
  "PERSIAPAN_KEBERANGKATAN",
]

export const DITERIMA_LAST_STEP: DocumentCollectionStepCode = "PERSIAPAN_KEBERANGKATAN"

export interface ApplicationsListParams {
  page?: number
  page_size?: number
  search?: string
  status?: ApplicationStatus | "ALL"
  /** Optional filter for DITERIMA document sub-steps (used by export/list tooling). */
  diterima_step?: DocumentCollectionStepCode
  /** Filter by profile hasil medical (FIT / UNFIT); backend matches ApplicantProfile.hasil_medical. */
  hasil_medical?: "FIT" | "UNFIT"
  job?: number
  applicant?: number
  batch?: number
  interview_cohort?: number
  /** Filter PRA_SELEKSI sub-status: true = diterima pra-seleksi, false = belum dinilai. */
  pra_seleksi_passed?: boolean
  ordering?: string
}

/** Batch detail tabs — includes virtual tab for passed pra-seleksi pool. */
export type BatchApplicantTab = ApplicationStatus | "PRA_SELEKSI_PASSED"

/** POST /api/applications/ — admin assigns an applicant to a job */
export interface AssignApplicationInput {
  job: number
  applicant: number
  note?: string
}

/** PATCH /api/applications/{id}/transition/ */
export interface TransitionApplicationInput {
  status: ApplicationStatus
  note?: string
  /** Only required when transitioning to SELESAI */
  placement_end_date?: string | null
  /** Required when transitioning to INTERVIEW (admin must pick a cohort). */
  interview_cohort?: number | null
}

export interface BulkTransitionApplicationsInput extends TransitionApplicationInput {
  application_ids: number[]
}

export interface BulkTransitionApplicationsResponse {
  updated_count: number
  failed_count: number
  updated_ids: number[]
  failed: Array<{ application_id: number; reason: string }>
}

export interface CompanyDashboardStats {
  total_jobs: number
  total_open_jobs: number
  total_applications: number
  total_applicants: number
  status_breakdown: Partial<Record<ApplicationStatus, number>>
  recent_applications: JobApplication[]
}

/** Human-readable label for each status */
export const APPLICATION_STATUS_LABELS: Record<ApplicationStatus, string> = {
  PRA_SELEKSI: "Pra-Seleksi",
  INTERVIEW: "Interview",
  CADANGAN: "Cadangan",
  DITERIMA: "Diterima",
  DITOLAK: "Ditolak",
  TRANSFERRED: "Dipindah ke Lowongan Lain",
  BERANGKAT: "Berangkat",
  SELESAI: "Selesai",
}

/** Badge variant mapping — follows the project's badge color convention */
export const APPLICATION_STATUS_VARIANTS: Record<
  ApplicationStatus,
  "default" | "secondary" | "destructive" | "outline"
> = {
  PRA_SELEKSI: "secondary",
  INTERVIEW: "secondary",
  CADANGAN: "outline",
  DITERIMA: "default",
  DITOLAK: "destructive",
  TRANSFERRED: "outline",
  BERANGKAT: "default",
  SELESAI: "outline",
}
