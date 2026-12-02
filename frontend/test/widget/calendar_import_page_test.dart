// The calendar review screen (MS-1): the principal pastes the calendar, the server's proposals are
// listed with what is unsure or wrong, a name or kind can be changed, and only the ticked entries are
// sent. Nothing is sent to apply without the confirmation. Checked at 390 and 1280 px.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/calendar_import_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart';

const _narrow = (size: Size(390, 844), textScale: 1.0);
const _wide = (size: Size(1280, 800), textScale: 1.0);

Map<String, dynamic> _p(int line, String date, String label, String kind,
        {String? end, bool include = true, String confidence = 'high', List<String> issues = const [],
        List<String> notes = const [], int? lastPeriod}) =>
    {
      'line': line, 'source': '$date $label', 'date': date, 'endDate': end, 'label': label, 'kind': kind,
      'lastPeriod': lastPeriod, 'timetableWeekday': null, 'grades': null, 'confidence': confidence,
      'include': include, 'issues': issues, 'notes': notes,
    };

class _Backend implements HttpClientAdapter {
  final List<(String, String, dynamic)> sent = [];
  final rejected = <String>[];
  ({int status, Object body})? applyAnswer;
  bool twoYears = false;
  final queries = <Map<String, dynamic>>[];

  static const _json = {Headers.contentTypeHeader: ['application/json']};

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    if (o.method != 'GET') sent.add((o.method, o.path, o.data));       // the page reads the years on opening
    if (o.path.contains('calendar-import')) queries.add(o.queryParameters);
    if (o.method == 'GET' && o.path == '/curriculum/academic-years') {
      return ResponseBody.fromString(jsonEncode([
        {'id': 'ay_1', 'schoolId': 'school_1', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31', 'status': 'active'},
        if (twoYears) {'id': 'ay_2', 'schoolId': 'school_1', 'label': '2027-28', 'startDate': '2027-03-15', 'endDate': '2028-03-14', 'status': 'draft'},
      ]), 200, headers: _json);
    }
    if (o.method == 'POST' && o.path == '/curriculum/macro/calendar-import/read') {
      final text = (o.data as Map)['text'] as String;
      final proposals = text.contains('nothing')
          ? <Map<String, dynamic>>[]
          : [
              _p(1, '2026-08-15', 'Independence Day', 'public'),
              _p(2, '2026-10-19', 'Diwali break', 'public', end: '2026-10-23'),
              _p(3, '2026-11-02', 'Half day', 'half_day', include: false,
                  issues: ['Say after which period the day ends (lastPeriod): a half day keeps periods 1 to that one.']),
              _p(4, '2027-03-03', 'Mystery thing', 'holiday', confidence: 'low'),
              _p(5, '2026-07-06', 'PA-1', 'periodic_assessment', include: false,
                  notes: ['A periodic assessment is a paper, not a block on the calendar, so it is not added here.']),
            ];
      return ResponseBody.fromString(jsonEncode({'academicYearId': 'ay_1', 'yearStart': '2026-04-01',
        'yearEnd': '2027-03-31', 'proposals': proposals, 'ready': 3, 'needAFix': 1, 'leftOut': 1}), 200, headers: _json);
    }
    if (o.method == 'POST' && o.path == '/curriculum/macro/calendar-import/apply') {
      final a = applyAnswer;
      if (a != null) return ResponseBody.fromString(jsonEncode(a.body), a.status, headers: _json);
      final n = ((o.data as Map)['entries'] as List).length;
      return ResponseBody.fromString(jsonEncode({'added': n, 'alreadyThere': 0, 'labels': <String>[]}), 200, headers: _json);
    }
    rejected.add('${o.method} ${o.path}');
    return ResponseBody.fromString('{}', 404, headers: _json);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  late Directory tmp;
  late _Backend backend;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('calendar_import_page_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    backend = _Backend();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = backend);
    LocalStore.instance.authUser = {'id': 'p_1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Priya'};
  });

  tearDown(() async {
    expect(backend.rejected, isEmpty, reason: 'the page called a route the fake does not serve');
    LocalStore.instance.clearAuth();
    await GetIt.instance.reset();
  });

  tearDownAll(() async {
    try {
      await Hive.close().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      // ignore: avoid_print
      print('calendar_import_page_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // Windows may still hold the box file; a leaked temp dir is harmless.
    }
  });

  Future<void> tapKey(WidgetTester tester, String key) async {
    final target = find.byKey(ValueKey(key));
    await tester.scrollUntilVisible(target, 200, scrollable: find.byType(Scrollable).first);
    await tester.pumpAndSettle();
    await tester.tap(target);
    await tester.pumpAndSettle();
  }

  Future<void> see(WidgetTester tester, Finder f) async {
    await tester.scrollUntilVisible(f, 200, scrollable: find.byType(Scrollable).first);
    await tester.pumpAndSettle();
  }

  Future<void> readIt(WidgetTester tester, {String text = '15 Aug 2026 Independence Day'}) async {
    await tester.enterText(find.byKey(const ValueKey('calimp-text')), text);
    await tapKey(tester, 'calimp-read');
  }

  for (final screen in [_narrow, _wide]) {
    testWidgets('lists what was read, with what is unsure or wrong (${screen.size.width})', (tester) async {
      await pumpPage(tester, const CalendarImportPage(), screen);
      expectNoOverflow(tester);
      await readIt(tester);
      expect(backend.sent.single.$2, '/curriculum/macro/calendar-import/read');
      expect(find.byKey(const ValueKey('calimp-entry-0')), findsOneWidget);
      await see(tester, find.textContaining('Say after which period'));
      await see(tester, find.text('Not sure what kind of day this is: check it.'));
      await see(tester, find.textContaining('not a block on the calendar'));
      await see(tester, find.text('Add 3 to the calendar'));          // Independence Day, Diwali and the unsure one
      expectNoOverflow(tester);
    });
  }

  testWidgets('only the ticked entries are sent, with an edited name and kind, after the confirmation', (tester) async {
    await pumpPage(tester, const CalendarImportPage(), _wide);
    await readIt(tester);
    await tapKey(tester, 'calimp-include-1');                              // untick Diwali
    await see(tester, find.byKey(const ValueKey('calimp-label-3')));
    await tester.enterText(find.byKey(const ValueKey('calimp-label-3')), 'Founders day');
    await tester.pumpAndSettle();
    await see(tester, find.text('Add 2 to the calendar'));
    await tapKey(tester, 'calimp-apply');
    expect(backend.sent.length, 1, reason: 'nothing is applied before the confirmation');
    await tapKey(tester, 'calimp-confirm-yes');
    final (method, path, body) = backend.sent.last;
    expect((method, path), ('POST', '/curriculum/macro/calendar-import/apply'));
    final entries = (body as Map)['entries'] as List;
    expect(entries.map((e) => (e as Map)['label']), ['Independence Day', 'Founders day']);
    expect((entries.first as Map).containsKey('endDate'), isFalse);
  });

  testWidgets('a half day is sent with its last period once it is chosen', (tester) async {
    await pumpPage(tester, const CalendarImportPage(), _wide);
    await readIt(tester);
    await tapKey(tester, 'calimp-lastperiod-2');
    await tester.tap(find.text('4').last);
    await tester.pumpAndSettle();
    await tapKey(tester, 'calimp-include-2');
    await tapKey(tester, 'calimp-apply');
    await tapKey(tester, 'calimp-confirm-yes');
    final entries = ((backend.sent.last.$3 as Map)['entries'] as List).cast<Map>();
    final half = entries.singleWhere((e) => e['kind'] == 'half_day');
    expect(half['lastPeriod'], 4);
  });

  testWidgets('a refusal from the server is shown and the entries stay for another try', (tester) async {
    backend.applyAnswer = (status: 422, body: {'detail': 'Nothing was added. Entry 3 (Half day): a half day keeps periods'});
    await pumpPage(tester, const CalendarImportPage(), _narrow);
    await readIt(tester);
    await tapKey(tester, 'calimp-apply');
    await tapKey(tester, 'calimp-confirm-yes');
    await tester.drag(find.byType(Scrollable).first, const Offset(0, 4000));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('calimp-error')), findsOneWidget);
    expect(find.textContaining('Nothing was added'), findsOneWidget);
    await see(tester, find.byKey(const ValueKey('calimp-entry-0')));
  });

  testWidgets('empty text asks for the calendar and sends nothing; text with no date says what to do', (tester) async {
    await pumpPage(tester, const CalendarImportPage(), _narrow);
    await tapKey(tester, 'calimp-read');
    expect(find.textContaining('Paste the calendar first'), findsOneWidget);
    expect(find.byKey(const ValueKey('calimp-file')), findsOneWidget);     // a file can be chosen instead (PDF or Excel)
    expect(backend.sent, isEmpty);
    await readIt(tester, text: 'nothing here');
    expect(find.textContaining('No line has a date in it'), findsOneWidget);
  });

  testWidgets('a school with next year set up chooses the year; the read and the apply are for that year', (tester) async {
    backend.twoYears = true;
    await pumpPage(tester, const CalendarImportPage(), _narrow);
    expect(find.byKey(const ValueKey('calimp-year')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('calimp-year')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('2027-28').last);
    await tester.pumpAndSettle();
    await readIt(tester);
    await see(tester, find.byKey(const ValueKey('calimp-apply')));
    await tapKey(tester, 'calimp-apply');
    await tapKey(tester, 'calimp-confirm-yes');
    expect(backend.queries.map((q) => q['academicYearId']), ['ay_2', 'ay_2'], reason: 'read and apply both name the chosen year');
  });

  testWidgets('a school with one year sees no picker', (tester) async {
    await pumpPage(tester, const CalendarImportPage(), _narrow);
    expect(find.byKey(const ValueKey('calimp-year')), findsNothing);
  });
}
