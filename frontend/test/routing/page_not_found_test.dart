// An address that opens no page showed go_router's own exception text
// ("GoException: no routes for location: /") and a Go Home button that went to a
// page the router redirects away again. It now says what to do next and never
// prints the exception.
import 'package:academicos/core/routing/app_router.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('an unknown address says what to do, without the router exception', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: PageNotFound()));
    expect(find.text('Page not found'), findsOneWidget);
    expect(find.textContaining('GoException'), findsNothing);
    expect(find.textContaining('no routes for location'), findsNothing);
    expect(find.textContaining('use the menu'), findsOneWidget);
    expect(find.text('Go Home'), findsOneWidget);
  });
}
