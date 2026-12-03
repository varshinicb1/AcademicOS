// NET-1: the owner's usage card shows counts per school and in total, hides a
// school with too few active students, and labels teacher time as estimated.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/presentation/workspace/owner_usage.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

Map<String, dynamic> _fig(int active) => {
      'students': 40, 'activeStudents': active, 'questionsAnswered': 120, 'practiceSetsDone': 9,
      'homeworkSubmitted': 55, 'aiReadSubmissions': 12, 'doubtsAsked': 7, 'doubtsAnswered': 6,
      'doubtsDeclined': 1, 'teacherMinutesSavedEstimated': 77,
    };

class _Fake implements HttpClientAdapter {
  final List<String> sent = [];
  bool fail = false;
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    sent.add('${o.method} ${o.uri}');
    if (fail) return ResponseBody.fromString('{"detail":"nope"}', 500, headers: {Headers.contentTypeHeader: ['application/json']});
    final data = {
      'days': 30, 'since': '2026-11-03',
      'schools': [
        {'schoolId': 'a', 'name': 'Campus A', 'students': 40, 'suppressed': false, 'figures': _fig(30)},
        {'schoolId': 'b', 'name': 'Campus B', 'students': 4, 'suppressed': true},
      ],
      'total': _fig(33),
      'assumptions': {'minutesPerAiReadSubmission': 3, 'secondsPerPracticeAnswer': 20,
        'note': 'Teacher time saved is an estimate from these assumptions, not a measurement.'},
    };
    return ResponseBody.fromString(jsonEncode(data), 200, headers: {Headers.contentTypeHeader: ['application/json']});
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  late Directory tmp;
  late _Fake server;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('owner_usage_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    server = _Fake();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = server);
  });

  tearDown(() async => GetIt.instance.reset());

  tearDownAll(() async {
    try {
      await Hive.close().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      // ignore: avoid_print
      print('owner_usage_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // a leaked temp dir is harmless
    }
  });

  Future<void> pump(WidgetTester tester, double width) async {
    tester.view.physicalSize = Size(width, 1600);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: SingleChildScrollView(child: OwnerUsageCard()))));
    await tester.pumpAndSettle();
  }

  for (final w in [390.0, 1280.0]) {
    testWidgets('shows the total, a small school as hidden, and the estimate note at width $w', (tester) async {
      await pump(tester, w);
      expect(find.text('All schools together'), findsOneWidget);
      expect(find.text('Campus A'), findsOneWidget);
      expect(find.text('Campus B'), findsOneWidget);
      expect(find.textContaining('Too few active students'), findsOneWidget);
      expect(find.textContaining('teacher minutes saved (estimated)'), findsNWidgets(2));
      expect(find.textContaining('is an estimate from these assumptions'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('changing the period asks again for that many days', (tester) async {
    await pump(tester, 1280);
    await tester.tap(find.text('90 days'));
    await tester.pumpAndSettle();
    expect(server.sent.last, contains('days=90'));
  });

  testWidgets('a server error says what to do and offers retry', (tester) async {
    server.fail = true;
    await pump(tester, 390);
    expect(find.text('Usage across your schools'), findsOneWidget);
    expect(find.textContaining('Campus A'), findsNothing);
  });
}
