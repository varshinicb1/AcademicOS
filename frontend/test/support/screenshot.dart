import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Saves a screenshot of the page under test when SHOTS_DIR is set (a review aid for a pull request);
/// does nothing in an ordinary run, so no test depends on a picture.
Future<void> shot(WidgetTester tester, String name) async {
  final dir = Platform.environment['SHOTS_DIR'];
  if (dir == null || dir.isEmpty) return;
  await expectLater(find.byType(MaterialApp), matchesGoldenFile(Uri.file('$dir/$name.png')));
}
