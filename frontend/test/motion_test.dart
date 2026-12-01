import 'package:academicos/core/theme/motion.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('FadeSlideIn fades in and settles without blocking input', (tester) async {
    var taps = 0;
    await tester.pumpWidget(MaterialApp(
        home: Center(child: FadeSlideIn(index: 2, child: TextButton(onPressed: () => taps++, child: const Text('Go'))))));
    expect(tester.widget<Opacity>(find.byType(Opacity)).opacity, 0);
    await tester.pumpAndSettle();
    expect(tester.widget<Opacity>(find.byType(Opacity)).opacity, 1);
    await tester.tap(find.text('Go'));
    expect(taps, 1);
  });

  testWidgets('PressScale shrinks while pressed and returns on release', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Center(child: PressScale(child: SizedBox(key: Key('box'), width: 80, height: 40, child: ColoredBox(color: Colors.red))))));
    double scale() => tester.widget<AnimatedScale>(find.byType(AnimatedScale)).scale;
    expect(scale(), 1);
    final g = await tester.startGesture(tester.getCenter(find.byKey(const Key('box'))));
    await tester.pump();
    expect(scale(), 0.97);
    await g.up();
    await tester.pump();
    expect(scale(), 1);
  });

  testWidgets('reduced motion removes the press scale and the slide', (tester) async {
    await tester.pumpWidget(const MediaQuery(
      data: MediaQueryData(disableAnimations: true),
      child: MaterialApp(home: Center(child: PressScale(child: FadeSlideIn(child: Text('x'))))),
    ));
    expect(find.byType(AnimatedScale), findsNothing);
    final t = tester.widget<Transform>(find.byType(Transform).last);
    expect(t.transform.getTranslation().y, 0);
  });
}
