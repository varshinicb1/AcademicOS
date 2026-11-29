// The macro-scheduler's screens (MS-1 .. MS-9): Planning settings and the
// Macro calendar with its summative exam days dialog. The fake backend
// answers in the server's shapes (curriculum/macro_plan_routes.py) and
// records what the pages send: Save carries the version the edit started
// from and a 409 says to reload; a policy the server lists as provisional is
// labelled so; the plan's months read as teaching / buffer / assessment
// periods with each lesson's subtopics and where it carries over. Every
// layout is checked at 390 and 1280 px.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/macro_calendar_page.dart';
import 'package:academicos/presentation/workspace/planning_settings_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart';

const _narrow = (size: Size(390, 844), textScale: 1.0);
const _wide = (size: Size(1280, 800), textScale: 1.0);

const _defaults = {
  'buffer': {'teach': 5, 'buffer': 1},
  'paCushion': {'revision': 1, 'exam': 1},
  'summative': {'revisionDays': 6, 'examDays': 6},
  'alternation': {'rule': 'occurrence', 'anchor': null},
};

Map<String, dynamic> _settings({int version = 2, bool withConfig = true}) => {
      'grade': 0,
      'inheritedFrom': withConfig ? 0 : null,
      'version': withConfig ? version : 0,
      'config': withConfig
          ? {
              'norms': {'workingDaysPerWeek': 5, 'periodsPerDay': 10, 'periodMinutes': 40},
              'subjects': [
                {'name': 'Mathematics', 'periodsPerWeek': '8', 'dailyCap': 2, 'kind': 'subject'},
                {'name': 'Science', 'periodsPerWeek': '7', 'kind': 'subject'},
                {'name': 'Art', 'periodsPerWeek': '0.5', 'shareGroup': 'arts', 'kind': 'activity'},
              ],
              'shareHosts': {'arts': 'Arts'},
              'paCushion': {'revision': 2, 'exam': 1},
              'summative': {'revisionDays': 5, 'examDays': 6},
              'alternation': {'rule': 'occurrence'},
            }
          : null,
      'provisional': withConfig ? ['buffer'] : <String>[],
      'provisionalDefaults': _defaults,
      'issues': <dynamic>[],
      'weeklyPeriods': withConfig ? 50 : null,
      'allocatedPeriods': withConfig ? '15.5' : null,
      'versions': withConfig
          ? [
              {'version': 1, 'createdBy': 'u_p', 'createdAt': '2026-10-01T08:00:00+00:00', 'sha256': 'a'},
              {'version': 2, 'createdBy': 'u_p', 'createdAt': '2026-10-02T08:00:00+00:00', 'sha256': 'b'},
            ]
          : <dynamic>[],
    };

class _Backend implements HttpClientAdapter {
  final List<(String, String, Map<String, dynamic>, dynamic)> sent = [];
  final rejected = <String>[];
  final gets = <String>[];
  bool withConfig = true;
  ({int status, Object body})? saveAnswer;
  bool hasBook = true;

  static const _json = {Headers.contentTypeHeader: ['application/json']};
  ResponseBody _ok(Object body) => ResponseBody.fromString(jsonEncode(body), 200, headers: _json);
  ResponseBody _err(int status, String detail) =>
      ResponseBody.fromString(jsonEncode({'detail': detail}), status, headers: _json);

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    final path = o.path;
    if (o.method == 'GET') {
      gets.add(path);
    } else {
      sent.add((o.method, path, Map<String, dynamic>.from(o.queryParameters), o.data));
    }
    switch ((o.method, path)) {
      case ('GET', '/curriculum/academic-years'):
        return _ok([{'id': 'ay_1', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31'}]);
      case ('GET', '/curriculum/academic-years/ay_1/sections'):
        return _ok([
          {'id': 'sec_a', 'gradeId': 'g9', 'gradeNumber': 9, 'name': 'A', 'academicYearId': 'ay_1', 'studentCount': 30},
          {'id': 'sec_b', 'gradeId': 'g10', 'gradeNumber': 10, 'name': 'A', 'academicYearId': 'ay_1', 'studentCount': 28},
        ]);
      case ('GET', '/curriculum/macro/settings'):
        return _ok(_settings(withConfig: withConfig));
      case ('POST', '/curriculum/macro/settings/check'):
        return _ok({
          'ok': false,
          'issues': [
            {'level': 'error', 'code': 'over_capacity', 'message': 'the subjects need 52 periods a week; the week has 50',
              'subjects': <String>[]},
            {'level': 'warning', 'code': 'group_of_one', 'message': 'arts has one subject; nothing alternates with Art',
              'subjects': ['art']},
          ],
          'weeklyPeriods': 50, 'allocatedPeriods': '52', 'slots': <String, int>{},
        });
      case ('PUT', '/curriculum/macro/settings'):
        final a = saveAnswer;
        if (a != null) return ResponseBody.fromString(jsonEncode(a.body), a.status, headers: _json);
        return _ok(_settings(version: 3));
      case ('GET', '/curriculum/macro/calendar-summary'):
        return _ok({
          'academicYearId': 'ay_1', 'grade': o.queryParameters['grade'],
          'months': [
            {'month': '2026-04', 'calendarDays': 30, 'weeklyOffs': 8, 'holidays': 2, 'examDays': 0, 'workingDays': 20,
              'teachingDays': 20, 'halfDays': 0, 'compensatoryDays': 0, 'events': 1},
            {'month': '2026-05', 'calendarDays': 31, 'weeklyOffs': 9, 'holidays': 1, 'examDays': 3, 'workingDays': 21,
              'teachingDays': 18, 'halfDays': 1, 'compensatoryDays': 1, 'events': 0},
          ],
          'calendarDays': 61, 'workingDays': 41, 'teachingDays': 38, 'workingDaysPerWeek': 5, 'effectiveWeeks': 7.6,
        });
      case ('GET', '/curriculum/grades/g9/subjects'):
        return _ok([{'id': 'sci9', 'gradeId': 'g9', 'name': 'Science'}]);
      case ('GET', '/curriculum/subjects/sci9/selected-book'):
        if (!hasBook) return _err(404, 'this subject has no book, or several and none chosen: choose its edition first');
        return _ok({'id': 'book_sci9', 'subjectId': 'sci9', 'title': 'Science', 'status': 'ready', 'selected': true});
      case ('GET', '/curriculum/macro/plan'):
        return _ok({
          'bookId': 'book_sci9', 'sectionId': 'sec_a', 'grade': 9, 'configVersion': 2, 'provisional': ['buffer'],
          'periods': 40, 'teachingPeriods': 32, 'bufferPeriods': 6, 'paPeriods': 2, 'periodsNeeded': 36,
          'months': [
            {'month': '2026-04', 'periods': 20, 'teaching': 16, 'buffer': 3, 'paRevision': 1, 'paExam': 0,
              'unusedTeaching': 0, 'lessons': [
                {'lessonId': 'ch_1', 'name': 'Matter in Our Surroundings', 'periods': 10, 'totalPeriods': 10,
                  'firstSubtopic': 'Physical nature of matter', 'lastSubtopic': 'Evaporation', 'continuesFrom': null,
                  'continuesInto': null},
                {'lessonId': 'ch_2', 'name': 'Is Matter Around Us Pure', 'periods': 6, 'totalPeriods': 12,
                  'firstSubtopic': 'Mixtures', 'lastSubtopic': 'Solutions', 'continuesFrom': null,
                  'continuesInto': '2026-05'},
              ]},
            {'month': '2026-05', 'periods': 20, 'teaching': 16, 'buffer': 3, 'paRevision': 0, 'paExam': 1,
              'unusedTeaching': 2, 'lessons': [
                {'lessonId': 'ch_2', 'name': 'Is Matter Around Us Pure', 'periods': 6, 'totalPeriods': 12,
                  'firstSubtopic': 'Separating mixtures', 'lastSubtopic': 'Separating mixtures',
                  'continuesFrom': '2026-04', 'continuesInto': null},
              ]},
          ],
          'shortfall': [{'subtopicId': 'st_9', 'name': 'Atoms and Molecules: Atomic mass', 'periods': 4}],
          'warnings': ['2 teaching periods in May have nothing left to teach'],
          'pace': {'status': 'using_buffer', 'expectedPeriods': 12, 'donePeriods': 10, 'lag': 2, 'bufferPlanned': 6,
            'bufferElapsed': 3, 'bufferRemaining': 4,
            'explanation': '2 periods behind the plan; the buffer still has 4 periods to absorb it.',
            'action': 'Use the next buffer periods to catch up.'},
        });
      case ('POST', '/curriculum/macro/summative-blocks'):
        final b = Map<String, dynamic>.from(o.data as Map);
        return _ok({
          'revision': {'label': '${b['label']} revision', 'start': '2027-02-22', 'end': '2027-03-01'},
          'exam': {'label': b['label'], 'start': '2027-03-02', 'end': '2027-03-09'},
          'applied': b['apply'], 'revisionDays': 6, 'examDays': 6,
        });
    }
    rejected.add('${o.method} $path');
    return _err(404, 'no route ${o.method} $path');
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  useAppFonts();
  late Directory tmp;
  late _Backend backend;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('macro_plan_pages_test_');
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
      print('macro_plan_pages_test: Hive.close() did not return within 10s -- proceeding.');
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

  Future<void> choose(WidgetTester tester, String key, String item) async {
    await tapKey(tester, key);
    await tester.tap(find.text(item).last);
    await tester.pumpAndSettle();
  }

  group('Planning settings', () {
    for (final screen in [_narrow, _wide]) {
      testWidgets('shows the saved settings, the live total and the provisional label (${screen.size.width})',
          (tester) async {
        await pumpPage(tester, const PlanningSettingsPage(), screen);
        expectNoOverflow(tester);
        expect(find.byKey(const ValueKey('macro-row-2')), findsOneWidget, reason: 'one row per saved subject');
        expect(find.text('15.5 of 50 periods a week allocated'), findsOneWidget);
        // The server lists buffer as provisional: labelled, and left off the save.
        await tester.scrollUntilVisible(find.byKey(const ValueKey('macro-policy-buffer')), 200,
            scrollable: find.byType(Scrollable).first);
        expect(find.byKey(const ValueKey('macro-provisional-buffer')), findsOneWidget);
        expect(find.text('Provisional - not yet confirmed by the school'), findsOneWidget);
        expect(find.byKey(const ValueKey('macro-provisional-paCushion')), findsNothing,
            reason: 'the school confirmed its own cushion');
        await tester.scrollUntilVisible(find.byKey(const ValueKey('macro-version-2')), 200,
            scrollable: find.byType(Scrollable).first);
        expect(find.text('Version 2 (current)'), findsOneWidget);
        expect(find.textContaining('u_p'), findsNothing, reason: 'no user id on screen');
        expectNoOverflow(tester);
      });
    }

    testWidgets('the total follows the rows as they are typed, added and removed', (tester) async {
      await pumpPage(tester, const PlanningSettingsPage(), _wide);
      await tapKey(tester, 'macro-add-subject');
      await tester.enterText(find.byKey(const ValueKey('macro-row-3-name')), 'English');
      await tester.enterText(find.byKey(const ValueKey('macro-row-3-periods')), '1/2');
      await tester.pumpAndSettle();
      expect(find.text('16 of 50 periods a week allocated'), findsOneWidget);
      await tapKey(tester, 'macro-row-0-remove');
      expect(find.text('8 of 50 periods a week allocated'), findsOneWidget);
    });

    testWidgets('Check shows the errors apart from the warnings, and saves nothing', (tester) async {
      await pumpPage(tester, const PlanningSettingsPage(), _narrow);
      await tapKey(tester, 'macro-check');
      final (m, path, _, body) = backend.sent.single;
      expect((m, path), ('POST', '/curriculum/macro/settings/check'));
      final config = (body as Map)['config'] as Map;
      expect(config.containsKey('buffer'), isFalse, reason: 'a provisional policy is sent as left out');
      expect(config['paCushion'], {'revision': 2, 'exam': 1});
      expect(config['shareHosts'], {'arts': 'Arts'});
      expect(find.byKey(const ValueKey('macro-check-errors')), findsOneWidget);
      expect(find.textContaining('the subjects need 52 periods a week'), findsOneWidget);
      expect(find.byKey(const ValueKey('macro-check-warnings')), findsOneWidget);
      expectNoOverflow(tester);
    });

    testWidgets('Save sends the version it started from; a 409 says to reload, and Reload does', (tester) async {
      backend.saveAnswer = (status: 409, body: {'detail': 'someone saved this plan\'s settings after you opened them'});
      await pumpPage(tester, const PlanningSettingsPage(), _narrow);
      await tapKey(tester, 'macro-save');
      final (m, path, _, body) = backend.sent.single;
      expect((m, path), ('PUT', '/curriculum/macro/settings'));
      expect((body as Map)['expectedVersion'], 2);
      expect(body['grade'], 0);
      expect(find.byKey(const ValueKey('macro-conflict')), findsOneWidget);
      expect(find.textContaining('Reload to see their version'), findsOneWidget);
      final before = backend.gets.where((g) => g == '/curriculum/macro/settings').length;
      await tapKey(tester, 'macro-reload');
      expect(backend.gets.where((g) => g == '/curriculum/macro/settings').length, before + 1);
      expect(find.byKey(const ValueKey('macro-conflict')), findsNothing);
      expectNoOverflow(tester);
    });

    testWidgets('a 422 lists every reason', (tester) async {
      backend.saveAnswer = (status: 422, body: {'detail': 'Science is listed twice; the subjects need 60 periods'});
      await pumpPage(tester, const PlanningSettingsPage(), _wide);
      await tapKey(tester, 'macro-save');
      expect(find.text('Not saved. Fix these and save again:'), findsOneWidget);
      expect(find.text('• Science is listed twice'), findsOneWidget);
      expect(find.text('• the subjects need 60 periods'), findsOneWidget);
    });

    testWidgets('a good save says which version it is', (tester) async {
      await pumpPage(tester, const PlanningSettingsPage(), _wide);
      await tapKey(tester, 'macro-confirm-buffer');
      expect(find.byKey(const ValueKey('macro-provisional-buffer')), findsNothing);
      await tapKey(tester, 'macro-save');
      final body = backend.sent.single.$4 as Map;
      expect((body['config'] as Map)['buffer'], {'teach': 5, 'buffer': 1}, reason: 'confirmed, so sent');
      expect(find.textContaining('Saved as version 3'), findsOneWidget);
    });

    testWidgets('with no settings, the blank week sets only the norms and invents no subject', (tester) async {
      backend.withConfig = false;
      await pumpPage(tester, const PlanningSettingsPage(), _narrow);
      expect(find.byKey(const ValueKey('macro-no-settings')), findsOneWidget);
      for (final k in ['buffer', 'paCushion', 'summative', 'alternation']) {
        await tester.scrollUntilVisible(find.byKey(ValueKey('macro-policy-$k')), 200,
            scrollable: find.byType(Scrollable).first);
        expect(find.byKey(ValueKey('macro-provisional-$k')), findsOneWidget, reason: '$k is not confirmed');
      }
      await tapKey(tester, 'macro-save');
      expect(backend.sent, isEmpty, reason: 'no week chosen: nothing sent');
      expect(find.textContaining('Choose the working days a week'), findsOneWidget);
      await tapKey(tester, 'macro-blank-week');
      expect(find.byKey(const ValueKey('macro-row-0')), findsNothing);
      expect(find.text('0 of 50 periods a week allocated'), findsOneWidget);
      await tapKey(tester, 'macro-save');
      final body = backend.sent.single.$4 as Map;
      expect(body['expectedVersion'], 0);
      expect((body['config'] as Map)['norms'], {'workingDaysPerWeek': 5, 'periodsPerDay': 10, 'periodMinutes': 40});
      expect((body['config'] as Map)['subjects'], isEmpty);
      expectNoOverflow(tester);
    });
  });

  group('Macro calendar', () {
    for (final screen in [_narrow, _wide]) {
      testWidgets('the months, then a section\'s plan month by month (${screen.size.width})', (tester) async {
        await pumpPage(tester, const MacroCalendarPage(), screen);
        expect(find.byKey(const ValueKey('macro-months')), findsOneWidget);
        expect(find.text('Apr 2026'), findsOneWidget);
        expect(find.text('38 teaching days in the year: 7.6 weeks of 5 working days.'), findsOneWidget);
        await choose(tester, 'macro-section', '9-A');
        await choose(tester, 'macro-subject-sec_a', 'Science');
        expect(find.byKey(const ValueKey('macro-plan-summary')), findsOneWidget);
        expect(find.text('40 periods in the year: 32 teaching, 6 buffer, 2 for assessments. The book needs 36.'),
            findsOneWidget);
        expect(find.byKey(const ValueKey('macro-pace-using_buffer')), findsOneWidget);
        expect(find.text('• Use the next buffer periods to catch up.'), findsOneWidget);
        expect(find.byKey(const ValueKey('macro-plan-provisional')), findsOneWidget);
        expect(find.text('• Buffer periods'), findsOneWidget, reason: 'the policy by its name, not its key');
        expect(find.text('• Atoms and Molecules: Atomic mass (4 periods)'), findsOneWidget);
        await tester.scrollUntilVisible(find.byKey(const ValueKey('macro-month-2026-05')), 200,
            scrollable: find.byType(Scrollable).first);
        expect(find.text('Is Matter Around Us Pure: 6 of 12 periods'), findsNWidgets(2));
        expect(find.text('Mixtures to Solutions'), findsOneWidget);
        expect(find.text('continues into May 2026'), findsOneWidget);
        expect(find.text('continues from Apr 2026'), findsOneWidget);
        expect(find.text('16 teaching · 3 buffer · 1 assessment · 2 unused'), findsOneWidget);
        final plan = backend.gets.where((g) => g == '/curriculum/macro/plan');
        expect(plan, hasLength(1));
        expectNoOverflow(tester);
      });
    }

    testWidgets('a subject with no chosen book says what to do', (tester) async {
      backend.hasBook = false;
      await pumpPage(tester, const MacroCalendarPage(), _narrow);
      await choose(tester, 'macro-section', '9-A');
      await choose(tester, 'macro-subject-sec_a', 'Science');
      expect(find.byKey(const ValueKey('macro-plan-no-book')), findsOneWidget);
      expect(backend.gets, isNot(contains('/curriculum/macro/plan')));
    });

    testWidgets('summative exam days: preview, then apply after a confirmation', (tester) async {
      await pumpPage(tester, const MacroCalendarPage(), _narrow);
      await tapKey(tester, 'macro-summative-open');
      expect(find.byKey(const ValueKey('macro-summative')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('macro-summative-preview-run')));
      await tester.pumpAndSettle();
      expect(backend.sent, isEmpty, reason: 'no name or day yet: nothing sent');
      expect(find.byKey(const ValueKey('macro-summative-error')), findsOneWidget);

      await tester.enterText(find.byKey(const ValueKey('macro-summative-label')), 'Half-yearly');
      await tester.tap(find.byKey(const ValueKey('macro-summative-start')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('macro-summative-grade-10')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('macro-summative-preview-run')));
      await tester.pumpAndSettle();
      final preview = backend.sent.single.$4 as Map;
      expect(preview['apply'], false);
      expect(preview['label'], 'Half-yearly');
      expect(preview['grades'], [10]);
      expect(find.byKey(const ValueKey('macro-summative-preview')), findsOneWidget);
      expect(find.text('• Exam: 2 Mar 2027 to 9 Mar 2027 (6 working days).'), findsOneWidget);
      expectNoOverflow(tester);

      await tester.tap(find.byKey(const ValueKey('macro-summative-apply')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('macro-summative-confirm')), findsOneWidget);
      expect(find.textContaining('These days stop teaching for class 10'), findsOneWidget);
      final summaries = backend.gets.where((g) => g == '/curriculum/macro/calendar-summary').length;
      await tester.tap(find.byKey(const ValueKey('macro-summative-confirm-yes')));
      await tester.pumpAndSettle();
      expect(backend.sent, hasLength(2));
      expect((backend.sent.last.$4 as Map)['apply'], true);
      expect(find.byKey(const ValueKey('macro-summative')), findsNothing, reason: 'the dialog closes once applied');
      expect(backend.gets.where((g) => g == '/curriculum/macro/calendar-summary').length, summaries + 1,
          reason: 'the months are read again');
    });
  });
}
