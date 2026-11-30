import '../../../../core/utils/api_datetime.dart';

/// A light reference to a region (id + name), returned embedded in profile JSON.
class RegionRef {
  final int id;
  final String name;

  const RegionRef({required this.id, required this.name});

  @override
  String toString() => name;

  @override
  bool operator ==(Object other) =>
      identical(this, other) || other is RegionRef && other.id == id;

  @override
  int get hashCode => id.hashCode;
}

/// Biaya transport inbound per sub-tahapan Diterima (diisi admin; PDF Inbound).
class InboundTransportStageCostRow {
  final String stageCode;
  final String label;
  final double? amount;
  final String keterangan;
  final String? tanggalProses;

  const InboundTransportStageCostRow({
    required this.stageCode,
    required this.label,
    this.amount,
    this.keterangan = '',
    this.tanggalProses,
  });

  factory InboundTransportStageCostRow.fromJson(Map<String, dynamic> json) {
    return InboundTransportStageCostRow(
      stageCode: json['stage_code'] as String? ?? '',
      label: json['label'] as String? ?? '',
      amount: json['amount'] == null
          ? null
          : (json['amount'] is num)
          ? (json['amount'] as num).toDouble()
          : double.tryParse(json['amount'].toString()),
      keterangan: json['keterangan'] as String? ?? '',
      tanggalProses: json['tanggal_proses'] as String?,
    );
  }
}

class ApplicantProfile {
  final int id;
  final String? fullName;

  // Birth (free text, UPPERCASE in API; legacy FK no longer used)
  final String? birthPlaceText;
  final DateTime? birthDate;
  final String? gender; // 'M' or 'F'

  // KTP address – cascading hierarchy
  final String? address;
  final String? postalCode;
  final int? provinceId;
  final String? provinceName;
  final int?
  districtId; // = Kabupaten/Kota (Regency FK named 'district' on backend)
  final String? districtName;
  final int? villageId;
  final String? villageName;

  // Current residence — separate from the KTP address (printed on the CV).
  final String? currentAddress;
  final String? currentPostalCode;
  final int? currentProvinceId;
  final String? currentProvinceName;
  final int? currentDistrictId;
  final String? currentDistrictName;
  final int? currentVillageId;
  final String? currentVillageName;

  // Contact
  final String? contactPhone;

  // Identity
  final String? nik;
  final String? religion;
  final String? educationLevel;
  final String? educationSchool;
  final String? educationMajor;
  final int? heightCm;
  final int? weightKg;
  final bool? wearsGlasses;
  final String? writingHand;
  final String? maritalStatus;
  final bool? hasPassport;
  final String? passportNumber;
  final DateTime? passportIssueDate;
  final String? passportIssuePlace;
  final DateTime? passportExpiryDate;
  final String? familyCardNumber;
  final String? diplomaNumber;
  final String? bpjsNumber;
  final int? shoeSize;
  final String? shirtSize;

  // Family
  final int? siblingCount;
  final int? birthOrder;
  final String? fatherName;
  final int? fatherAge;
  final String? fatherOccupation;
  final bool fatherAlmarhum;
  final String? motherName;
  final int? motherAge;
  final String? motherOccupation;
  final bool motherAlmarhum;
  final String? spouseName;
  final int? spouseAge;
  final String? spouseOccupation;
  final bool spouseAlmarhum;
  final String? familyAddress;
  final String? familyPostalCode;
  final int? familyProvinceId;
  final String? familyProvinceName;
  final int? familyDistrictId;
  final String? familyDistrictName;
  final int? familyVillageId;
  final String? familyVillageName;
  final String? fatherPhone;
  final String? motherPhone;

  // Referral (who referred this applicant)
  final int? referrerId;
  final String? referrerName;
  final String? referrerCode;

  // Ahli Waris (Next of Kin)
  final String? heirName;
  final String? heirRelationship;
  final String? heirContactPhone;

  // Data Rekening PMI (bank = kode IndonesianBank, noRek = angka saja)
  final String? bank;
  final String? bankAccountHolder;
  final String? noRek;

  // Data SISKOP (akun SISKOP2MI pelamar). Read from GET only; never put in
  // toJson so the password is not echoed into other payloads.
  final String? siskopUsername;
  final String? siskopPassword;

  // Notes
  final String? notes;

  /// Biaya transport per sub-tahapan Diterima (admin; optional on API).
  final List<InboundTransportStageCostRow>? inboundTransportStageCosts;

  /// GET profil sendiri: ada lamaran berstatus DITERIMA (surat pengantar psikologi).
  final bool hasDiterimaLamaran;

  /// GET profil sendiri: lamaran di tahap INTERVIEW atau setelahnya (bukti penyerahan).
  final bool hasInterviewLamaran;

  /// Lulus interview (lamaran Diterima atau setelahnya): unlocks
  /// post-interview documents, Data Rekening PMI and Data SISKOP.
  final bool hasLulusInterview;

  // Verification
  final String verificationStatus;
  final double? score;
  final DateTime? submittedAt;
  final DateTime? verifiedAt;
  final DateTime createdAt;
  final DateTime updatedAt;

  const ApplicantProfile({
    required this.id,
    this.fullName,
    this.birthPlaceText,
    this.birthDate,
    this.gender,
    this.address,
    this.postalCode,
    this.provinceId,
    this.provinceName,
    this.districtId,
    this.districtName,
    this.villageId,
    this.villageName,
    this.currentAddress,
    this.currentPostalCode,
    this.currentProvinceId,
    this.currentProvinceName,
    this.currentDistrictId,
    this.currentDistrictName,
    this.currentVillageId,
    this.currentVillageName,
    this.contactPhone,
    this.nik,
    this.religion,
    this.educationLevel,
    this.educationSchool,
    this.educationMajor,
    this.heightCm,
    this.weightKg,
    this.wearsGlasses,
    this.writingHand,
    this.maritalStatus,
    this.hasPassport,
    this.passportNumber,
    this.passportIssueDate,
    this.passportIssuePlace,
    this.passportExpiryDate,
    this.familyCardNumber,
    this.diplomaNumber,
    this.bpjsNumber,
    this.shoeSize,
    this.shirtSize,
    this.siblingCount,
    this.birthOrder,
    this.fatherName,
    this.fatherAge,
    this.fatherOccupation,
    this.fatherAlmarhum = false,
    this.motherName,
    this.motherAge,
    this.motherOccupation,
    this.motherAlmarhum = false,
    this.spouseName,
    this.spouseAge,
    this.spouseOccupation,
    this.spouseAlmarhum = false,
    this.familyAddress,
    this.familyPostalCode,
    this.familyProvinceId,
    this.familyProvinceName,
    this.familyDistrictId,
    this.familyDistrictName,
    this.familyVillageId,
    this.familyVillageName,
    this.fatherPhone,
    this.motherPhone,
    this.referrerId,
    this.referrerName,
    this.referrerCode,
    this.heirName,
    this.heirRelationship,
    this.heirContactPhone,
    this.bank,
    this.bankAccountHolder,
    this.noRek,
    this.siskopUsername,
    this.siskopPassword,
    this.notes,
    this.inboundTransportStageCosts,
    this.hasDiterimaLamaran = false,
    this.hasInterviewLamaran = false,
    this.hasLulusInterview = false,
    required this.verificationStatus,
    this.score,
    this.submittedAt,
    this.verifiedAt,
    required this.createdAt,
    required this.updatedAt,
  });

  static int? _parseId(dynamic v) {
    if (v == null) return null;
    if (v is int) return v;
    return int.tryParse(v.toString());
  }

  static String? _nameFromField(dynamic v) {
    if (v == null) return null;
    if (v is Map) return v['name'] as String?;
    return null;
  }

  static int? _idFromField(dynamic v) {
    if (v == null) return null;
    if (v is Map) return _parseId(v['id']);
    return _parseId(v);
  }

  static String? _str(dynamic v) => v?.toString();

  factory ApplicantProfile.fromJson(Map<String, dynamic> json) {
    // Backend returns region FK fields as plain integer PKs.
    // Region *names* are embedded in the display helper dicts.
    final vd = json['village_display'] as Map<String, dynamic>?;
    final cvd = json['current_village_display'] as Map<String, dynamic>?;
    final fvd = json['family_village_display'] as Map<String, dynamic>?;
    final rd = json['referrer_display'] as Map<String, dynamic>?;
    final inboundRaw = json['inbound_transport_stage_costs'] as List<dynamic>?;
    final inboundCosts = inboundRaw
        ?.map(
          (e) => InboundTransportStageCostRow.fromJson(
            Map<String, dynamic>.from(e as Map),
          ),
        )
        .toList();

    return ApplicantProfile(
      id: _parseId(json['id'])!,
      fullName: _str(json['full_name']),
      birthPlaceText:
          _str(json['birth_place_text']) ?? _str(json['birth_place_display']),
      birthDate: ApiDateTime.parse(json['birth_date']),
      gender: _str(json['gender']),
      address: _str(json['address']),
      postalCode: _str(json['postal_code']),
      provinceId: _idFromField(json['province']),
      provinceName: _str(vd?['province']) ?? _nameFromField(json['province']),
      districtId: _idFromField(json['district']),
      districtName: _str(vd?['regency']) ?? _nameFromField(json['district']),
      villageId: _idFromField(json['village']),
      villageName: _str(vd?['village']) ?? _nameFromField(json['village']),
      currentAddress: _str(json['current_address']),
      currentPostalCode: _str(json['current_postal_code']),
      currentProvinceId: _idFromField(json['current_province']),
      currentProvinceName:
          _str(cvd?['province']) ?? _nameFromField(json['current_province']),
      currentDistrictId: _idFromField(json['current_district']),
      currentDistrictName:
          _str(cvd?['regency']) ?? _nameFromField(json['current_district']),
      currentVillageId: _idFromField(json['current_village']),
      currentVillageName:
          _str(cvd?['village']) ?? _nameFromField(json['current_village']),
      contactPhone: _str(json['contact_phone']),
      nik: _str(json['nik']),
      religion: _str(json['religion']),
      educationLevel: _str(json['education_level']),
      educationSchool: _str(json['education_school']),
      educationMajor: _str(json['education_major']),
      heightCm: _parseId(json['height_cm']),
      weightKg: _parseId(json['weight_kg']),
      wearsGlasses: json['wears_glasses'] as bool?,
      writingHand: _str(json['writing_hand']),
      maritalStatus: _str(json['marital_status']),
      hasPassport: json['has_passport'] as bool?,
      passportNumber: _str(json['passport_number']),
      passportIssueDate: ApiDateTime.parse(json['passport_issue_date']),
      passportIssuePlace: _str(json['passport_issue_place']),
      passportExpiryDate: ApiDateTime.parse(json['passport_expiry_date']),
      familyCardNumber: _str(json['family_card_number']),
      diplomaNumber: _str(json['diploma_number']),
      bpjsNumber: _str(json['bpjs_number']),
      shoeSize: _parseId(json['shoe_size']),
      shirtSize: _str(json['shirt_size']),
      siblingCount: _parseId(json['sibling_count']),
      birthOrder: _parseId(json['birth_order']),
      fatherName: _str(json['father_name']),
      fatherAge: _parseId(json['father_age']),
      fatherOccupation: _str(json['father_occupation']),
      fatherAlmarhum: json['father_almarhum'] == true,
      motherName: _str(json['mother_name']),
      motherAge: _parseId(json['mother_age']),
      motherOccupation: _str(json['mother_occupation']),
      motherAlmarhum: json['mother_almarhum'] == true,
      spouseName: _str(json['spouse_name']),
      spouseAge: _parseId(json['spouse_age']),
      spouseOccupation: _str(json['spouse_occupation']),
      spouseAlmarhum: json['spouse_almarhum'] == true,
      familyAddress: _str(json['family_address']),
      familyPostalCode: _str(json['family_postal_code']),
      familyProvinceId: _idFromField(json['family_province']),
      familyProvinceName:
          _str(fvd?['province']) ?? _nameFromField(json['family_province']),
      familyDistrictId: _idFromField(json['family_district']),
      familyDistrictName:
          _str(fvd?['regency']) ?? _nameFromField(json['family_district']),
      familyVillageId: _idFromField(json['family_village']),
      familyVillageName:
          _str(fvd?['village']) ?? _nameFromField(json['family_village']),
      fatherPhone: _str(json['father_phone']),
      motherPhone: _str(json['mother_phone']),
      referrerId: _parseId(json['referrer']),
      referrerName: _str(rd?['display_name']) ?? _str(rd?['full_name']),
      referrerCode: _str(rd?['referral_code']),
      heirName: _str(json['heir_name']),
      heirRelationship: _str(json['heir_relationship']),
      heirContactPhone: _str(json['heir_contact_phone']),
      bank: _str(json['bank']),
      bankAccountHolder: _str(json['bank_account_holder']),
      noRek: _str(json['no_rek']),
      siskopUsername: _str(json['siskop_username']),
      siskopPassword: _str(json['siskop_password']),
      notes: _str(json['notes']),
      inboundTransportStageCosts: inboundCosts,
      hasDiterimaLamaran: json['has_diterima_lamaran'] == true,
      hasInterviewLamaran: json['has_interview_lamaran'] == true,
      hasLulusInterview: json['has_lulus_interview'] == true,
      verificationStatus: _str(json['verification_status']) ?? 'SUBMITTED',
      score: json['score'] != null ? (json['score'] as num).toDouble() : null,
      submittedAt: ApiDateTime.parse(json['submitted_at']),
      verifiedAt: ApiDateTime.parse(json['verified_at']),
      createdAt: ApiDateTime.parseRequired(
        json['created_at'],
        fieldName: 'created_at',
      ),
      updatedAt: ApiDateTime.parseRequired(
        json['updated_at'],
        fieldName: 'updated_at',
      ),
    );
  }

  Map<String, dynamic> toJson() => {
    'id': id,
    'full_name': fullName,
    if (birthPlaceText != null && birthPlaceText!.trim().isNotEmpty)
      'birth_place_text': birthPlaceText!.trim(),
    'birth_date': birthDate?.toIso8601String(),
    'gender': gender,
    'address': address,
    'postal_code': postalCode,
    'province': provinceId,
    'district': districtId,
    'village': villageId,
    'current_address': currentAddress,
    'current_postal_code': currentPostalCode,
    'current_province': currentProvinceId,
    'current_district': currentDistrictId,
    'current_village': currentVillageId,
    'contact_phone': contactPhone,
    'nik': nik,
    'sibling_count': siblingCount,
    'birth_order': birthOrder,
    'father_name': fatherName,
    'father_age': fatherAge,
    'father_occupation': fatherOccupation,
    'father_almarhum': fatherAlmarhum,
    'mother_name': motherName,
    'mother_age': motherAge,
    'mother_occupation': motherOccupation,
    'mother_almarhum': motherAlmarhum,
    'spouse_name': spouseName,
    'spouse_age': spouseAge,
    'spouse_occupation': spouseOccupation,
    'spouse_almarhum': spouseAlmarhum,
    'family_address': familyAddress,
    'family_postal_code': familyPostalCode,
    'family_province': familyProvinceId,
    'family_district': familyDistrictId,
    'family_village': familyVillageId,
    'father_phone': fatherPhone,
    'mother_phone': motherPhone,
    'heir_name': heirName,
    'heir_relationship': heirRelationship,
    'heir_contact_phone': heirContactPhone,
    'bank': bank,
    'bank_account_holder': bankAccountHolder,
    'no_rek': noRek,
    'verification_status': verificationStatus,
    'score': score,
  };

  String get verificationStatusDisplay {
    switch (verificationStatus) {
      case 'SUBMITTED':
        return 'Menunggu Verifikasi';
      case 'ACCEPTED':
        return 'Diterima';
      case 'REJECTED':
        return 'Ditolak';
      default:
        return verificationStatus;
    }
  }

  bool get canSubmit =>
      verificationStatus == 'REJECTED' &&
      nik != null &&
      nik!.isNotEmpty &&
      fullName != null &&
      fullName!.isNotEmpty &&
      address != null &&
      address!.isNotEmpty &&
      contactPhone != null &&
      contactPhone!.isNotEmpty;
}
