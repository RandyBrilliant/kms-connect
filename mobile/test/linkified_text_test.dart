import 'package:flutter/material.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/widgets/linkified_text.dart';

void main() {
  testWidgets('makes links tappable and leaves trailing punctuation out', (
    tester,
  ) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: LinkifiedText(
            'Gabung grup: https://chat.whatsapp.com/AbC123. Terima kasih',
          ),
        ),
      ),
    );

    final text = tester.widget<SelectableText>(find.byType(SelectableText));
    final spans = (text.textSpan!.children!).cast<TextSpan>();
    expect(spans.map((s) => s.text).toList(), [
      'Gabung grup: ',
      'https://chat.whatsapp.com/AbC123',
      '. Terima kasih',
    ]);
    expect(spans[1].recognizer, isA<TapGestureRecognizer>());
    expect(spans[0].recognizer, isNull);
  });
}
