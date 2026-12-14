import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

/// Selectable text whose http(s) links can be tapped to open them outside the
/// app (e.g. a WhatsApp group invite sent by an admin in an announcement).
class LinkifiedText extends StatefulWidget {
  const LinkifiedText(this.text, {super.key, this.style, this.linkColor});

  final String text;
  final TextStyle? style;
  final Color? linkColor;

  @override
  State<LinkifiedText> createState() => _LinkifiedTextState();
}

class _LinkifiedTextState extends State<LinkifiedText> {
  static final _urlPattern = RegExp(r'https?://[^\s<>"]+', caseSensitive: false);
  // Punctuation that usually ends a sentence rather than the link itself.
  static final _trailingPunctuation = RegExp(r'[.,;:!?)\]]+$');

  final List<TapGestureRecognizer> _recognizers = [];

  @override
  void dispose() {
    _disposeRecognizers();
    super.dispose();
  }

  void _disposeRecognizers() {
    for (final r in _recognizers) {
      r.dispose();
    }
    _recognizers.clear();
  }

  Future<void> _open(String url) async {
    final uri = Uri.tryParse(url);
    if (uri == null) return;
    final opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
    if (!opened && mounted) {
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(
        const SnackBar(content: Text('Tidak dapat membuka link.')),
      );
    }
  }

  List<TextSpan> _buildSpans(Color linkColor) {
    _disposeRecognizers();
    final text = widget.text;
    final spans = <TextSpan>[];
    var start = 0;
    for (final match in _urlPattern.allMatches(text)) {
      var url = match.group(0)!;
      final trailing = _trailingPunctuation.firstMatch(url);
      if (trailing != null) url = url.substring(0, trailing.start);
      if (url.isEmpty) continue;

      if (match.start > start) {
        spans.add(TextSpan(text: text.substring(start, match.start)));
      }
      final recognizer = TapGestureRecognizer()..onTap = () => _open(url);
      _recognizers.add(recognizer);
      spans.add(
        TextSpan(
          text: url,
          style: TextStyle(
            color: linkColor,
            decoration: TextDecoration.underline,
            decorationColor: linkColor,
          ),
          recognizer: recognizer,
        ),
      );
      start = match.start + url.length;
    }
    if (start < text.length) {
      spans.add(TextSpan(text: text.substring(start)));
    }
    return spans;
  }

  @override
  Widget build(BuildContext context) {
    final linkColor = widget.linkColor ?? Theme.of(context).colorScheme.primary;
    return SelectableText.rich(
      TextSpan(style: widget.style, children: _buildSpans(linkColor)),
    );
  }
}
