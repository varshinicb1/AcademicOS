// The principal's syllabus coverage page (MS-12, demo step 18): every class and subject, worst first,
// with what was taught, the pace, and whether the year can hold the rest. The fake backend answers in
// the server's shape (curriculum/syllabus_routes.py coverage-overview). Checked at 390 and 1280 px.
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/coverage_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart';

const _narrow = (size: Size(390, 844), textScale: 1.0);
const _wide = (size: Size(1280, 800), textScale: 1.0);

Map<String, dynamic> _row(String section, String subject, int percent, String? pace,
        {int lag = 0, int short = 0, List<String> alerts = const []}) =>
    {'sectionId': 's_$section', 'section': section, 'grade': 9, 'bookId': 'b_$subject', 'subject': subject,
      'teacherId': 't_1', 'percent': percent, 'completedSubtopics': percent ~/ 10, 'totalSubtopics': 10,
      'pace': pace, 'lagPeriods': lag, 'bufferRemaining': 2, 'capacityShortPeriods': short, 'alerts': alerts};

class _Backend implements HttpClientAdapter {
  bool empty = false;
  bool fail = false;

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    const json = {Headers.contentTypeHeader: ['application/json']};
    if (o.method == 'GET' && o.path == '/curriculum/syllabus/coverage-overview') {
      if (fail) return ResponseBody.fromString(jsonEncode({'detail': 'the server could not read the plan just now'}), 500, headers: json);
      return ResponseBody.fromString(
          jsonEncode({
            'academicYearId': 'ay_1',
            'measure': 'class completion against the plan',
            'rows': empty ? <dynamic>[] : [
              _row('A', 'Science', 30, 'behind', lag: 8, short: 4,
                  alerts: ['Behind by 8 period(s). Recalculate.', 'The year cannot hold 4 period(s) of this book.']),
              _row('B', 'Science', 50, 'using_buffer', alerts: ['Using its buffer; 2 period(s) left.']),
              _row('A', 'Maths', 70, 'on_track'),
            ],
            'behind': 1, 'usingBuffer': 1, 'capacityAlerts': 1,
          }),
          200, headers: json);
    }
    return ResponseBody.fromString('{"detail":"no route"}', 404, headers: json);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  useAppFonts();
  late Directory tmp;
  late _Backend backend;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('coverage_page_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    backend = _Backend();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = backend);
    LocalStore.instance.authUser = {'id': 'p_1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Test'};
  });

  tearDown(() async {
    LocalStore.instance.clearAuth();
    await GetIt.instance.reset();
  });

  tearDownAll(() async {
    try {
      await Hive.close().timeout(const Duration(seconds: 10));
    } catch (_) {
      // a leaked box on a slow machine is harmless here
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // may still be held on Windows
    }
  });

  for (final screen in [_narrow, _wide]) {
    testWidgets('classes worst first, with the counts and each alert (${screen.size.width})', (tester) async {
      await pumpPage(tester, const CoveragePage(), screen);
      expectNoOverflow(tester);
      expect(find.text('1 behind'), findsOneWidget);
      expect(find.text('1 using their buffer'), findsOneWidget);
      expect(find.text('1 the year cannot hold'), findsOneWidget);
      final first = tester.getTopLeft(find.text('9-A · Science')).dy;
      final second = tester.getTopLeft(find.text('9-B · Science')).dy;
      final third = tester.getTopLeft(find.text('9-A · Maths')).dy;
      expect(first < second && second < third, isTrue, reason: 'the server sends them worst first; the page keeps that order');
      expect(find.text('3 of 10 subtopics taught (30%)'), findsOneWidget);
      expect(find.text('• The year cannot hold 4 period(s) of this book.'), findsOneWidget);
      for (final id in ['s_A', 'b_Science', 't_1', 'ay_1']) {
        expect(find.textContaining(id), findsNothing, reason: 'no internal id ($id) on screen');
      }
      expectNoOverflow(tester);
    });
  }

  testWidgets('the switch keeps only the classes that need attention', (tester) async {
    await pumpPage(tester, const CoveragePage(), _narrow);
    expect(find.text('9-A · Maths'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('cov-attention')));
    await tester.pumpAndSettle();
    expect(find.text('9-A · Maths'), findsNothing);
    expect(find.text('9-A · Science'), findsOneWidget);
  });

  testWidgets('a school with no syllabus says what to do; a refusal is shown with a way to retry', (tester) async {
    backend.empty = true;
    await pumpPage(tester, const CoveragePage(), _narrow);
    expect(find.text('No classes have a syllabus yet.'), findsOneWidget);
    expectNoOverflow(tester);
  });

  testWidgets('an error from the server is said, with Try again', (tester) async {
    backend.fail = true;
    await pumpPage(tester, const CoveragePage(), _narrow);
    expect(find.byKey(const ValueKey('error-display-title')), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
  });
}
