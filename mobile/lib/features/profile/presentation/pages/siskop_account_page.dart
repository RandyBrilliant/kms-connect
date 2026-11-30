import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:google_fonts/google_fonts.dart';

import '../../../../core/utils/safe_navigation.dart';
import '../../../../core/widgets/custom_toast.dart';
import '../../../../core/widgets/professional/professional_button.dart';
import '../../../../core/widgets/professional/professional_card.dart';
import '../../../../core/widgets/professional/professional_gradient_background.dart';
import '../../../../core/widgets/professional_text_field.dart';
import '../../data/providers/profile_provider.dart';
import '../../domain/models/applicant_profile.dart';

/// Data SISKOP — akun SISKOP2MI yang dibuat pelamar sendiri. Same unlock and
/// save rules as [BankAccountPage]: after lulus interview, saved separately so
/// it stays editable after the profile is ACCEPTED.
class SiskopAccountPage extends ConsumerStatefulWidget {
  const SiskopAccountPage({super.key});

  @override
  ConsumerState<SiskopAccountPage> createState() => _SiskopAccountPageState();
}

class _SiskopAccountPageState extends ConsumerState<SiskopAccountPage> {
  final _formKey = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();
  bool _populated = false;
  bool _showPassword = false;

  @override
  void dispose() {
    _username.dispose();
    _password.dispose();
    super.dispose();
  }

  void _populate(ApplicantProfile p) {
    _populated = true;
    _username.text = p.siskopUsername ?? '';
    _password.text = p.siskopPassword ?? '';
  }

  Future<void> _handleSave() async {
    FocusScope.of(context).unfocus();
    if (!(_formKey.currentState?.validate() ?? false)) return;

    final notifier = ref.read(profileNotifierProvider.notifier);
    final success = await notifier.updateProfile({
      'siskop_username': _username.text.trim(),
      'siskop_password': _password.text.trim(),
    });
    if (!mounted) return;
    if (!success) {
      CustomToast.show(
        context,
        message: ref.read(profileNotifierProvider).error ??
            'Gagal menyimpan data SISKOP.',
        type: ToastType.error,
      );
      return;
    }
    CustomToast.showGlobal(
      message: 'Data SISKOP berhasil disimpan.',
      type: ToastType.success,
    );
    runWhenNavigatorUnlocked(() {
      if (!mounted) return;
      Navigator.pop(context);
    });
  }

  @override
  Widget build(BuildContext context) {
    final profileState = ref.watch(profileNotifierProvider);
    final profile = profileState.profile;
    if (profile != null && !_populated) _populate(profile);

    final bottomInset = MediaQuery.viewInsetsOf(context).bottom;
    final bottomPad = MediaQuery.paddingOf(context).bottom;
    const accent = Color(0xFF0A7A43);
    final unlocked = profile?.hasLulusInterview ?? false;

    return Scaffold(
      resizeToAvoidBottomInset: true,
      backgroundColor: Colors.transparent,
      body: ProfessionalGradientBackground(
        child: SafeArea(
          bottom: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(4, 8, 20, 8),
                child: Row(
                  children: [
                    IconButton(
                      onPressed: () => Navigator.pop(context),
                      icon: const Icon(Icons.arrow_back_rounded,
                          color: Colors.white),
                      tooltip: 'Kembali',
                    ),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Data SISKOP',
                            style: GoogleFonts.plusJakartaSans(
                              fontSize: 22,
                              fontWeight: FontWeight.w800,
                              color: Colors.white,
                            ),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            'Akun SISKOP2MI Anda',
                            style: GoogleFonts.plusJakartaSans(
                              fontSize: 13,
                              fontWeight: FontWeight.w500,
                              color: Colors.white.withValues(alpha: 0.88),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: profile == null
                    ? const Center(
                        child: CircularProgressIndicator(color: Colors.white),
                      )
                    : SingleChildScrollView(
                        padding: EdgeInsets.fromLTRB(
                          20,
                          4,
                          20,
                          24 + bottomInset + bottomPad,
                        ),
                        child: ProfessionalCard(
                          child: Padding(
                            padding: const EdgeInsets.all(22),
                            child: unlocked
                                ? _buildForm(profileState.isLoading, accent)
                                : _buildLocked(accent),
                          ),
                        ),
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildLocked(Color accent) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.lock_outline_rounded, size: 22, color: accent),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            'Data SISKOP dapat diisi setelah Anda lulus interview.',
            style: GoogleFonts.plusJakartaSans(
              fontSize: 13,
              fontWeight: FontWeight.w500,
              height: 1.45,
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildForm(bool isSaving, Color accent) {
    return Form(
      key: _formKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: accent.withValues(alpha: 0.08),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: accent.withValues(alpha: 0.22)),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline_rounded, size: 20, color: accent),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'Isi username dan password akun SISKOP2MI yang sudah Anda '
                    'buat. Data ini hanya dapat dilihat oleh admin KMS untuk '
                    'membantu proses penempatan Anda.',
                    style: GoogleFonts.plusJakartaSans(
                      fontSize: 13,
                      fontWeight: FontWeight.w500,
                      height: 1.45,
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),
          ProfessionalTextField(
            controller: _username,
            label: 'Username SISKOP',
            hintText: 'Sesuai akun SISKOP2MI',
            prefixIcon: Icons.person_outline_rounded,
            emptyErrorText: 'Username SISKOP wajib diisi',
            validator: (v) => (v ?? '').trim().length > 150
                ? 'Username maksimal 150 karakter'
                : null,
          ),
          const SizedBox(height: 14),
          ProfessionalTextField(
            controller: _password,
            label: 'Password SISKOP',
            hintText: 'Password akun SISKOP2MI',
            prefixIcon: Icons.lock_outline_rounded,
            obscureText: !_showPassword,
            textInputAction: TextInputAction.done,
            emptyErrorText: 'Password SISKOP wajib diisi',
            validator: (v) => (v ?? '').trim().length > 128
                ? 'Password maksimal 128 karakter'
                : null,
            suffixIcon: IconButton(
              onPressed: () => setState(() => _showPassword = !_showPassword),
              icon: Icon(
                _showPassword
                    ? Icons.visibility_off_outlined
                    : Icons.visibility_outlined,
              ),
              tooltip:
                  _showPassword ? 'Sembunyikan password' : 'Tampilkan password',
            ),
            onSubmitted: (_) => _handleSave(),
          ),
          const SizedBox(height: 28),
          ProfessionalButton(
            label: 'Simpan Data SISKOP',
            icon: Icons.save_rounded,
            isLoading: isSaving,
            onPressed: isSaving ? null : _handleSave,
          ),
        ],
      ),
    );
  }
}
