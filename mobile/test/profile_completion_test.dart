import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/features/profile/domain/models/applicant_profile.dart';
import 'package:mobile/features/profile/domain/profile_completion.dart';

ApplicantProfile _profile({
  String status = 'SUBMITTED',
  bool lulusInterview = true,
  String? bank,
  String? holder,
  String? noRek,
  String? siskopUsername,
  String? siskopPassword,
}) =>
    ApplicantProfile(
      id: 1,
      verificationStatus: status,
      hasLulusInterview: lulusInterview,
      bank: bank,
      bankAccountHolder: holder,
      noRek: noRek,
      siskopUsername: siskopUsername,
      siskopPassword: siskopPassword,
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
    );

void main() {
  test('missing bank data prompts but never blocks the app', () {
    final withoutBank = _profile();
    final withBank = _profile(bank: 'BRI', holder: 'SITI', noRek: '0021010001');
    expect(needsBankAccount(withoutBank), isTrue);
    // Completion gate (onboarding redirect) ignores rekening entirely.
    expect(
      evaluateProfileCompletion(withoutBank).sections,
      evaluateProfileCompletion(withBank).sections,
    );
  });

  test('not prompted before lulus interview', () {
    expect(needsBankAccount(_profile(lulusInterview: false)), isFalse);
  });

  test('accepted profile is still prompted after lulus interview', () {
    expect(needsBankAccount(_profile(status: 'ACCEPTED')), isTrue);
  });

  test('complete rekening does not prompt', () {
    expect(
      needsBankAccount(
        _profile(bank: 'BRI', holder: 'SITI', noRek: '0021010001'),
      ),
      isFalse,
    );
  });

  test('non-digit nomor rekening still prompts', () {
    expect(
      needsBankAccount(_profile(bank: 'BRI', holder: 'SITI', noRek: '0021-01')),
      isTrue,
    );
  });

  group('Data SISKOP', () {
    test('missing SISKOP prompts after lulus interview but never blocks', () {
      final without = _profile();
      final complete = _profile(siskopUsername: 'siti99', siskopPassword: 'x');
      expect(needsSiskopAccount(without), isTrue);
      expect(needsSiskopAccount(complete), isFalse);
      expect(
        evaluateProfileCompletion(without).sections,
        evaluateProfileCompletion(complete).sections,
      );
    });

    test('not prompted before lulus interview', () {
      expect(needsSiskopAccount(_profile(lulusInterview: false)), isFalse);
    });

    test('username without password still prompts', () {
      expect(needsSiskopAccount(_profile(siskopUsername: 'siti99')), isTrue);
    });
  });
}
