import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:academicos/presentation/workspace/inline_message.dart';

void main() {
  testWidgets('a failure shows in the error colour with an icon, a note does not', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: ThemeData(colorScheme: const ColorScheme.light()),
      home: const Scaffold(
        body: Column(children: [
          InlineMessage('That did not work. Try again.', isError: true),
          InlineMessage('Saved.'),
        ]),
      ),
    ));
    final err = tester.widget<Text>(find.text('That did not work. Try again.'));
    final ok = tester.widget<Text>(find.text('Saved.'));
    expect(err.style?.color, const ColorScheme.light().error);
    expect(ok.style?.color, const ColorScheme.light().onSurfaceVariant);
    expect(find.byIcon(Icons.error_outline), findsOneWidget);
    expect(find.byIcon(Icons.check_circle_outline), findsOneWidget);
  });
}
