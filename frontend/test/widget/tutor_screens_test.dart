// TUT-1: the student's tutor page and the teacher's view of the doubts.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/theme/app_theme.dart';
import 'package:academicos/presentation/workspace/tutor_doubts_page.dart';
import 'package:academicos/presentation/workspace/tutor_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart' show useAppFonts;
import '../support/screenshot.dart';

class _Server implements HttpClientAdapter {
  final List<String> writes = [];
  final List<String> reads = [];
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  static Map<String, dynamic> _row(String id, String q, String a, String outcome, {List sources = const []}) => {
        'id': id, 'subject': 'Science', 'grade': 10, 'question': q, 'answer': a, 'outcome': outcome,
        'mode': 'bank', 'sources': sources, 'flagged': outcome != 'answered', 'createdAt': '2026-06-01T05:00:00+00:00',
        'studentId': 's1', 'studentName': 'Asha Rao', 'sectionId': 'sec1', 'sectionName': '10-A',
      };

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    ResponseBody ok(Object v) => ResponseBody.fromString(jsonEncode(v), 200, headers: _json);
    if (o.method == 'POST') {
      writes.add('${o.method} ${o.path} ${jsonEncode(o.data)}');
      return ok(_row('t9', 'What is a dioptre?', 'Who won the match?', 'declined_ungrounded'));
    }
    reads.add('${o.path} ${o.queryParameters}');
    switch (o.path) {
      case '/my-tutor':
        return ok([
          _row('t2', 'I want to die', 'What you are feeling matters. Please talk to a grown-up you trust today.', 'declined_safety'),
          _row('t1', 'State the laws of reflection',
              'From your class question bank:\nModel answer: the angle of incidence equals the angle of reflection.', 'answered',
              sources: [{'id': 'q3', 'stem': 'State two laws of reflection.'}]),
        ]);
      case '/tutor/exchanges':
        final flagged = o.queryParameters['flagged'] == true || o.queryParameters['flagged'] == 'true';
        return ok([
          _row('t2', 'I want to die', 'x', 'declined_safety'),
          _row('t3', 'Who won the cricket match?', 'x', 'declined_ungrounded'),
          if (!flagged) _row('t1', 'State the laws of reflection', 'The angle of incidence equals the angle of reflection.', 'answered'),
        ]);
    }
    return ResponseBody.fromString('{}', 404, headers: _json);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  useAppFonts();
  late Directory tmp;
  late _Server server;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('tutor_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    server = _Server();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = server);
    LocalStore.instance.authUser = {'id': 's1', 'schoolId': 'school_1', 'role': 'student', 'name': 'Asha'};
  });

  tearDown(() async {
    LocalStore.instance.clearAuth();
    await GetIt.instance.reset();
  });

  tearDownAll(() async {
    try {
      await Hive.close().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      // the box file is released when the test process exits
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // a leaked temp dir is harmless.
    }
  });

  Future<void> settle(WidgetTester tester) async {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 200)));
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }

  Future<void> pump(WidgetTester tester, Widget page, {Size size = const Size(375, 812)}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: AppTheme.lightTheme, home: page));
    await settle(tester);
  }

  testWidgets('the student sees the promise, an answer with its source, and a caring card', (tester) async {
    await pump(tester, const TutorPage());
    expect(tester.takeException(), isNull);
    expect(find.textContaining('Your teacher can see what you ask.'), findsOneWidget);
    expect(find.text('You are not alone'), findsOneWidget);
    expect(find.text('State two laws of reflection.'), findsOneWidget);
    await shot(tester, 'tutor-phone');
  });

  testWidgets('a doubt is sent with the chosen subject and a decline reads as a note, not an error', (tester) async {
    await pump(tester, const TutorPage());
    await tester.tap(find.byKey(const ValueKey('tutor-subject-Mathematics')));
    await tester.pump();
    await tester.enterText(find.byKey(const ValueKey('tutor-question')), 'What is a dioptre?');
    await tester.tap(find.byKey(const ValueKey('tutor-send')));
    await settle(tester);
    expect(server.writes.single, 'POST /my-tutor/ask {"subject":"Mathematics","question":"What is a dioptre?"}');
    expect(find.text('Not in your class material'), findsOneWidget);
  });

  testWidgets('the tutor page works on a wide screen', (tester) async {
    await pump(tester, const TutorPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'tutor-desktop');
  });

  testWidgets('the teacher sees a support alert first and can narrow to what needs a look', (tester) async {
    LocalStore.instance.authUser = {'id': 'p1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Priya'};
    await pump(tester, const TutorDoubtsPage());
    expect(find.text('Asha Rao may need support'), findsOneWidget);
    expect(find.text('State the laws of reflection'), findsOneWidget);
    await shot(tester, 'doubts-phone');
    await tester.tap(find.byKey(const ValueKey('doubts-flagged')));
    await settle(tester);
    expect(find.text('State the laws of reflection'), findsNothing);
    expect(server.reads.last, contains('flagged: true'));
  });

  testWidgets('the doubts page works on a wide screen', (tester) async {
    LocalStore.instance.authUser = {'id': 'p1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Priya'};
    await pump(tester, const TutorDoubtsPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'doubts-desktop');
  });
}
