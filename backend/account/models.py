"""
Account models for the TKI recruitment platform.

- CustomUser: email-based auth with role (Master Admin, Admin, Staff, Company, Applicant).
- StaffProfile: extended profile for Staff users.
- ApplicantProfile: extended profile for Applicants (pelamar / TKI).
- CompanyProfile: extended profile for Company users (pihak perusahaan).
"""

import os
import uuid
from datetime import date

from django.db import models
from django.db.models import Q
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, RegexValidator
from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.text import get_valid_filename
from django_countries.fields import CountryField

from .managers import (
    ApplicantDocumentManager,
    ApplicantProfileManager,
    CustomUserManager,
)
from .document_specs import validate_document_file
from .encrypted_fields import EncryptedTextField
from .document_storage import private_document_storage
from .inbound_transport_stages import (
    INBOUND_TRANSPORT_STAGE_CHOICES,
    INBOUND_TRANSPORT_STAGE_CODE_MAX_LENGTH,
)


# ---------------------------------------------------------------------------
# Choices (single source of truth; max length must fit longest value)
# ---------------------------------------------------------------------------

class UserRole(models.TextChoices):
    """Peran pengguna untuk akses dan tipe profil."""

    MASTER_ADMIN = "MASTER_ADMIN", _("Admin Utama")
    ADMIN = "ADMIN", _("Admin")
    STAFF = "STAFF", _("Staf")
    COMPANY = "COMPANY", _("Perusahaan")
    APPLICANT = "APPLICANT", _("Pelamar")

# Longest choice value length for CharField max_length
USER_ROLE_MAX_LENGTH = 12


# Roles that use the admin web dashboard (master or restricted operator).
BACKOFFICE_ADMIN_ROLES = frozenset({UserRole.MASTER_ADMIN, UserRole.ADMIN})

# Admin or Staff (referral, reviewer FKs, operational actors).
ADMIN_OR_STAFF_ROLES = frozenset(
    {UserRole.MASTER_ADMIN, UserRole.ADMIN, UserRole.STAFF}
)


class Gender(models.TextChoices):
    """Jenis kelamin untuk profil pelamar (hanya Laki-laki / Perempuan)."""

    MALE = "M", _("Laki-laki")
    FEMALE = "F", _("Perempuan")


class ApplicantVerificationStatus(models.TextChoices):
    """
    Status verifikasi profil oleh admin.
    Profil baru default Dikirim; Diterima/Ditolak setelah verifikasi.
    """

    SUBMITTED = "SUBMITTED", _("Dikirim")
    ACCEPTED = "ACCEPTED", _("Diterima")
    REJECTED = "REJECTED", _("Ditolak")

APPLICANT_STATUS_MAX_LENGTH = 9


class DocumentReviewStatus(models.TextChoices):
    """Status review dokumen oleh admin/staff."""

    PENDING = "PENDING", _("Menunggu Review")
    APPROVED = "APPROVED", _("Diterima")
    REJECTED = "REJECTED", _("Ditolak")


DOCUMENT_REVIEW_STATUS_MAX_LENGTH = 8


# Choices for FORM PENDATAAN CALON PMI PRA SELEKSI (aligned with Google Form)
class DestinationCountry(models.TextChoices):
    """Negara tujuan penempatan (form: negara yang dituju)."""

    MALAYSIA = "MALAYSIA", _("Malaysia")


class Religion(models.TextChoices):
    """Agama (form: data lainnya)."""

    ISLAM = "ISLAM", _("Islam")
    KRISTEN = "KRISTEN", _("Kristen")
    KATHOLIK = "KATHOLIK", _("Katholik")
    HINDU = "HINDU", _("Hindu")
    BUDHA = "BUDHA", _("Budha")
    LAINNYA = "LAINNYA", _("Lainnya")


RELIGION_MAX_LENGTH = 8  # KATHOLIK


class EducationLevel(models.TextChoices):
    """Pendidikan terakhir (form: data lainnya)."""

    SMP = "SMP", _("SMP")
    SMA = "SMA", _("SMA")
    SMK = "SMK", _("SMK")
    MA = "MA", _("MA")
    D3 = "D3", _("D3")
    S1 = "S1", _("S1")


EDUCATION_LEVEL_MAX_LENGTH = 3


class WritingHand(models.TextChoices):
    """Tangan yang digunakan untuk menulis (form: anda menulis dengan tangan?)."""

    KANAN = "KANAN", _("Kanan")
    KIRI = "KIRI", _("Kiri")


WRITING_HAND_MAX_LENGTH = 5


class MaritalStatus(models.TextChoices):
    """Status perkawinan (form: data lainnya)."""

    BELUM_MENIKAH = "BELUM MENIKAH", _("Belum Menikah")
    MENIKAH = "MENIKAH", _("Menikah")
    CERAI_HIDUP = "CERAI HIDUP", _("Cerai Hidup")
    CERAI_MATI = "CERAI MATI", _("Cerai Mati")


MARITAL_STATUS_MAX_LENGTH = 14  # BELUM MENIKAH


HAS_PASSPORT_MAX_LENGTH = 5


class IndustryType(models.TextChoices):
    """Jenis industri perusahaan (form: pengalaman kerja)."""

    SEMICONDUCTOR = "SEMICONDUCTOR", _("Semiconductor")
    ELEKTRONIK = "ELEKTRONIK", _("Elektronik")
    PABRIK_LAIN = "PABRIK LAIN", _("Pabrik Lain")
    JASA = "JASA", _("Jasa")
    LAIN_LAIN = "LAIN LAIN", _("Lain Lain")
    BELUM_PERNAH_BEKERJA = "BELUM PERNAH BEKERJA", _("Belum Pernah Bekerja")


INDUSTRY_TYPE_MAX_LENGTH = 21  # BELUM PERNAH BEKERJA


class NextOfKinRelationship(models.TextChoices):
    """Hubungan ahli waris dengan pelamar."""

    SUAMI = "SUAMI", _("Suami")
    ISTRI = "ISTRI", _("Istri")
    AYAH = "AYAH", _("Ayah")
    IBU = "IBU", _("Ibu")
    KAKAK = "KAKAK", _("Kakak")
    ADIK = "ADIK", _("Adik")
    ANAK = "ANAK", _("Anak")
    PAMAN = "PAMAN", _("Paman")
    BIBI = "BIBI", _("Bibi")
    LAINNYA = "LAINNYA", _("Lainnya")


NEXT_OF_KIN_RELATIONSHIP_MAX_LENGTH = 7  # LAINNYA


class IndonesianBank(models.TextChoices):
    """
    Bank rekening PMI. Keep in sync with frontend ``INDONESIAN_BANKS`` and
    mobile ``kIndonesianBanks``.
    """

    BRI = "BRI", _("Bank Rakyat Indonesia (BRI)")
    BNI = "BNI", _("Bank Negara Indonesia (BNI)")
    MANDIRI = "MANDIRI", _("Bank Mandiri")
    BTN = "BTN", _("Bank Tabungan Negara (BTN)")
    BSI = "BSI", _("Bank Syariah Indonesia (BSI)")
    BCA = "BCA", _("Bank Central Asia (BCA)")
    CIMB_NIAGA = "CIMB_NIAGA", _("Bank CIMB Niaga")
    DANAMON = "DANAMON", _("Bank Danamon")
    PERMATA = "PERMATA", _("Bank Permata")
    PANIN = "PANIN", _("Panin Bank")
    MAYBANK = "MAYBANK", _("Maybank Indonesia")
    OCBC = "OCBC", _("Bank OCBC Indonesia (OCBC NISP)")
    SMBC = "SMBC", _("Bank SMBC Indonesia (d/h BTPN / Jenius)")
    MEGA = "MEGA", _("Bank Mega")
    SINARMAS = "SINARMAS", _("Bank Sinarmas")
    KB_BANK = "KB_BANK", _("KB Bank (d/h Bukopin)")
    MUAMALAT = "MUAMALAT", _("Bank Muamalat")
    BCA_SYARIAH = "BCA_SYARIAH", _("BCA Syariah")
    BANK_RAYA = "BANK_RAYA", _("Bank Raya")
    MAYAPADA = "MAYAPADA", _("Bank Mayapada")
    ARTHA_GRAHA = "ARTHA_GRAHA", _("Bank Artha Graha")
    MNC = "MNC", _("Bank MNC Internasional")
    SAMPOERNA = "SAMPOERNA", _("Bank Sahabat Sampoerna")
    UOB = "UOB", _("UOB Indonesia")
    HSBC = "HSBC", _("HSBC Indonesia")
    DBS = "DBS", _("DBS Indonesia")
    CCB = "CCB", _("China Construction Bank Indonesia")
    ICBC = "ICBC", _("ICBC Indonesia")
    JAGO = "JAGO", _("Bank Jago")
    SEABANK = "SEABANK", _("SeaBank Indonesia")
    BLU = "BLU", _("BCA Digital (blu)")
    NEO = "NEO", _("Bank Neo Commerce")
    ALLO = "ALLO", _("Allo Bank")
    SUMUT = "SUMUT", _("Bank Sumut")
    ACEH = "ACEH", _("Bank Aceh Syariah")
    NAGARI = "NAGARI", _("Bank Nagari")
    BRK_SYARIAH = "BRK_SYARIAH", _("BRK Syariah (Riau Kepri)")
    JAMBI = "JAMBI", _("Bank Jambi")
    SUMSEL_BABEL = "SUMSEL_BABEL", _("Bank Sumsel Babel")
    BENGKULU = "BENGKULU", _("Bank Bengkulu")
    LAMPUNG = "LAMPUNG", _("Bank Lampung")
    DKI = "DKI", _("Bank DKI")
    BJB = "BJB", _("Bank BJB")
    BANTEN = "BANTEN", _("Bank Banten")
    JATENG = "JATENG", _("Bank Jateng")
    BPD_DIY = "BPD_DIY", _("BPD DIY")
    JATIM = "JATIM", _("Bank Jatim")
    BPD_BALI = "BPD_BALI", _("Bank BPD Bali")
    NTB_SYARIAH = "NTB_SYARIAH", _("Bank NTB Syariah")
    NTT = "NTT", _("Bank NTT")
    KALBAR = "KALBAR", _("Bank Kalbar")
    KALTENG = "KALTENG", _("Bank Kalteng")
    KALSEL = "KALSEL", _("Bank Kalsel")
    KALTIMTARA = "KALTIMTARA", _("Bank Kaltimtara")
    SULSELBAR = "SULSELBAR", _("Bank Sulselbar")
    SULTENG = "SULTENG", _("Bank Sulteng")
    SULTRA = "SULTRA", _("Bank Sultra")
    SULUTGO = "SULUTGO", _("Bank SulutGo")
    MALUKU_MALUT = "MALUKU_MALUT", _("Bank Maluku Malut")
    PAPUA = "PAPUA", _("Bank Papua")



# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------

class CustomUser(AbstractUser):
    """
    Email-based user with a single role: Master Admin, Admin, Staff, Company, or Applicant.
    Username/first_name/last_name are unused; email is the sole identifier.
    """

    email = models.EmailField(
        _("alamat email"),
        unique=True,
        db_index=True,
        help_text=_("Digunakan untuk login dan notifikasi."),
    )
    full_name = models.CharField(
        _("nama lengkap"),
        max_length=255,
        blank=True,
        help_text=_("Nama lengkap pengguna (untuk Admin; peran lain dapat memakai profil)."),
    )
    role = models.CharField(
        _("peran"),
        max_length=USER_ROLE_MAX_LENGTH,
        choices=UserRole.choices,
        default=UserRole.APPLICANT,
        db_index=True,
        help_text=_("Menentukan akses dan profil (staf/pelamar/perusahaan) yang berlaku."),
    )
    email_verified = models.BooleanField(
        _("email terverifikasi"),
        default=False,
        db_index=True,
        help_text=_("Apakah alamat email sudah diverifikasi."),
    )
    email_verified_at = models.DateTimeField(
        _("email terverifikasi pada"),
        null=True,
        blank=True,
        help_text=_("Waktu email diverifikasi."),
    )
    google_id = models.CharField(
        _("Google ID"),
        max_length=255,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
        help_text=_("ID subjek Google OAuth untuk login sosial."),
    )
    apple_id = models.CharField(
        _("Apple ID"),
        max_length=255,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
        help_text=_("ID subjek Apple Sign-In untuk login sosial."),
    )
    referral_code = models.CharField(
        _("kode rujukan"),
        max_length=16,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
        help_text=_("Kode rujukan unik untuk Staff/Admin. Pelamar harus memasukkan kode ini saat registrasi."),
    )
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    username = None
    first_name = None
    last_name = None

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []  # email already in USERNAME_FIELD

    objects = CustomUserManager()

    class Meta:
        ordering = ["-is_active", "email"]
        verbose_name = _("pengguna")
        verbose_name_plural = _("daftar pengguna")
        indexes = [
            models.Index(fields=["role", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.email} ({self.get_role_display()})"
    
    def __repr__(self) -> str:
        return f"<CustomUser: {self.email} ({self.role})>"

    # ---- Role helpers (single role per user) ----

    @property
    def is_master_admin(self) -> bool:
        return self.role == UserRole.MASTER_ADMIN

    @property
    def is_restricted_admin(self) -> bool:
        """Operator admin (bukan Admin Utama)."""
        return self.role == UserRole.ADMIN

    @property
    def is_admin(self) -> bool:
        """True for Master Admin atau Admin (operator)."""
        return self.role in BACKOFFICE_ADMIN_ROLES

    @property
    def is_staff_role(self) -> bool:
        """True if user is Staff (not Django is_staff which is for admin site)."""
        return self.role == UserRole.STAFF

    @property
    def is_company(self) -> bool:
        return self.role == UserRole.COMPANY

    @property
    def is_applicant(self) -> bool:
        return self.role == UserRole.APPLICANT

    @property
    def is_backoffice(self) -> bool:
        """True for Admin (both), Master Admin, or Staff (dashboard / internal use)."""
        return self.role in (
            UserRole.MASTER_ADMIN,
            UserRole.ADMIN,
            UserRole.STAFF,
        )

    def has_applicant_profile(self) -> bool:
        return hasattr(self, "applicant_profile")

    def has_staff_profile(self) -> bool:
        return hasattr(self, "staff_profile")

    def generate_referral_code(self) -> str:
        """
        Generate a unique referral code for staff/admin users.
        Format: ROLE prefix (S for staff, A for admin) + 6 random uppercase alphanumeric chars.
        Example: S-ABC123, A-XYZ789
        """
        import random
        import string

        prefix = (
            "A"
            if self.role in (UserRole.MASTER_ADMIN, UserRole.ADMIN)
            else "S"
        )
        chars = string.ascii_uppercase + string.digits
        
        # Try up to 10 times to generate a unique code
        for _ in range(10):
            code_suffix = "".join(random.choices(chars, k=6))
            code = f"{prefix}-{code_suffix}"
            
            # Check if code is unique
            if not CustomUser.objects.filter(referral_code=code).exists():
                return code
        
        # Fallback: use timestamp-based code if random fails
        timestamp = int(timezone.now().timestamp() * 1000) % 1000000
        return f"{prefix}-{timestamp:06d}"

    def ensure_referral_code(self) -> str:
        """
        Ensure the user has a referral code. Generate one if missing.
        Only applicable for STAFF and ADMIN roles.
        Returns the referral code.
        """
        if self.role not in (UserRole.STAFF, UserRole.MASTER_ADMIN, UserRole.ADMIN):
            return ""
        
        if not self.referral_code:
            self.referral_code = self.generate_referral_code()
            self.save(update_fields=["referral_code"])
        
        return self.referral_code

    def has_company_profile(self) -> bool:
        return hasattr(self, "company_profile")


# ---------------------------------------------------------------------------
# Staff profile (Admin/Staff are often treated alike; profile for Staff)
# ---------------------------------------------------------------------------

class StaffProfile(models.Model):
    """Profil tambahan untuk pengguna Staf (peran operasional)."""

    user = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="staff_profile",
        limit_choices_to={"role": UserRole.STAFF},
        verbose_name=_("pengguna"),
    )
    contact_phone = models.CharField(
        _("telepon kontak"),
        max_length=50,
        blank=True,
        help_text=_("Nomor telepon kontak."),
    )
    nik = models.CharField(
        _("NIK staf"),
        max_length=16,
        blank=True,
        help_text=_("Nomor Induk Kependudukan staf (16 digit)."),
    )
    address = models.TextField(
        _("alamat"),
        blank=True,
        help_text=_("Alamat lengkap staf sesuai KTP."),
    )
    photo = models.ImageField(
        _("foto profil"),
        upload_to="account/staff/%Y/%m/",
        blank=True,
        null=True,
        help_text=_("Foto profil staf."),
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        verbose_name = _("profil staf")
        verbose_name_plural = _("daftar profil staf")
        indexes = [
            models.Index(fields=["user"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.full_name} ({self.user.email})"


# ---------------------------------------------------------------------------
# Applicant profile (Pelamar / CPMI) – aligned with FORM BIODATA PMI
# ---------------------------------------------------------------------------

class ApplicantProfile(models.Model):
    """
    Extended profile for Applicants (pelamar / CPMI) registering as TKI.
    Fields aligned with FORM BIODATA PMI; used for registration and job applications.
    """

    user = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="applicant_profile",
        limit_choices_to={"role": UserRole.APPLICANT},
        verbose_name=_("pengguna"),
    )
    referrer = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="referred_applicants",
        limit_choices_to={"role": UserRole.STAFF},
        verbose_name=_("perujuk"),
        help_text=_("Staf yang merujuk pelamar ini."),
    )
    registration_date = models.DateField(
        _("tanggal pendaftaran"),
        null=True,
        blank=True,
        help_text=_("Tanggal pendaftaran (hari ini saat mengisi form)."),
    )
    destination_country = models.CharField(
        _("negara yang dituju"),
        max_length=20,
        choices=DestinationCountry.choices,
        default=DestinationCountry.MALAYSIA,
        blank=True,
        help_text=_("Negara tujuan penempatan."),
    )
    # ---- I. Data CPMI ----
    birth_place = models.ForeignKey(
        "regions.Regency",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_birth_place",
        verbose_name=_("tempat lahir (legacy)"),
        help_text=_("Legacy FK — diganti oleh birth_place_text. Dikosongkan setelah migrasi."),
    )
    birth_place_text = models.CharField(
        _("tempat lahir"),
        max_length=200,
        blank=True,
        help_text=_("Tempat lahir (teks bebas, biasanya huruf kapital seperti di KTP)."),
    )
    birth_date = models.DateField(
        _("tanggal lahir"),
        null=True,
        blank=True,
    )
    address = models.TextField(
        _("alamat sesuai KTP"),
        blank=True,
        help_text=_("Alamat sesuai KTP (lengkap sampai Kota/Kabupaten)."),
    )
    postal_code = models.CharField(
        _("kode pos"),
        max_length=20,
        blank=True,
        help_text=_("Kode pos alamat sesuai KTP."),
    )
    province = models.ForeignKey(
        "regions.Province",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles",
        verbose_name=_("provinsi"),
        help_text=_("Provinsi sesuai KTP."),
    )
    district = models.ForeignKey(
        "regions.Regency",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_district",
        verbose_name=_("kota / kabupaten"),
        help_text=_("Kota atau Kabupaten sesuai KTP."),
    )
    village = models.ForeignKey(
        "regions.Village",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_address",
        verbose_name=_("kelurahan / desa (alamat KTP)"),
        help_text=_("Pilih kelurahan/desa untuk alamat KTP (provinsi, kabupaten, kecamatan terisi otomatis)."),
    )
    current_address = models.TextField(
        _("alamat tempat tinggal sekarang"),
        blank=True,
        help_text=_(
            "Alamat tempat tinggal saat ini untuk CV. Tidak disalin dari alamat KTP."
        ),
    )
    current_postal_code = models.CharField(
        _("kode pos tempat tinggal sekarang"),
        max_length=20,
        blank=True,
        help_text=_("Kode pos alamat tempat tinggal saat ini."),
    )
    current_province = models.ForeignKey(
        "regions.Province",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_current",
        verbose_name=_("provinsi (tempat tinggal sekarang)"),
        help_text=_("Provinsi alamat tempat tinggal saat ini."),
    )
    current_district = models.ForeignKey(
        "regions.Regency",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_current_district",
        verbose_name=_("kota / kabupaten (tempat tinggal sekarang)"),
        help_text=_("Kota atau Kabupaten alamat tempat tinggal saat ini."),
    )
    current_village = models.ForeignKey(
        "regions.Village",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_current_address",
        verbose_name=_("kelurahan / desa (tempat tinggal sekarang)"),
        help_text=_("Kelurahan/desa alamat tempat tinggal saat ini."),
    )
    contact_phone = models.CharField(
        _("no. HP / WA yang aktif"),
        max_length=50,
        blank=True,
        help_text=_("Nomor HP/WA yang aktif."),
    )
    # Email is on User; no duplicate here.
    sibling_count = models.PositiveSmallIntegerField(
        _("jumlah saudara"),
        null=True,
        blank=True,
        help_text=_("Jumlah saudara."),
    )
    birth_order = models.PositiveSmallIntegerField(
        _("anak ke"),
        null=True,
        blank=True,
        help_text=_("Anak ke- (urutan lahir dalam keluarga)."),
    )
    # ---- II. Data orangtua / keluarga (Ayah, Ibu, Suami/Istri terpisah) ----
    father_name = models.CharField(
        _("nama ayah"),
        max_length=255,
        blank=True,
        help_text=_("Nama ayah kandung."),
    )
    father_age = models.PositiveSmallIntegerField(
        _("umur ayah"),
        null=True,
        blank=True,
    )
    father_occupation = models.CharField(
        _("pekerjaan ayah"),
        max_length=255,
        blank=True,
    )
    father_phone = models.CharField(
        _("no. HP / WA ayah"),
        max_length=50,
        blank=True,
        help_text=_("Nomor HP/WA ayah yang aktif."),
    )
    father_almarhum = models.BooleanField(
        _("ayah almarhum"),
        default=False,
        help_text=_("Centang jika ayah kandung sudah meninggal."),
    )
    mother_name = models.CharField(
        _("nama ibu"),
        max_length=255,
        blank=True,
        help_text=_("Nama ibu kandung."),
    )
    mother_age = models.PositiveSmallIntegerField(
        _("umur ibu"),
        null=True,
        blank=True,
    )
    mother_occupation = models.CharField(
        _("pekerjaan ibu"),
        max_length=255,
        blank=True,
    )
    mother_phone = models.CharField(
        _("no. HP / WA ibu"),
        max_length=50,
        blank=True,
        help_text=_("Nomor HP/WA ibu yang aktif."),
    )
    mother_almarhum = models.BooleanField(
        _("ibu almarhumah"),
        default=False,
        help_text=_("Centang jika ibu kandung sudah meninggal (Almarhumah)."),
    )
    spouse_name = models.CharField(
        _("nama suami / istri"),
        max_length=255,
        blank=True,
        help_text=_("Nama suami atau istri (jika sudah menikah)."),
    )
    spouse_age = models.PositiveSmallIntegerField(
        _("umur suami / istri"),
        null=True,
        blank=True,
    )
    spouse_occupation = models.CharField(
        _("pekerjaan suami / istri"),
        max_length=255,
        blank=True,
    )
    spouse_almarhum = models.BooleanField(
        _("suami / istri almarhum"),
        default=False,
        help_text=_("Centang jika pasangan (suami/istri) sudah meninggal."),
    )
    family_address = models.TextField(
        _("alamat orangtua / keluarga"),
        blank=True,
        help_text=_("Alamat orangtua/keluarga (lengkap sampai Kota/Kabupaten)."),
    )
    family_postal_code = models.CharField(
        _("kode pos keluarga"),
        max_length=20,
        blank=True,
        help_text=_("Kode pos alamat orangtua/keluarga."),
    )
    family_province = models.ForeignKey(
        "regions.Province",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_family",
        verbose_name=_("provinsi (keluarga)"),
        help_text=_("Provinsi alamat keluarga."),
    )
    family_district = models.ForeignKey(
        "regions.Regency",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_family_district",
        verbose_name=_("kota / kabupaten (keluarga)"),
        help_text=_("Kota/Kabupaten alamat keluarga."),
    )
    family_village = models.ForeignKey(
        "regions.Village",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="applicant_profiles_family_address",
        verbose_name=_("kelurahan / desa (alamat keluarga)"),
        help_text=_("Pilih kelurahan/desa untuk alamat keluarga."),
    )
    # ---- Ahli waris (next of kin) ----
    heir_name = models.CharField(
        _("nama ahli waris"),
        max_length=255,
        blank=True,
        help_text=_("Nama lengkap ahli waris."),
    )
    heir_relationship = models.CharField(
        _("hubungan ahli waris"),
        max_length=NEXT_OF_KIN_RELATIONSHIP_MAX_LENGTH,
        choices=NextOfKinRelationship.choices,
        blank=True,
        help_text=_("Hubungan ahli waris dengan pelamar (mis. Suami, Istri, Ayah, Ibu)."),
    )
    heir_contact_phone = models.CharField(
        _("no. HP / WA ahli waris"),
        max_length=50,
        blank=True,
        help_text=_("Nomor HP atau WhatsApp ahli waris yang aktif."),
    )
    # ---- Pernyataan CPMI (form: pernyataan calon PMI) ----
    data_declaration_confirmed = models.BooleanField(
        _("pernyataan data benar"),
        default=False,
        help_text=_("Apakah data yang diisi benar dan dapat dipertanggungjawabkan (YA/TIDAK)."),
    )
    # ---- Identity & profile (data lainnya - form) ----
    nik = models.CharField(
        _("NIK"),
        max_length=16,
        unique=True,
        db_index=True,
        blank=False,
        help_text=_(
            "Nomor Induk Kependudukan (NIK). 16 digit, unik per pelamar. "
            "Wajib diisi saat pendaftaran (dari KTP atau input manual)."
        ),
    )
    gender = models.CharField(
        _("jenis kelamin"),
        max_length=1,
        choices=Gender.choices,
        blank=True,
    )
    religion = models.CharField(
        _("agama"),
        max_length=RELIGION_MAX_LENGTH,
        choices=Religion.choices,
        blank=True,
    )
    education_level = models.CharField(
        _("pendidikan terakhir"),
        max_length=EDUCATION_LEVEL_MAX_LENGTH,
        choices=EducationLevel.choices,
        blank=True,
    )
    education_school = models.CharField(
        _("nama sekolah"),
        max_length=255,
        blank=True,
        help_text=_("Nama sekolah atau institusi pendidikan terakhir."),
    )
    education_major = models.CharField(
        _("jurusan pendidikan"),
        max_length=255,
        blank=True,
    )
    height_cm = models.PositiveSmallIntegerField(
        _("tinggi badan (cm)"),
        null=True,
        blank=True,
        help_text=_("Tinggi badan dalam centimeter."),
    )
    weight_kg = models.PositiveSmallIntegerField(
        _("berat badan (kg)"),
        null=True,
        blank=True,
        help_text=_("Berat badan dalam kilogram."),
    )
    wears_glasses = models.BooleanField(
        _("memakai kacamata (mata minus)"),
        null=True,
        blank=True,
        help_text=_("Apakah memakai kacamata (YA/TIDAK)."),
    )
    writing_hand = models.CharField(
        _("menulis dengan tangan"),
        max_length=WRITING_HAND_MAX_LENGTH,
        choices=WritingHand.choices,
        blank=True,
    )
    marital_status = models.CharField(
        _("status perkawinan"),
        max_length=MARITAL_STATUS_MAX_LENGTH,
        choices=MaritalStatus.choices,
        blank=True,
    )
    # ---- Passport Information ----
    has_passport = models.BooleanField(
        _("memiliki paspor"),
        null=True,
        blank=True,
        help_text=_("Apakah memiliki paspor (YA/TIDAK)."),
    )
    passport_number = models.CharField(
        _("nomor paspor"),
        max_length=50,
        blank=True,
    )
    passport_issue_date = models.DateField(
        _("tanggal terbit paspor"),
        null=True,
        blank=True,
        help_text=_("Tanggal paspor diterbitkan."),
    )
    passport_expiry_date = models.DateField(
        _("tanggal berakhir masa berlaku paspor"),
        null=True,
        blank=True,
    )
    passport_issue_place = models.CharField(
        _("tempat terbit paspor"),
        max_length=100,
        blank=True,
        help_text=_("Kota/lokasi paspor diterbitkan (contoh: Jakarta)."),
    )
    family_card_number = models.CharField(
        _("nomor kartu keluarga"),
        max_length=50,
        blank=True,
        help_text=_("Nomor KK."),
    )
    diploma_number = models.CharField(
        _("nomor ijazah"),
        max_length=100,
        blank=True,
    )
    bpjs_number = models.CharField(
        _("nomor BPJS kesehatan / KIS"),
        max_length=50,
        blank=True,
    )
    register_number = models.CharField(
        _("nomor register pelamar"),
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
        help_text=_(
            "Nomor register unik pelamar (contoh: AP2026000001). "
            "Di-generate otomatis saat pertama kali disimpan."
        ),
    )
    shoe_size = models.CharField(
        _("ukuran sepatu"),
        max_length=20,
        blank=True,
    )
    shirt_size = models.CharField(
        _("ukuran baju"),
        max_length=20,
        blank=True,
        help_text=_("Contoh: S, M, L, XL, XXL."),
    )
    notes = models.TextField(
        _("keterangan"),
        blank=True,
        help_text=_("Catatan tambahan (III. Keterangan)."),
    )
    # ---- Admin-only process & finance fields (not editable by applicant) ----
    tgl_medical = models.DateField(
        _("tanggal medical"),
        null=True,
        blank=True,
        help_text=_("Tanggal pemeriksaan medical."),
    )
    hasil_medical = models.CharField(
        _("hasil medical"),
        max_length=255,
        blank=True,
        help_text=_("Ringkasan hasil medical (FIT/UNFIT atau catatan singkat)."),
    )
    tgl_bayar_sml = models.DateField(
        _("tanggal bayar SML"),
        null=True,
        blank=True,
        help_text=_("Tanggal pembayaran ke SML."),
    )
    tgl_fwcm_psikotes = models.DateField(
        _("tanggal FWCMS & psikotes"),
        null=True,
        blank=True,
        help_text=_("Tanggal FWCMS dan psikotes dilakukan."),
    )
    tgl_bayar_psikotes = models.DateField(
        _("tanggal bayar psikotes"),
        null=True,
        blank=True,
        help_text=_("Tanggal pembayaran biaya psikotes."),
    )
    tgl_bayar_bpjs_pra = models.DateField(
        _("tanggal bayar BPJS pra"),
        null=True,
        blank=True,
        help_text=_("Tanggal pembayaran BPJS pra penempatan."),
    )
    tgl_bayar_bpjs_purna = models.DateField(
        _("tanggal bayar BPJS purna"),
        null=True,
        blank=True,
        help_text=_("Tanggal pembayaran BPJS purna."),
    )
    no_id_sisko = models.CharField(
        _("nomor ID SISKO"),
        max_length=100,
        blank=True,
        help_text=_("Nomor ID SISKO pelamar."),
    )
    # ---- Data SISKOP (akun SISKOP2MI yang dibuat pelamar; diisi setelah lulus interview) ----
    siskop_username = models.CharField(
        _("username SISKOP"),
        max_length=150,
        blank=True,
    )
    siskop_password = EncryptedTextField(
        _("password SISKOP"),
        blank=True,
        default="",
        validators=[MaxLengthValidator(128)],
        help_text=_(
            "Disimpan terenkripsi; staf perlu membacanya kembali sehingga tidak di-hash."
        ),
    )
    disnaker = models.CharField(
        _("disnaker"),
        max_length=255,
        blank=True,
        help_text=_("Informasi Disnaker terkait pelamar (jika ada)."),
    )
    no_sip = models.CharField(
        _("nomor SIP"),
        max_length=100,
        blank=True,
        help_text=_("Nomor SIP."),
    )
    no_jo = models.CharField(
        _("nomor JO"),
        max_length=100,
        blank=True,
        help_text=_("Nomor JO."),
    )
    biaya_ready_paspor = models.DecimalField(
        _("biaya ready paspor"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Biaya yang dikeluarkan untuk ready paspor (dalam Rupiah)."),
    )
    pengembalian_biaya = models.DecimalField(
        _("pengembalian biaya"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_("Jumlah biaya yang dikembalikan (dalam Rupiah)."),
    )
    tgl_pengembalian = models.DateField(
        _("tanggal pengembalian biaya"),
        null=True,
        blank=True,
        help_text=_("Tanggal pengembalian biaya dilakukan."),
    )
    # ---- Data Rekening PMI (diisi pelamar / admin; juga tujuan pengembalian biaya) ----
    bank = models.CharField(
        _("bank"),
        max_length=100,
        choices=IndonesianBank.choices,
        blank=True,
        help_text=_("Kode bank rekening PMI (lihat IndonesianBank)."),
    )
    bank_account_holder = models.CharField(
        _("nama penerima (pemilik rekening)"),
        max_length=150,
        blank=True,
    )
    no_rek = models.CharField(
        _("nomor rekening"),
        max_length=100,
        blank=True,
        validators=[
            RegexValidator(
                r"^\d+$",
                _("Nomor rekening harus berisi angka saja."),
                code="no_rek_not_numeric",
            )
        ],
        help_text=_("Nomor rekening PMI (angka saja)."),
    )
    tanggal_pengembalian = models.DateField(
        _("tanggal pengembalian (transfer)"),
        null=True,
        blank=True,
        help_text=_("Tanggal pengembalian dana ditransfer."),
    )
    tgl_kirim_bio_ke_mly = models.DateField(
        _("tanggal kirim biodata ke Malaysia"),
        null=True,
        blank=True,
        help_text=_("Tanggal biodata dikirim ke Malaysia."),
    )
    tgl_calling_visa = models.DateField(
        _("tanggal calling visa"),
        null=True,
        blank=True,
        help_text=_("Tanggal calling visa diterbitkan."),
    )
    no_calling_visa = models.CharField(
        _("nomor calling visa"),
        max_length=100,
        blank=True,
        help_text=_("Nomor calling visa."),
    )
    # ---- Verifikasi / seleksi (admin memverifikasi data; status ditampilkan ke pelamar) ----
    verification_status = models.CharField(
        _("status verifikasi"),
        max_length=APPLICANT_STATUS_MAX_LENGTH,
        choices=ApplicantVerificationStatus.choices,
        default=ApplicantVerificationStatus.SUBMITTED,
        db_index=True,
        help_text=_("Dikirim: menunggu admin. Diterima/Ditolak: setelah verifikasi."),
    )
    submitted_at = models.DateTimeField(
        _("dikirim pada"),
        null=True,
        blank=True,
        default=timezone.now,
        db_index=True,
        help_text=_("Waktu pelamar mengirim untuk verifikasi (status → Dikirim)."),
    )
    verified_at = models.DateTimeField(
        _("diverifikasi pada"),
        null=True,
        blank=True,
        db_index=True,
        help_text=_("Waktu admin menetapkan status Diterima atau Ditolak."),
    )
    verified_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_applicants",
        limit_choices_to={
            "role__in": [UserRole.STAFF, UserRole.MASTER_ADMIN, UserRole.ADMIN]
        },
        verbose_name=_("diverifikasi oleh"),
        help_text=_("Admin atau Staf yang memverifikasi pelamar ini."),
    )
    verification_notes = models.TextField(
        _("catatan verifikasi"),
        blank=True,
        help_text=_("Catatan internal atau alasan penolakan yang ditampilkan ke pelamar."),
    )
    score = models.FloatField(
        _("skor kesiapan"),
        null=True,
        blank=True,
        db_index=True,
        help_text=_(
            "Skor kesiapan pelamar (0-100) berdasarkan kelengkapan biodata dan dokumen."
        ),
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)
    
    objects = ApplicantProfileManager()

    class Meta:
        verbose_name = _("profil pelamar")
        verbose_name_plural = _("daftar profil pelamar")
        indexes = [
            # FK fields (user, referrer) automatically create indexes, but keep explicit ones for clarity
            # Single field indexes (verification_status has db_index=True, but composite indexes need it)
            models.Index(fields=["created_at"]),
            # Composite indexes for common query patterns
            models.Index(fields=["verification_status", "submitted_at"]),
            models.Index(fields=["verification_status", "created_at"]),
            models.Index(fields=["referrer", "verification_status"]),
            models.Index(fields=["province", "verification_status"]),
            models.Index(fields=["district", "verification_status"]),
            # Frontend filter indexes
            models.Index(fields=["religion", "verification_status"]),
            models.Index(fields=["education_level", "verification_status"]),
            models.Index(fields=["marital_status", "verification_status"]),
            # Time-based queries
            models.Index(fields=["submitted_at", "verification_status"]),
            models.Index(fields=["verified_at", "verification_status"]),
            # Admin review queries
            models.Index(fields=["verification_status", "verified_by", "verified_at"]),
            # Referral tracking
            models.Index(fields=["referrer", "created_at"]),
        ]
        constraints = [
            # Ensure passport expiry is after issue date
            models.CheckConstraint(
                condition=Q(passport_expiry_date__isnull=True)
                | Q(passport_issue_date__isnull=True)
                | Q(passport_expiry_date__gt=models.F("passport_issue_date")),
                name="passport_expiry_after_issue",
            ),
            models.CheckConstraint(
                condition=Q(submitted_at__isnull=False),
                name="applicant_profile_submitted_at_required",
            ),
            # Ensure verified_at is set when status is ACCEPTED or REJECTED
            models.CheckConstraint(
                condition=~Q(verification_status__in=["ACCEPTED", "REJECTED"])
                | Q(verified_at__isnull=False),
                name="verified_at_required_for_final_status",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user.full_name} ({self.user.email})"
    
    def __repr__(self) -> str:
        return f"<ApplicantProfile: {self.user.full_name} (NIK: {self.nik}, Status: {self.verification_status})>"

    def clean(self) -> None:
        super().clean()
        # Referrer validation
        if self.referrer_id and self.referrer_id == self.user_id:
            raise ValidationError(
                {"referrer": _("Pelamar tidak dapat menjadi perujuk diri sendiri.")}
            )
        if self.referrer_id and self.referrer.role != UserRole.STAFF:
            raise ValidationError(
                {"referrer": _("Perujuk harus pengguna Staf.")}
            )
        
        # Verification validation
        if self.verification_status in (
            ApplicantVerificationStatus.ACCEPTED,
            ApplicantVerificationStatus.REJECTED,
        ) and not self.verified_by_id:
            raise ValidationError(
                {
                    "verified_by": _(
                        "Diverifikasi oleh harus diisi ketika status Diterima atau Ditolak."
                    )
                }
            )
        
        # Passport validation
        # Some production records can end up in an inconsistent state:
        # `has_passport=True` but all passport detail fields are blank.
        # In that case, we treat it as `has_passport=False` so unrelated
        # biodata updates don't fail validation.
        passport_details_present = any(
            [
                bool((self.passport_number or "").strip()),
                self.passport_issue_date is not None,
                self.passport_expiry_date is not None,
                bool((self.passport_issue_place or "").strip()),
            ]
        )
        if self.has_passport is True and not passport_details_present:
            self.has_passport = False

        if self.has_passport and not self.passport_number:
            raise ValidationError(
                {"passport_number": _("Nomor paspor wajib diisi jika memiliki paspor.")}
            )
        
        if self.passport_expiry_date and self.passport_issue_date:
            if self.passport_expiry_date <= self.passport_issue_date:
                raise ValidationError(
                    {"passport_expiry_date": _("Tanggal kadaluarsa harus setelah tanggal terbit.")}
                )
        
        # Birth date validation
        if self.birth_date and self.birth_date > date.today():
            raise ValidationError(
                {"birth_date": _("Tanggal lahir tidak boleh di masa depan.")}
            )
        
        # Age validation for TKI (typically must be 18-45 years old)
        if self.birth_date:
            age = self.age
            if age and (age < 18 or age > 45):
                raise ValidationError(
                    {"birth_date": _("Usia pelamar harus antara 18-45 tahun.")}
                )

    def get_referrer_display(self) -> str:
        """Return referrer email, or '-' when no referrer is set."""
        if self.referrer_id:
            return self.referrer.email
        return "-"

    get_referrer_display.short_description = _("Perujuk")

    def get_ktp_prefill_from_ocr(self) -> dict | None:
        """
        Return biodata pre-fill from KTP OCR if applicant has uploaded KTP
        and OCR has been run. Used by mobile app to pre-fill registration form.
        Returns None if no KTP document or no ocr_data.
        """
        try:
            ktp_doc = self.documents.select_related("document_type").get(
                document_type__code="ktp"
            )
        except ApplicantDocument.DoesNotExist:
            return None
        return ktp_doc.get_biodata_prefill()

    # ---- Verification status helpers (for display and API) ----
    @property
    def is_submitted(self) -> bool:
        return self.verification_status == ApplicantVerificationStatus.SUBMITTED

    @property
    def is_accepted(self) -> bool:
        return self.verification_status == ApplicantVerificationStatus.ACCEPTED

    @property
    def is_rejected(self) -> bool:
        return self.verification_status == ApplicantVerificationStatus.REJECTED

    @property
    def is_pending_verification(self) -> bool:
        """True when waiting for admin to verify (submitted)."""
        return self.verification_status == ApplicantVerificationStatus.SUBMITTED

    def get_verification_status_display_short(self) -> str:
        """Short label for mobile/API: e.g. 'Draf', 'Dikirim', 'Diterima', 'Ditolak'."""
        return self.get_verification_status_display()
    
    # ---- Helper methods for workflow ----
    
    def submit_for_verification(self):
        """
        Re-submit profile for admin verification after rejection, or no-op if already queued.
        """
        if self.verification_status == ApplicantVerificationStatus.ACCEPTED:
            raise ValidationError(_("Profil yang sudah diterima tidak dapat dikirim ulang."))
        if self.verification_status == ApplicantVerificationStatus.SUBMITTED:
            if not self.submitted_at:
                self.submitted_at = timezone.now()
                self.save(update_fields=["submitted_at"])
            return
        if self.verification_status != ApplicantVerificationStatus.REJECTED:
            raise ValidationError(_("Status profil tidak mendukung pengiriman ulang."))

        required_fields = {
            "full_name": self.user.full_name,
            "nik": self.nik,
            "birth_date": self.birth_date,
            "address": self.address,
        }
        missing = [name for name, value in required_fields.items() if not value]
        if missing:
            raise ValidationError(
                _("Field wajib belum diisi: %(fields)s")
                % {"fields": ", ".join(missing)}
            )

        self.verification_status = ApplicantVerificationStatus.SUBMITTED
        self.submitted_at = timezone.now()
        self.save(update_fields=["verification_status", "submitted_at"])
    
    def approve(self, verified_by, notes=''):
        """
        Approve this applicant profile.
        
        Args:
            verified_by: CustomUser (admin/staff) who approved
            notes: Optional approval notes
            
        Raises:
            ValidationError: If profile is not in SUBMITTED status
        """
        if self.verification_status != ApplicantVerificationStatus.SUBMITTED:
            raise ValidationError(
                _("Hanya pelamar dengan status Dikirim yang dapat disetujui.")
            )
        self.verification_status = ApplicantVerificationStatus.ACCEPTED
        self.verified_by = verified_by
        self.verified_at = timezone.now()
        self.verification_notes = notes
        # Ensure submitted_at is set (should be, but set it if missing)
        if not self.submitted_at:
            self.submitted_at = timezone.now()
        self.save(update_fields=[
            'verification_status', 'verified_by',
            'verified_at', 'verification_notes', 'submitted_at'
        ])
    
    def reject(self, verified_by, notes):
        """
        Reject this applicant profile.
        
        Args:
            verified_by: CustomUser (admin/staff) who rejected
            notes: Required rejection reason
            
        Raises:
            ValidationError: If notes is empty or profile is not in SUBMITTED status
        """
        if not notes:
            raise ValidationError(_("Catatan penolakan harus diisi."))
        if self.verification_status != ApplicantVerificationStatus.SUBMITTED:
            raise ValidationError(
                _("Hanya pelamar dengan status Dikirim yang dapat ditolak.")
            )
        
        self.verification_status = ApplicantVerificationStatus.REJECTED
        self.verified_by = verified_by
        self.verified_at = timezone.now()
        self.verification_notes = notes
        # Ensure submitted_at is set (should be, but set it if missing)
        if not self.submitted_at:
            self.submitted_at = timezone.now()
        self.save(update_fields=[
            'verification_status', 'verified_by',
            'verified_at', 'verification_notes', 'submitted_at'
        ])
    
    # ---- Property methods for common calculations ----
    
    @property
    def age(self):
        """Calculate age from birth_date."""
        if not self.birth_date:
            return None
        today = date.today()
        return today.year - self.birth_date.year - (
            (today.month, today.day) < (self.birth_date.month, self.birth_date.day)
        )
    
    @property
    def days_since_submission(self):
        """Days since profile was submitted for review."""
        if not self.submitted_at:
            return None
        return (timezone.now() - self.submitted_at).days
    
    @property
    def is_passport_expired(self):
        """Check if passport is expired."""
        if not self.passport_expiry_date:
            return False
        return self.passport_expiry_date < date.today()
    
    @property
    def document_approval_rate(self):
        """Percentage of approved documents (cached for 5 minutes)."""
        cache_key = f"applicant_{self.id}_doc_approval_rate"
        cached_rate = cache.get(cache_key)
        if cached_rate is not None:
            return cached_rate
        
        total = self.documents.count()
        if total == 0:
            return 0.0
        approved = self.documents.filter(
            review_status=DocumentReviewStatus.APPROVED
        ).count()
        rate = (approved / total) * 100
        
        # Cache for 5 minutes
        cache.set(cache_key, rate, 300)
        return rate

    @property
    def score_breakdown(self) -> dict:
        """
        Structured, read-only explanation of the readiness score for this applicant.

        This is used by the admin/frontend to quickly see which biodata fields and
        required documents are still missing. It is intentionally *not* stored in
        the database; instead it is computed on demand so we don't keep stale
        cache-like data after the applicant is accepted.

        For accepted applicants, an empty dict is returned so no "pending issues"
        are shown.
        """
        # Once accepted, we no longer surface missing-data hints.
        if self.is_accepted:
            return {}

        try:
            from .services.scoring import explain_readiness_score
        except Exception:
            return {}

        try:
            return explain_readiness_score(self) or {}
        except Exception:
            return {}

    @property
    def jlh_uang_transport(self):
        """
        Total inbound transport (Rp) from per–sub-tahapan rows; not stored in DB.
        """
        from decimal import Decimal

        if not getattr(self, "pk", None):
            return None

        total = Decimal("0")
        any_amount = False
        for row in self.inbound_transport_stage_costs.all():
            if row.amount is not None:
                total += row.amount
                any_amount = True
        return total if any_amount else None

    @property
    def has_complete_documents(self):
        """Check if all required documents are uploaded and approved (cached)."""
        cache_key = f"applicant_{self.id}_complete_docs"
        cached_result = cache.get(cache_key)
        if cached_result is not None:
            return cached_result
        
        required_docs = DocumentType.objects.filter(is_required=True)
        for doc_type in required_docs:
            if not self.documents.filter(
                document_type=doc_type,
                review_status=DocumentReviewStatus.APPROVED
            ).exists():
                cache.set(cache_key, False, 300)
                return False
        
        cache.set(cache_key, True, 300)
        return True
    
    def clear_document_cache(self):
        """Clear cached document-related data."""
        cache.delete(f"applicant_{self.id}_doc_approval_rate")
        cache.delete(f"applicant_{self.id}_complete_docs")
    
    def save(self, *args, **kwargs):
        """
        Override save to auto-populate province/district from village and
        keep readiness score in sync with current data.
        """
        from .services.scoring import calculate_readiness_score

        # Auto-populate province/district from village if not set
        if self.village_id and not self.province_id:
            try:
                self.province = self.village.district.regency.province
            except Exception:
                pass
        if self.village_id and not self.district_id:
            try:
                self.district = self.village.district.regency
            except Exception:
                pass
        
        # Auto-populate family_province/district from family_village if not set
        if self.family_village_id and not self.family_province_id:
            try:
                self.family_province = self.family_village.district.regency.province
            except Exception:
                pass
        if self.family_village_id and not self.family_district_id:
            try:
                self.family_district = self.family_village.district.regency
            except Exception:
                pass

        if self.current_village_id and not self.current_province_id:
            try:
                self.current_province = self.current_village.district.regency.province
            except Exception:
                pass
        if self.current_village_id and not self.current_district_id:
            try:
                self.current_district = self.current_village.district.regency
            except Exception:
                pass

        # Disnaker: default from kabupaten/kota alamat KTP when still blank (uppercase).
        if not (self.disnaker or "").strip():
            try:
                from account.services.disnaker_default import ktp_kabupaten_kota_upper

                auto_disnaker = ktp_kabupaten_kota_upper(self)
                if auto_disnaker:
                    self.disnaker = auto_disnaker
            except Exception:
                pass

        # Keep score in sync; never let scoring failure block saving.
        try:
            self.score = calculate_readiness_score(self)
        except Exception:
            # If anything goes wrong, preserve existing score.
            pass

        super().save(*args, **kwargs)

        # Auto-generate register_number after first save (requires pk).
        # Uses a direct queryset update to avoid re-triggering save() recursion.
        if not self.register_number and self.pk:
            year = timezone.now().year
            generated = f"AP{year}{self.pk:06d}"
            ApplicantProfile.objects.filter(pk=self.pk).update(register_number=generated)
            self.register_number = generated


class ApplicantInboundTransportStageCost(models.Model):
    """
    Biaya transportasi inbound per tahap yang memiliki pengembalian transport
    (subset sub-tahapan Diterima; tanpa Masuk Berkas Asli).

    Tanggal proses per tahap diambil dari ``JobApplication.diterima_step_confirmations``
    (bukan disimpan di sini).
    """

    profile = models.ForeignKey(
        ApplicantProfile,
        on_delete=models.CASCADE,
        related_name="inbound_transport_stage_costs",
        verbose_name=_("profil pelamar"),
    )
    stage_code = models.CharField(
        _("kode sub-tahapan"),
        max_length=max(30, int(INBOUND_TRANSPORT_STAGE_CODE_MAX_LENGTH)),
        choices=INBOUND_TRANSPORT_STAGE_CHOICES,
        db_index=True,
    )
    amount = models.DecimalField(
        _("jumlah (Rp)"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    keterangan = models.CharField(
        _("keterangan"),
        max_length=500,
        blank=True,
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        verbose_name = _("biaya transport inbound per tahap")
        verbose_name_plural = _("biaya transport inbound per tahap")
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "stage_code"],
                name="uniq_applicant_inbound_transport_stage",
            ),
        ]
        indexes = [
            models.Index(fields=["profile", "stage_code"]),
        ]

    def __str__(self) -> str:
        return f"{self.profile_id} {self.stage_code}"


# ---------------------------------------------------------------------------
# Pengalaman kerja (per pelamar, terstruktur)
# ---------------------------------------------------------------------------

class WorkExperience(models.Model):
    """
    Satu entri pengalaman kerja per pelamar. Mendukung banyak entri,
    data terstruktur (perusahaan, jabatan, periode), dan urutan tampilan.
    Aligned with FORM PENDATAAN CALON PMI: negara, jenis industri, bagian/bidang.
    """

    applicant_profile = models.ForeignKey(
        ApplicantProfile,
        on_delete=models.CASCADE,
        related_name="work_experiences",
        verbose_name=_("profil pelamar"),
    )
    company_name = models.CharField(
        _("nama perusahaan / pemberi kerja"),
        max_length=255,
        help_text=_("Nama perusahaan atau pemberi kerja (form: contoh PT. MAJU JAYA - MEDAN)."),
    )
    location = models.CharField(
        _("kota / lokasi perusahaan"),
        max_length=255,
        blank=True,
        help_text=_("Kota atau lokasi perusahaan (form: nama perusahaan dan kotanya)."),
    )
    country = CountryField(
        _("negara tempat bekerja"),
        blank=True,
        help_text=_("Negara tempat bekerja (ISO 3166-1 alpha-2, e.g. ID, MY)."),
    )
    industry_type = models.CharField(
        _("jenis industri perusahaan"),
        max_length=INDUSTRY_TYPE_MAX_LENGTH,
        choices=IndustryType.choices,
        blank=True,
        help_text=_("Semiconductor, Elektronik, Pabrik Lain, Jasa, Lain Lain, Belum Pernah Bekerja."),
    )
    position = models.CharField(
        _("jabatan / posisi"),
        max_length=255,
        blank=True,
        help_text=_("Jabatan (contoh: Operator, Leader, Supervisor)."),
    )
    department = models.CharField(
        _("bagian / bidang pekerjaan"),
        max_length=255,
        blank=True,
        help_text=_("Bagi pekerja kilang/pabrik: QC, SMT, Moulding, Packing, dll."),
    )
    start_date = models.DateField(
        _("tanggal mulai"),
        null=True,
        blank=True,
        help_text=_("Tanggal mulai bekerja."),
    )
    end_date = models.DateField(
        _("tanggal selesai"),
        null=True,
        blank=True,
        help_text=_("Tanggal selesai. Kosongkan jika masih bekerja."),
    )
    still_employed = models.BooleanField(
        _("masih bekerja"),
        default=False,
        help_text=_("Centang jika masih bekerja di sini."),
    )
    description = models.TextField(
        _("keterangan"),
        blank=True,
        help_text=_("Deskripsi singkat tugas atau pencapaian."),
    )
    sort_order = models.PositiveSmallIntegerField(
        _("urutan"),
        default=0,
        help_text=_("Urutan tampilan (angka lebih kecil tampil lebih dulu)."),
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        ordering = ["applicant_profile", "sort_order", "-end_date", "-start_date"]
        verbose_name = _("pengalaman kerja")
        verbose_name_plural = _("daftar pengalaman kerja")
        indexes = [
            models.Index(fields=["applicant_profile"]),
            models.Index(fields=["applicant_profile", "sort_order"]),
            models.Index(fields=["country"]),  # For filtering by work country
        ]

    def clean(self) -> None:
        """Validate that end_date >= start_date when both are provided."""
        super().clean()
        if self.start_date and self.end_date and not self.still_employed:
            if self.end_date < self.start_date:
                raise ValidationError(
                    {
                        "end_date": _(
                            "Tanggal selesai harus lebih besar atau sama dengan tanggal mulai."
                        )
                    }
                )

    def __str__(self) -> str:
        return f"{self.company_name} – {self.position or '-'} ({self.applicant_profile.user.full_name})"
    
    def __repr__(self) -> str:
        return f"<WorkExperience: {self.company_name} - {self.position or 'N/A'} ({self.applicant_profile.user.full_name})>"


# ---------------------------------------------------------------------------
# Document types and applicant document uploads (12 types per requirement)
# ---------------------------------------------------------------------------

class DocumentType(models.Model):
    """
    Tipe dokumen untuk persyaratan TKI (KTP, Ijazah, KK, dll.).
    Digunakan untuk unggah wajib dan validasi per pelamar.

    phase:
      INITIAL       – dokumen yang diunggah saat pendaftaran awal
                      (KTP, Ijazah, Kartu Keluarga, Kartu BPJS Kesehatan, Paspor)
      POST_INTERVIEW – dokumen yang diunggah setelah lulus interview
                      (Surat Izin Keluarga, Surat Kes. Pemberi Izin, KTP Orangtua/Wali,
                       Surat Kesehatan, Surat Ket. Status Perkawinan,
                       Buku Nikah, Perjanjian Penempatan)
    """

    PHASE_INITIAL = "INITIAL"
    PHASE_POST_INTERVIEW = "POST_INTERVIEW"
    PHASE_CHOICES = [
        (PHASE_INITIAL, "Awal (saat pendaftaran)"),
        (PHASE_POST_INTERVIEW, "Setelah Lulus Interview"),
    ]

    code = models.SlugField(
        _("kode"),
        max_length=50,
        unique=True,
        help_text=_("Kode unik (mis. ktp, ijasah, kk)."),
    )
    name = models.CharField(
        _("nama"),
        max_length=255,
        help_text=_("Nama tampilan (mis. KTP, Ijasah)."),
    )
    is_required = models.BooleanField(
        _("wajib"),
        default=True,
        help_text=_("Apakah dokumen ini wajib untuk pendaftaran/penempatan."),
    )
    sort_order = models.PositiveSmallIntegerField(
        _("urutan"),
        default=0,
        help_text=_("Urutan di daftar (angka lebih kecil tampil lebih dulu)."),
    )
    description = models.CharField(
        _("deskripsi"),
        max_length=500,
        blank=True,
        help_text=_("Petunjuk opsional (mis. Paspor bagi yang sudah ada)."),
    )
    phase = models.CharField(
        _("fase unggah"),
        max_length=20,
        choices=PHASE_CHOICES,
        default=PHASE_INITIAL,
        db_index=True,
        help_text=_(
            "Kapan dokumen ini diunggah: INITIAL = saat daftar, "
            "POST_INTERVIEW = setelah lulus interview."
        ),
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "code"]
        verbose_name = _("tipe dokumen")
        verbose_name_plural = _("daftar tipe dokumen")
        indexes = [
            models.Index(fields=["code"]),
            models.Index(fields=["is_required", "sort_order"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"
    
    def __repr__(self) -> str:
        return f"<DocumentType: {self.code} - {self.name} (Required: {self.is_required})>"
    
    @classmethod
    def get_all_cached(cls, timeout=3600):
        """Get all document types from cache (1 hour default)."""
        cache_key = 'document_types_all'
        doc_types = cache.get(cache_key)
        if doc_types is None:
            doc_types = list(cls.objects.all())
            cache.set(cache_key, doc_types, timeout)
        return doc_types
    
    @classmethod
    def get_required_cached(cls, timeout=3600):
        """Get only required document types from cache."""
        cache_key = 'document_types_required'
        doc_types = cache.get(cache_key)
        if doc_types is None:
            doc_types = list(cls.objects.filter(is_required=True))
            cache.set(cache_key, doc_types, timeout)
        return doc_types
    
    def save(self, *args, **kwargs):
        """Invalidate cache when document types change."""
        super().save(*args, **kwargs)
        cache.delete('document_types_all')
        cache.delete('document_types_required')
        cache.delete('document_types_public_list')
    
    def delete(self, *args, **kwargs):
        """Invalidate cache when document types are deleted."""
        super().delete(*args, **kwargs)
        cache.delete('document_types_all')
        cache.delete('document_types_required')
        cache.delete('document_types_public_list')


def applicant_document_upload_to(instance, filename: str) -> str:
    """
    account/documents/<applicant_profile_id>/<doc_type_code>/<32-hex>.<ext>

    Folder id and document type come from the database. The filename is opaque
    so the applicant's name and NIK do not appear in storage keys, CDN logs,
    browser history, or Referer headers. Downloads rebuild a human name from
    the database. A new uuid on every upload so a replacement is not served
    from a stale browser cache.
    """
    profile = instance.applicant_profile
    doc_type_code = instance.document_type.code
    safe_original = get_valid_filename(filename) or "document"
    _, ext = os.path.splitext(safe_original)
    ext = (ext or "").lower()
    return f"account/documents/{profile.id}/{doc_type_code}/{uuid.uuid4().hex}{ext}"


# ---------------------------------------------------------------------------
# OCR extraction keys (for KTP) – used to pre-fill biodata on mobile registration
# ---------------------------------------------------------------------------
# Expected keys in ApplicantDocument.ocr_data when document_type.code == "ktp":
#   nik, name, birth_place, birth_date, address, gender (optional)
# Mobile app and backend OCR service should use these keys for consistency.
KTP_OCR_KEYS = ("nik", "name", "birth_place", "birth_date")


class ApplicantDocument(models.Model):
    """
    One uploaded document per applicant per document type (e.g. one KTP file per applicant).
    Re-uploading replaces the file.
    OCR: ocr_text = raw full text; ocr_data = structured fields for pre-filling biodata
    (e.g. KTP: nik, name, birth_place, birth_date, address) so mobile registration can auto-fill.
    """

    applicant_profile = models.ForeignKey(
        ApplicantProfile,
        on_delete=models.CASCADE,
        related_name="documents",
        verbose_name=_("profil pelamar"),
    )
    document_type = models.ForeignKey(
        DocumentType,
        on_delete=models.PROTECT,
        related_name="applicant_documents",
        verbose_name=_("tipe dokumen"),
    )
    file = models.FileField(
        _("berkas"),
        upload_to=applicant_document_upload_to,
        max_length=255,
        # Private storage: these are KTP, passports, and medical records, and
        # they are served only through the authenticated file/ endpoint.
        storage=private_document_storage,
        help_text=_("Berkas dokumen yang diunggah."),
    )
    uploaded_at = models.DateTimeField(_("diunggah pada"), auto_now_add=True)
    ocr_text = models.TextField(
        _("teks OCR"),
        blank=True,
        help_text=_("Teks penuh dari OCR (mis. Google Vision)."),
    )
    ocr_data = models.JSONField(
        _("data hasil OCR"),
        default=dict,
        blank=True,
        help_text=_(
            "Data terstruktur dari OCR untuk mengisi biodata. "
            "Untuk KTP: nik, nama, tempat_lahir, tanggal_lahir, alamat, jenis_kelamin."
        ),
    )
    ocr_processed_at = models.DateTimeField(
        _("diproses OCR pada"),
        null=True,
        blank=True,
        help_text=_("Waktu ekstraksi OCR terakhir dijalankan untuk dokumen ini."),
    )
    # ---- Review/Verification (admin review per dokumen) ----
    review_status = models.CharField(
        _("status review"),
        max_length=DOCUMENT_REVIEW_STATUS_MAX_LENGTH,
        choices=DocumentReviewStatus.choices,
        default=DocumentReviewStatus.PENDING,
        db_index=True,
        help_text=_("Status review dokumen oleh admin/staff."),
    )
    reviewed_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_documents",
        limit_choices_to={
            "role__in": [UserRole.STAFF, UserRole.MASTER_ADMIN, UserRole.ADMIN]
        },
        verbose_name=_("direview oleh"),
        help_text=_("Admin atau Staff yang mereview dokumen ini."),
    )
    reviewed_at = models.DateTimeField(
        _("direview pada"),
        null=True,
        blank=True,
        help_text=_("Waktu dokumen direview (APPROVED atau REJECTED)."),
    )
    review_notes = models.TextField(
        _("catatan review"),
        blank=True,
        help_text=_("Catatan admin/staff terkait review dokumen (mis. alasan ditolak, catatan khusus)."),
    )
    
    objects = ApplicantDocumentManager()

    class Meta:
        verbose_name = _("dokumen pelamar")
        verbose_name_plural = _("daftar dokumen pelamar")
        constraints = [
            models.UniqueConstraint(
                fields=["applicant_profile", "document_type"],
                name="account_applicantdocument_unique_profile_doctype",
            ),
        ]
        indexes = [
            models.Index(fields=["applicant_profile", "document_type"]),
            models.Index(fields=["uploaded_at"]),
            models.Index(fields=["review_status"]),
            models.Index(fields=["applicant_profile", "review_status"]),
            models.Index(fields=["review_status", "uploaded_at"]),
            models.Index(fields=["document_type", "review_status"]),
        ]

    def __str__(self) -> str:
        return f"{self.applicant_profile.user.full_name} – {self.document_type.name}"
    
    def __repr__(self) -> str:
        doc_type = self.document_type.code if self.document_type_id else 'unknown'
        nik = self.applicant_profile.nik if self.applicant_profile_id else 'N/A'
        return f"<ApplicantDocument: {doc_type} for NIK {nik}>"

    def clean(self):
        super().clean()
        if self.file and self.document_type_id:
            validate_document_file(self.file, self.document_type.code)

    def save(self, *args, **kwargs):
        if self.pk:
            try:
                old = ApplicantDocument.objects.get(pk=self.pk)
                if old.file and old.file != self.file and self.file:
                    old.file.delete(save=False)
                # Invalidate cache if review status changed
                if old.review_status != self.review_status and self.applicant_profile_id:
                    self.applicant_profile.clear_document_cache()
            except ApplicantDocument.DoesNotExist:
                pass

        super().save(*args, **kwargs)

        # After saving, recompute applicant profile score based on updated documents.
        if self.applicant_profile_id:
            from .services.scoring import recalculate_and_persist_score

            recalculate_and_persist_score(self.applicant_profile)

    def delete(self, *args, **kwargs):
        if self.file:
            self.file.delete(save=False)
        profile = self.applicant_profile if self.applicant_profile_id else None
        super().delete(*args, **kwargs)

        # Recompute score after document removal.
        if profile is not None:
            from .services.scoring import recalculate_and_persist_score

            recalculate_and_persist_score(profile)

    def get_biodata_prefill(self) -> dict | None:
        """
        Return a dict suitable for pre-filling ApplicantProfile biodata from OCR.
        Used by mobile app after KTP upload: check KTP has NIK, name, etc. and fill form.
        Returns None if this document is not KTP or ocr_data is empty.
        Keys match ApplicantProfile / FORM BIODATA PMI: full_name, nik, birth_place,
        birth_date, address, gender.
        """
        if self.document_type_id is None or self.document_type.code != "ktp":
            return None
        if not self.ocr_data:
            return None
        data = self.ocr_data
        raw_place = (data.get("birth_place") or "").strip()
        return {
            "full_name": data.get("name") or data.get("full_name") or "",
            "nik": data.get("nik") or "",
            "birth_place_text": raw_place.upper() if raw_place else "",
            "birth_date": data.get("birth_date") or "",
            "address": data.get("address") or "",
            "gender": (data.get("gender") or "").upper()[:1] or "",
        }


def supporting_document_upload_to(instance, filename: str) -> str:
    """
    account/documents/<applicant_profile_id>/pendukung/<32-hex>.<pdf|jpg|png>

    Same opaque naming as applicant_document_upload_to: no name, NIK or label
    in the storage key. The label lives in the database only.
    """
    profile = instance.applicant_profile
    safe_original = get_valid_filename(filename) or "document.pdf"
    _, ext = os.path.splitext(safe_original)
    ext = (ext or ".pdf").lower()
    if ext == ".jpeg":
        ext = ".jpg"
    return f"account/documents/{profile.id}/pendukung/{uuid.uuid4().hex}{ext}"


class ApplicantSupportingDocument(models.Model):
    """
    Dokumen pendukung: internal files (PDF, JPG, PNG) admins attach to a pelamar.

    Admin-only. Unlike ApplicantDocument there is no document type and no
    one-per-type limit. Each file has a free-text label, so the set can differ
    per pelamar (e.g. 3 documents for one placement, 2 for another). These
    files are never exposed to the applicant, the mobile app, or companies,
    and they do not count toward the applicant's score.
    """

    applicant_profile = models.ForeignKey(
        ApplicantProfile,
        on_delete=models.CASCADE,
        related_name="supporting_documents",
        verbose_name=_("profil pelamar"),
    )
    label = models.CharField(_("label"), max_length=150)
    file = models.FileField(
        _("berkas"),
        upload_to=supporting_document_upload_to,
        max_length=255,
        storage=private_document_storage,
    )
    original_filename = models.CharField(
        _("nama berkas asli"), max_length=255, blank=True
    )
    file_size = models.PositiveIntegerField(_("ukuran berkas (byte)"), default=0)
    uploaded_by = models.ForeignKey(
        "account.CustomUser",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_supporting_documents",
        verbose_name=_("diunggah oleh"),
    )
    created_at = models.DateTimeField(_("diunggah pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        verbose_name = _("dokumen pendukung")
        verbose_name_plural = _("dokumen pendukung")
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.label} ({self.applicant_profile_id})"

    def delete(self, *args, **kwargs):
        if self.file:
            self.file.delete(save=False)
        return super().delete(*args, **kwargs)


# ---------------------------------------------------------------------------
# Company profile (Pihak perusahaan)
# ---------------------------------------------------------------------------

class CompanyProfile(models.Model):
    """
    Profil tambahan untuk pengguna Perusahaan. Menghubungkan pengguna peran COMPANY
    dengan data perusahaan. Model companies.Company dapat ditambah nanti dan dihubungkan
    lewat FK jika diperlukan untuk lowongan/lamaran.
    """

    user = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="company_profile",
        limit_choices_to={"role": UserRole.COMPANY},
        verbose_name=_("pengguna"),
    )
    company_name = models.CharField(
        _("nama perusahaan"),
        max_length=255,
        help_text=_("Nama perusahaan terdaftar."),
    )
    contact_person_name = models.CharField(
        _("nama contact person"),
        max_length=255,
        blank=True,
        help_text=_("Nama lengkap orang yang dapat dihubungi di perusahaan."),
    )
    contact_person_position = models.CharField(
        _("jabatan contact person"),
        max_length=255,
        blank=True,
        help_text=_("Jabatan atau posisi contact person di perusahaan."),
    )
    contact_phone = models.CharField(
        _("no. HP / WA contact person"),
        max_length=50,
        blank=True,
        help_text=_("Nomor HP atau WhatsApp contact person yang aktif."),
    )
    address = models.TextField(
        _("alamat"),
        blank=True,
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        verbose_name = _("profil perusahaan")
        verbose_name_plural = _("daftar profil perusahaan")
        indexes = [
            models.Index(fields=["user"]),
            models.Index(fields=["company_name"]),
        ]

    def __str__(self) -> str:
        return f"{self.company_name} ({self.user.email})"
    
    def __repr__(self) -> str:
        return f"<CompanyProfile: {self.company_name} ({self.user.email})>"


# ---------------------------------------------------------------------------
# Notifications (Broadcast & Individual)
# ---------------------------------------------------------------------------

class NotificationType(models.TextChoices):
    """Types of notifications."""
    INFO = "INFO", _("Informasi")
    SUCCESS = "SUCCESS", _("Sukses")
    WARNING = "WARNING", _("Peringatan")
    ERROR = "ERROR", _("Error")
    BROADCAST = "BROADCAST", _("Broadcast")


class NotificationPriority(models.TextChoices):
    """Priority levels for notifications."""
    LOW = "LOW", _("Rendah")
    NORMAL = "NORMAL", _("Normal")
    HIGH = "HIGH", _("Tinggi")
    URGENT = "URGENT", _("Mendesak")


class Broadcast(models.Model):
    """
    Admin-created broadcast notification.
    Stores the broadcast configuration and metadata.
    """
    title = models.CharField(
        _("judul"),
        max_length=255,
        help_text=_("Judul notifikasi yang akan ditampilkan."),
    )
    message = models.TextField(
        _("pesan"),
        help_text=_("Isi pesan notifikasi."),
    )
    notification_type = models.CharField(
        _("tipe"),
        max_length=20,
        choices=NotificationType.choices,
        default=NotificationType.INFO,
        db_index=True,
    )
    priority = models.CharField(
        _("prioritas"),
        max_length=10,
        choices=NotificationPriority.choices,
        default=NotificationPriority.NORMAL,
        db_index=True,
    )
    
    # Recipient selection configuration (JSON field for flexibility)
    recipient_config = models.JSONField(
        _("konfigurasi penerima"),
        default=dict,
        help_text=_("Konfigurasi untuk memilih penerima: roles, filters, user_ids, etc."),
    )
    
    # Delivery options
    send_email = models.BooleanField(
        _("kirim email"),
        default=False,
        help_text=_("Kirim notifikasi via email juga."),
    )
    send_in_app = models.BooleanField(
        _("kirim in-app"),
        default=True,
        help_text=_("Tampilkan notifikasi di aplikasi."),
    )
    send_push = models.BooleanField(
        _("kirim push notification"),
        default=True,
        help_text=_("Kirim notifikasi push ke perangkat (web/mobile)."),
    )
    
    # Metadata
    created_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="broadcasts_created",
        limit_choices_to={
            "role__in": [UserRole.MASTER_ADMIN, UserRole.ADMIN, UserRole.STAFF]
        },
        verbose_name=_("dibuat oleh"),
    )
    scheduled_at = models.DateTimeField(
        _("dijadwalkan pada"),
        null=True,
        blank=True,
        help_text=_("Jadwalkan pengiriman untuk waktu tertentu (null = kirim sekarang)."),
    )
    sent_at = models.DateTimeField(
        _("dikirim pada"),
        null=True,
        blank=True,
        help_text=_("Waktu ketika broadcast dikirim."),
    )
    total_recipients = models.PositiveIntegerField(
        _("total penerima"),
        default=0,
        help_text=_("Jumlah total penerima yang menerima notifikasi ini."),
    )
    
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        verbose_name = _("broadcast")
        verbose_name_plural = _("broadcasts")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["created_by", "created_at"]),
            models.Index(fields=["scheduled_at", "sent_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.total_recipients} penerima)"

    def clean(self):
        """Validate that at least one delivery method is selected."""
        if not self.send_email and not self.send_in_app and not self.send_push:
            raise ValidationError(_("Pilih minimal satu metode pengiriman (email, in-app, atau push)."))


class Notification(models.Model):
    """
    Individual notification sent to a user.
    Links to Broadcast if it's part of a broadcast, or standalone.
    """
    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name=_("pengguna"),
        db_index=True,
    )
    broadcast = models.ForeignKey(
        Broadcast,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
        verbose_name=_("broadcast"),
        help_text=_("Broadcast yang menghasilkan notifikasi ini (null jika standalone)."),
    )
    
    title = models.CharField(
        _("judul"),
        max_length=255,
    )
    message = models.TextField(
        _("pesan"),
    )
    notification_type = models.CharField(
        _("tipe"),
        max_length=20,
        choices=NotificationType.choices,
        default=NotificationType.INFO,
        db_index=True,
    )
    priority = models.CharField(
        _("prioritas"),
        max_length=10,
        choices=NotificationPriority.choices,
        default=NotificationPriority.NORMAL,
        db_index=True,
    )
    
    # Link/action (optional)
    action_url = models.URLField(
        _("URL aksi"),
        blank=True,
        null=True,
        help_text=_("URL untuk link/aksi di notifikasi (opsional)."),
    )
    action_label = models.CharField(
        _("label aksi"),
        max_length=100,
        blank=True,
        help_text=_("Label untuk tombol aksi (opsional)."),
    )
    
    # Read status
    is_read = models.BooleanField(
        _("sudah dibaca"),
        default=False,
        db_index=True,
    )
    read_at = models.DateTimeField(
        _("dibaca pada"),
        null=True,
        blank=True,
    )
    
    # Email delivery status
    email_sent = models.BooleanField(
        _("email terkirim"),
        default=False,
    )
    email_sent_at = models.DateTimeField(
        _("email terkirim pada"),
        null=True,
        blank=True,
    )
    
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("notifikasi")
        verbose_name_plural = _("notifikasi")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_read", "created_at"]),
            models.Index(fields=["user", "created_at"]),
            models.Index(fields=["broadcast", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} → {self.user.email}"

    def mark_as_read(self):
        """Mark notification as read."""
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at"])


class DeviceToken(models.Model):
    """
    FCM device token for push notifications.
    Stores tokens for web and mobile clients.
    """
    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="device_tokens",
        verbose_name=_("pengguna"),
        db_index=True,
    )
    token = models.CharField(
        _("FCM token"),
        max_length=255,
        unique=True,
        help_text=_("Firebase Cloud Messaging token."),
    )
    device_type = models.CharField(
        _("tipe perangkat"),
        max_length=20,
        choices=[
            ("web", "Web"),
            ("android", "Android"),
            ("ios", "iOS"),
        ],
        default="web",
        db_index=True,
    )
    is_active = models.BooleanField(
        _("aktif"),
        default=True,
        db_index=True,
        help_text=_("Token masih valid dan dapat menerima notifikasi."),
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True, db_index=True)
    last_used_at = models.DateTimeField(_("terakhir digunakan"), auto_now=True)

    class Meta:
        verbose_name = _("device token")
        verbose_name_plural = _("device tokens")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_active"]),
            models.Index(fields=["token"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} - {self.device_type} - {self.token[:20]}..."


# ---------------------------------------------------------------------------
# Email Verification Code (6-digit OTP)
# ---------------------------------------------------------------------------
# Notification Preferences (per-user opt-in/out)
# ---------------------------------------------------------------------------

class NotificationPreference(models.Model):
    """
    Per-user notification delivery preferences.
    Auto-created (via signal) when a user is created.
    All defaults are ON for transactional events; marketing flags default OFF.
    """

    user = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="notification_preference",
        verbose_name=_("pengguna"),
    )

    # ---- In-app preferences ----
    inapp_enabled = models.BooleanField(
        _("notifikasi in-app"),
        default=True,
        help_text=_("Tampilkan notifikasi di dalam aplikasi."),
    )

    # ---- Email preferences ----
    email_account_updates = models.BooleanField(
        _("email perubahan akun"),
        default=False,
        help_text=_("Email untuk perubahan kata sandi, keamanan akun."),
    )
    email_profile_updates = models.BooleanField(
        _("email status verifikasi profil"),
        default=False,
        help_text=_("Email saat profil diterima atau ditolak oleh admin."),
    )
    email_application_updates = models.BooleanField(
        _("email status lamaran"),
        default=False,
        help_text=_("Email saat status lamaran kerja berubah (Interview, Diterima, dll.)."),
    )
    email_job_deadline_reminder = models.BooleanField(
        _("email pengingat deadline"),
        default=False,
        help_text=_("Email pengingat 3 hari sebelum deadline lowongan yang relevan."),
    )
    email_batch_departure_reminder = models.BooleanField(
        _("email pengingat keberangkatan"),
        default=False,
        help_text=_("Email pengingat 7 hari dan 1 hari sebelum keberangkatan batch."),
    )
    email_job_alerts = models.BooleanField(
        _("email lowongan baru"),
        default=False,
        help_text=_("Email saat ada lowongan baru yang dipublikasikan (opt-in)."),
    )

    # ---- Push preferences ----
    push_enabled = models.BooleanField(
        _("push notification"),
        default=True,
        help_text=_("Izinkan push notification ke perangkat."),
    )
    push_chat_messages = models.BooleanField(
        _("push pesan chat"),
        default=True,
        help_text=_("Push notification untuk pesan chat baru."),
    )
    push_application_updates = models.BooleanField(
        _("push status lamaran"),
        default=True,
        help_text=_("Push notification saat status lamaran berubah."),
    )

    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    updated_at = models.DateTimeField(_("diperbarui pada"), auto_now=True)

    class Meta:
        verbose_name = _("preferensi notifikasi")
        verbose_name_plural = _("preferensi notifikasi")

    def __str__(self) -> str:
        return f"Preferensi notifikasi – {self.user.email}"

    @classmethod
    def get_or_create_for_user(cls, user: "CustomUser") -> "NotificationPreference":
        """Get or create notification preferences for a user."""
        pref, _ = cls.objects.get_or_create(user=user)
        return pref


# ---------------------------------------------------------------------------

class EmailVerificationCode(models.Model):
    """
    6-digit verification code for email verification.
    Replaces the old link-based verification for mobile-friendly UX.
    Codes expire after a configurable number of minutes.
    """

    user = models.ForeignKey(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="verification_codes",
        verbose_name=_("pengguna"),
        db_index=True,
    )
    code = models.CharField(
        _("kode verifikasi"),
        max_length=6,
        db_index=True,
        help_text=_("6-digit kode verifikasi email."),
    )
    created_at = models.DateTimeField(_("dibuat pada"), auto_now_add=True)
    expires_at = models.DateTimeField(
        _("kedaluwarsa pada"),
        db_index=True,
        help_text=_("Waktu kedaluwarsa kode."),
    )
    is_used = models.BooleanField(
        _("sudah digunakan"),
        default=False,
        help_text=_("Kode sudah diverifikasi."),
    )
    attempts = models.PositiveSmallIntegerField(
        _("percobaan"),
        default=0,
        help_text=_("Jumlah percobaan verifikasi gagal."),
    )

    MAX_ATTEMPTS = 5
    CODE_EXPIRY_MINUTES = 10

    class Meta:
        verbose_name = _("kode verifikasi email")
        verbose_name_plural = _("kode verifikasi email")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_used"]),
            models.Index(fields=["code", "is_used"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} - {self.code} ({'used' if self.is_used else 'active'})"

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def is_valid(self) -> bool:
        return not self.is_used and not self.is_expired and self.attempts < self.MAX_ATTEMPTS

    @classmethod
    def generate_code(cls) -> str:
        """Generate a secure random 6-digit code."""
        import secrets
        return f"{secrets.randbelow(1000000):06d}"

    @classmethod
    def create_for_user(cls, user):
        """
        Create a new verification code for a user.
        Invalidates any existing unused codes for this user.
        """
        from datetime import timedelta

        # Invalidate existing unused codes
        cls.objects.filter(user=user, is_used=False).update(is_used=True)

        code = cls.generate_code()
        expires_at = timezone.now() + timedelta(minutes=cls.CODE_EXPIRY_MINUTES)

        return cls.objects.create(
            user=user,
            code=code,
            expires_at=expires_at,
        )

    @classmethod
    def verify_code(cls, email: str, code: str):
        """
        Verify a code for the given email.
        Returns the user if valid, None otherwise.
        Also increments attempt count on failure.
        """
        try:
            verification = cls.objects.select_related("user").get(
                user__email__iexact=email,
                code=code,
                is_used=False,
            )
        except cls.DoesNotExist:
            # Increment attempts on all active codes for this email
            cls.objects.filter(
                user__email__iexact=email,
                is_used=False,
            ).update(attempts=models.F("attempts") + 1)
            return None

        if not verification.is_valid:
            return None

        # Mark as used and verify the user's email
        verification.is_used = True
        verification.save(update_fields=["is_used"])

        user = verification.user
        if not user.email_verified:
            user.email_verified = True
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified", "email_verified_at"])

        return user


# ---------------------------------------------------------------------------
# Account Deletion Requests
# ---------------------------------------------------------------------------

class AccountDeletionRequest(models.Model):
    """
    Permintaan penghapusan akun yang diajukan oleh pengguna.
    Admin harus menyetujui sebelum akun benar-benar dihapus.
    """

    class DeletionStatus(models.TextChoices):
        PENDING = "PENDING", _("Menunggu Konfirmasi")
        APPROVED = "APPROVED", _("Disetujui")
        REJECTED = "REJECTED", _("Ditolak")
        CANCELLED = "CANCELLED", _("Dibatalkan")

    DELETION_STATUS_MAX_LENGTH = 9  # CANCELLED

    user = models.OneToOneField(
        CustomUser,
        on_delete=models.CASCADE,
        related_name="deletion_request",
        verbose_name=_("pengguna"),
        help_text=_("Pengguna yang mengajukan penghapusan akun."),
    )
    reason = models.TextField(
        _("alasan"),
        blank=True,
        help_text=_("Alasan penghapusan akun (opsional, diisi oleh pengguna)."),
    )
    status = models.CharField(
        _("status"),
        max_length=DELETION_STATUS_MAX_LENGTH,
        choices=DeletionStatus.choices,
        default=DeletionStatus.PENDING,
        db_index=True,
    )
    requested_at = models.DateTimeField(_("diminta pada"), auto_now_add=True, db_index=True)
    reviewed_at = models.DateTimeField(
        _("ditinjau pada"),
        null=True,
        blank=True,
        help_text=_("Waktu admin meninjau permintaan ini."),
    )
    reviewed_by = models.ForeignKey(
        CustomUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_deletion_requests",
        limit_choices_to={"role__in": [UserRole.MASTER_ADMIN, UserRole.ADMIN]},
        verbose_name=_("ditinjau oleh"),
        help_text=_("Admin yang menyetujui atau menolak permintaan."),
    )
    admin_notes = models.TextField(
        _("catatan admin"),
        blank=True,
        help_text=_("Catatan internal admin (alasan penolakan, catatan khusus)."),
    )

    class Meta:
        verbose_name = _("permintaan penghapusan akun")
        verbose_name_plural = _("permintaan penghapusan akun")
        ordering = ["-requested_at"]
        indexes = [
            models.Index(fields=["status", "requested_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} – {self.get_status_display()} ({self.requested_at:%Y-%m-%d})"