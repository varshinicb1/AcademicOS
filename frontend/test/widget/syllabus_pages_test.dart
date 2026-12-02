// The syllabus screens (MS-9 .. MS-17): a teacher's My syllabus (pace,
// recalculation, the month roadmap, subtopic sign-off, the locked exam
// syllabus), the exam syllabus a principal or exams admin drafts, locks and
// reopens, and the class completion a student sees. The fake backend answers
// in the server's shapes (curriculum/syllabus_routes.py) and records what
// the pages send: each sign-off carries a fresh opId and the version it
// started from, a retry of the same action resends the same opId, a 409 says
// to reload, Deferred needs a reason, and no draft scope reaches a student.
// Every layout is checked at 390 and 1280 px.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/class_syllabus_view.dart';
import 'package:academicos/presentation/workspace/exam_syllabus_page.dart';
import 'package:academicos/presentation/workspace/my_syllabus_page.dart';
import 'package:academicos/presentation/workspace/ops_api.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart';

const _narrow = (size: Size(390, 844), textScale: 1.0);
const _wide = (size: Size(1280, 800), textScale: 1.0);

Map<String, dynamic> _sub(String id, String name, String chapter, String status, {int version = 0, String? reason}) =>
    {'subtopicId': id, 'name': name, 'chapterId': chapter, 'status': status, 'periodsUsed': 0,
      'periodsEstimated': 2, 'taughtOn': null, 'reason': reason, 'version': version, 'updatedBy': 't_1',
      'updatedAt': null};

Map<String, dynamic> _lock(String id, String status, {List<String> chapters = const ['ch_1'], String? section}) => {
      'id': id, 'lineageId': 'ln_1', 'version': 1, 'label': status == 'draft' ? 'Unit test 2' : 'Half-yearly',
      'grade': 9, 'subjectId': 'sci9', 'subject': 'Science', 'bookId': 'book_sci9', 'sectionId': section,
      'examId': null, 'cutoffDate': '2026-09-30', 'basis': 'completed', 'status': status, 'chapterIds': chapters,
      'chapters': <dynamic>[], 'partialChapters': <dynamic>[], 'sha256': null, 'createdBy': 'p_1',
      'createdAt': '2026-09-01T08:00:00+00:00', 'lockedBy': status == 'locked' ? 'p_1' : null,
      'lockedAt': status == 'locked' ? '2026-10-01T08:00:00+00:00' : null, 'unlockedBy': null, 'unlockedAt': null,
      'unlockReason': null,
    };

class _Backend implements HttpClientAdapter {
  final List<(String, String, Map<String, dynamic>, dynamic)> sent = [];
  final rejected = <String>[];
  final gets = <String>[];

  /// What the next sign-off saves answer, in turn; an empty queue saves.
  final List<int> putAnswers = [];
  String chapterOneStatus = 'in_progress';
  bool madeNew = false;
  bool reopened = false;

  static const _json = {Headers.contentTypeHeader: ['application/json']};
  ResponseBody _ok(Object body) => ResponseBody.fromString(jsonEncode(body), 200, headers: _json);
  ResponseBody _err(int status, String detail) =>
      ResponseBody.fromString(jsonEncode({'detail': detail}), status, headers: _json);

  Map<String, dynamic> get _progress => {
        'bookId': 'book_sci9', 'sectionId': 'sec_a',
        'subtopics': [
          _sub('st_1', 'States of matter', 'ch_1', 'completed', version: 2),
          _sub('st_2', 'Evaporation', 'ch_1', 'in_progress', version: 1),
          _sub('st_3', 'Mixtures', 'ch_2', 'not_started'),
          _sub('st_4', 'Solutions', 'ch_2', 'deferred', version: 1, reason: 'Lab closed for repairs'),
        ],
        'chapters': [
          {'chapterId': 'ch_1', 'name': 'Matter in Our Surroundings', 'subtopics': 2, 'completed': 1,
            'status': chapterOneStatus},
          {'chapterId': 'ch_2', 'name': 'Is Matter Around Us Pure', 'subtopics': 2, 'completed': 0,
            'status': 'not_started'},
        ],
        'completedSubtopics': 1, 'totalSubtopics': 4,
      };

  Map<String, dynamic> _lockDetail(String id) {
    final status = id == 'lk_draft' ? 'draft' : (id == 'lk_new' ? 'draft' : 'locked');
    return {
      ..._lock(id, status),
      'chapters': [
        {'chapterId': 'ch_1', 'name': 'Matter in Our Surroundings', 'bankChapterId': 'matter', 'subtopics': 2,
          'completed': 2, 'plannedByCutoff': 2, 'inScope': true},
        {'chapterId': 'ch_2', 'name': 'Is Matter Around Us Pure', 'bankChapterId': 'pure', 'subtopics': 2,
          'completed': 1, 'plannedByCutoff': 2, 'inScope': false},
        {'chapterId': 'ch_3', 'name': 'Atoms and Molecules', 'bankChapterId': 'atoms', 'subtopics': 3,
          'completed': 3, 'plannedByCutoff': 3, 'inScope': true},
      ],
      'chapterIds': ['ch_1', 'ch_3'],
      'partialChapters': ['ch_2'],
    };
  }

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
          {'id': 'sec_a', 'gradeId': 'g9', 'gradeNumber': 9, 'name': 'A', 'academicYearId': 'ay_1'},
          {'id': 'sec_b', 'gradeId': 'g9', 'gradeNumber': 9, 'name': 'B', 'academicYearId': 'ay_1'},
        ]);
      case ('GET', '/curriculum/grades/g9/subjects'):
        return _ok([{'id': 'sci9', 'gradeId': 'g9', 'name': 'Science'}]);
      case ('GET', '/curriculum/academic-years/ay_1/allocations'):
        return _ok([
          {'sectionId': 'sec_a', 'subjectId': 'sci9', 'teacherId': 't_1', 'periodsPerWeek': 6},
          {'sectionId': 'sec_b', 'subjectId': 'sci9', 'teacherId': 't_2', 'periodsPerWeek': 6},
        ]);
      case ('GET', '/curriculum/subjects/sci9/selected-book'):
        return _ok({'id': 'book_sci9', 'subjectId': 'sci9', 'title': 'Science', 'status': 'ready', 'selected': true});
      case ('GET', '/curriculum/macro/plan'):
        return _ok({
          'bookId': 'book_sci9', 'sectionId': 'sec_a', 'grade': 9, 'configVersion': 2, 'provisional': <String>[],
          'periods': 40, 'teachingPeriods': 32, 'bufferPeriods': 6, 'paPeriods': 2, 'periodsNeeded': 36,
          'months': [
            {'month': '2026-10', 'periods': 20, 'teaching': 16, 'buffer': 3, 'paRevision': 1, 'paExam': 0,
              'unusedTeaching': 0, 'lessons': [
                {'lessonId': 'ch_2', 'name': 'Is Matter Around Us Pure', 'periods': 6, 'totalPeriods': 12,
                  'firstSubtopic': 'Mixtures', 'lastSubtopic': 'Solutions', 'continuesFrom': null,
                  'continuesInto': '2026-11'},
              ]},
          ],
          'shortfall': <dynamic>[], 'warnings': <dynamic>[],
          'pace': {'status': 'behind', 'expectedPeriods': 20, 'donePeriods': 10, 'lag': 10, 'bufferPlanned': 6,
            'bufferElapsed': 3, 'bufferRemaining': 3,
            'explanation': '10 periods behind the plan; the buffer has only 3 periods left.',
            'action': 'Recalculate the plan, or ask for extra periods.'},
        });
      case ('GET', '/curriculum/syllabus/progress'):
        return _ok(_progress);
      case ('PUT', '/curriculum/syllabus/progress'):
        final answer = putAnswers.isEmpty ? 200 : putAnswers.removeAt(0);
        if (answer == 409) {
          return _err(409, 'this subtopic was updated by someone else after you opened it; reload to see the change');
        }
        if (answer == 0) throw DioException.connectionError(requestOptions: o, reason: 'no signal');
        if (answer != 200) return _err(answer, 'the server could not save just now; try again');
        final b = Map<String, dynamic>.from(o.data as Map);
        return _ok({'progress': _sub('${b['subtopicId']}', 'Evaporation', 'ch_1', '${b['status']}', version: 2),
          'applied': true, 'chapterCompleted': null});
      case ('POST', '/curriculum/syllabus/recalculate'):
        return _ok({'lessonsCreated': 7, 'lessonsKept': 3, 'subtopicsUnscheduled': ['st_9'], 'subtopicsCompressed': 0,
          'lastScheduledDate': '2027-02-26', 'warning': null,
          'pace': {'status': 'on_track', 'expectedPeriods': 0, 'donePeriods': 0, 'lag': 0, 'bufferPlanned': 0,
            'bufferElapsed': 0, 'bufferRemaining': 0, 'explanation': 'On the new plan.', 'action': null}});
      case ('GET', '/curriculum/syllabus/locks'):
        return _ok([
          _lock('lk_locked', reopened ? 'superseded' : 'locked', chapters: ['ch_1']),
          if (madeNew) _lock('lk_new', 'draft'),
          _lock('lk_draft', 'draft', chapters: ['ch_1', 'ch_2']),
          _lock('lk_other', 'locked', chapters: ['ch_2'], section: 'sec_b'),
        ]);
      case ('GET', '/curriculum/syllabus/locks/lk_draft'):
        return _ok(_lockDetail('lk_draft'));
      case ('GET', '/curriculum/syllabus/locks/lk_locked'):
        return _ok(_lockDetail('lk_locked'));
      case ('GET', '/curriculum/syllabus/locks/lk_new'):
        return _ok(_lockDetail('lk_new'));
      case ('GET', '/curriculum/syllabus/locks/lk_other'):
        return _ok(_lockDetail('lk_other'));
      case ('POST', '/curriculum/syllabus/locks'):
        madeNew = true;
        return _ok(_lock('lk_new', 'draft'));
      case ('PUT', '/curriculum/syllabus/locks/lk_draft'):
        return _ok(_lockDetail('lk_draft'));
      case ('POST', '/curriculum/syllabus/locks/lk_draft/lock'):
        return _ok({..._lockDetail('lk_draft'), 'status': 'locked'});
      case ('POST', '/curriculum/syllabus/locks/lk_locked/unlock'):
        madeNew = reopened = true;
        return _ok({..._lockDetail('lk_new'), 'id': 'lk_new'});
      case ('GET', '/curriculum/syllabus/class-tracker'):
        return _ok({
          'sectionId': 'sec_a', 'section': 'A', 'grade': 9,
          'measure': 'class completion: what the class has been taught, not what a student has mastered',
          'books': [
            {'bookId': 'book_sci9', 'subject': 'Science', 'completedSubtopics': 1, 'totalSubtopics': 4, 'percent': 25,
              'chapters': _progress['chapters']},
          ],
          // A draft never comes from the server here; the page must not show one even if it did.
          'lockedScopes': [_lock('lk_locked', 'locked'), _lock('lk_draft', 'draft')],
        });
    }
    rejected.add('${o.method} $path');
    return _err(404, 'no route ${o.method} $path');
  }

  @override
  void close({bool force = false}) {}

  List<Map<String, dynamic>> get puts => [
        for (final s in sent)
          if (s.$1 == 'PUT' && s.$2 == '/curriculum/syllabus/progress') Map<String, dynamic>.from(s.$4 as Map),
      ];
}

void main() {
  useAppFonts();
  late Directory tmp;
  late _Backend backend;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('syllabus_pages_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  void signIn(String role, String id) =>
      LocalStore.instance.authUser = {'id': id, 'schoolId': 'school_1', 'role': role, 'name': 'Test'};

  setUp(() {
    backend = _Backend();
    LocalStore.instance.box.delete('ops_queue:t_1');
    Ops.pending.value = 0;
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = backend);
    signIn('teacher', 't_1');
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
      print('syllabus_pages_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // Windows may still hold the box file; a leaked temp dir is harmless.
    }
  });

  Future<void> show(WidgetTester tester, Finder target) async {
    await tester.scrollUntilVisible(target, 200, scrollable: find.byType(Scrollable).first);
    await tester.pumpAndSettle();
  }

  Future<void> tapKey(WidgetTester tester, String key) async {
    final target = find.byKey(ValueKey(key));
    await show(tester, target);
    await tester.tap(target);
    await tester.pumpAndSettle();
  }

  Future<void> pick(WidgetTester tester, String subtopic, String label) async {
    await tapKey(tester, 'syl-status-$subtopic');
    await tester.tap(find.text(label).last);
    await tester.pumpAndSettle();
  }

  void expectNoIds(WidgetTester tester) {
    for (final id in ['t_1', 'p_1', 'st_1', 'ch_1', 'book_sci9', 'lk_locked', 'sec_a', 'op_']) {
      expect(find.textContaining(id), findsNothing, reason: 'no internal id ($id) on screen');
    }
  }

  group('My syllabus (teacher)', () {
    for (final screen in [_narrow, _wide]) {
      testWidgets('pace, the months, sign-off by chapter and the locked exam syllabus (${screen.size.width})',
          (tester) async {
        await pumpPage(tester, const MySyllabusPage(), screen);
        expectNoOverflow(tester);
        expect(find.text('9-A · Science'), findsOneWidget, reason: 'only the teacher\'s own class, opened first');
        expect(find.text('9-B · Science'), findsNothing);
        expect(find.byKey(const ValueKey('macro-pace-behind')), findsOneWidget);
        expect(find.text('• Recalculate the plan, or ask for extra periods.'), findsOneWidget);
        await show(tester, find.byKey(const ValueKey('macro-month-2026-10')));
        expect(find.text('Is Matter Around Us Pure: 6 of 12 periods'), findsOneWidget);
        await show(tester, find.byKey(const ValueKey('syl-total')));
        expect(find.text('1 of 4 subtopics done'), findsOneWidget);
        // The chapter under way is open; the other is folded.
        expect(find.byKey(const ValueKey('syl-status-st_2')), findsOneWidget);
        expect(find.byKey(const ValueKey('syl-status-st_3')), findsNothing);
        await show(tester, find.byKey(const ValueKey('syl-scope-lk_locked')));
        expect(find.text('Half-yearly · Science'), findsOneWidget);
        expect(find.byKey(const ValueKey('syl-scope-lk_draft')), findsNothing, reason: 'a draft is not the syllabus');
        expect(find.byKey(const ValueKey('syl-scope-lk_other')), findsNothing, reason: 'another section\'s scope');
        expect(find.text('• Matter in Our Surroundings'), findsOneWidget, reason: 'the scope\'s chapters by name');
        final query = backend.sent.isEmpty ? null : backend.sent;
        expect(query, isNull, reason: 'opening the page changes nothing');
        expectNoIds(tester);
        expectNoOverflow(tester);
      });
    }

    testWidgets('a sign-off sends a fresh opId and the version it started from', (tester) async {
      await pumpPage(tester, const MySyllabusPage(), _narrow);
      final before = backend.gets.where((g) => g == '/curriculum/syllabus/progress').length;
      await pick(tester, 'st_2', 'Done');
      final b = backend.puts.single;
      expect(b['sectionId'], 'sec_a');
      expect(b['subtopicId'], 'st_2');
      expect(b['status'], 'completed');
      expect(b['expectedVersion'], 1);
      expect('${b['opId']}'.length, greaterThanOrEqualTo(8));
      expect(backend.gets.where((g) => g == '/curriculum/syllabus/progress').length, before + 1,
          reason: 'the sign-off is read again after the save');
      await pick(tester, 'st_1', 'Partly done');
      expect(backend.puts, hasLength(2));
      expect(backend.puts.last['opId'], isNot(backend.puts.first['opId']), reason: 'a new action, a new opId');
      expect(backend.puts.last['expectedVersion'], 2);
    });

    testWidgets('Deferred asks for a reason; none, nothing is sent', (tester) async {
      await pumpPage(tester, const MySyllabusPage(), _narrow);
      await pick(tester, 'st_2', 'Deferred');
      expect(find.byKey(const ValueKey('syl-defer')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('syl-defer-save')));
      await tester.pumpAndSettle();
      expect(backend.puts, isEmpty, reason: 'no reason: nothing sent');
      expect(find.text('Say why, so the principal and the next teacher know.'), findsOneWidget);
      expectNoOverflow(tester);
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(backend.puts, isEmpty);
      expect(find.descendant(of: find.byKey(const ValueKey('syl-status-st_2')), matching: find.text('In progress')),
          findsOneWidget, reason: 'cancelled: the saved status shows again');

      await pick(tester, 'st_2', 'Deferred');
      await tester.enterText(find.byKey(const ValueKey('syl-defer-reason')), '  Taught with chapter 3  ');
      await tester.tap(find.byKey(const ValueKey('syl-defer-save')));
      await tester.pumpAndSettle();
      final b = backend.puts.single;
      expect(b['status'], 'deferred');
      expect(b['reason'], 'Taught with chapter 3');
    });

    testWidgets('a 409 says to reload, and Reload reads the sign-off again', (tester) async {
      backend.putAnswers.add(409);
      await pumpPage(tester, const MySyllabusPage(), _narrow);
      await pick(tester, 'st_2', 'Done');
      expect(find.byKey(const ValueKey('syl-conflict')), findsOneWidget);
      expect(find.textContaining('Reload to see their change'), findsOneWidget);
      expect(find.descendant(of: find.byKey(const ValueKey('syl-status-st_2')), matching: find.text('In progress')),
          findsOneWidget, reason: 'the refused change is not shown as saved');
      final before = backend.gets.where((g) => g == '/curriculum/syllabus/progress').length;
      await tapKey(tester, 'syl-reload');
      expect(backend.gets.where((g) => g == '/curriculum/syllabus/progress').length, before + 1);
      expect(find.byKey(const ValueKey('syl-conflict')), findsNothing);
      expectNoOverflow(tester);
    });

    testWidgets('a sign-off made with no signal waits on the phone, shows as waiting, and is sent on return (MS-13)',
        (tester) async {
      backend.putAnswers.add(0);
      await pumpPage(tester, const MySyllabusPage(), _narrow);
      await pick(tester, 'st_2', 'Done');
      expect(find.byKey(const ValueKey('syl-failed-st_2')), findsNothing, reason: 'waiting is not failing');
      expect(find.byKey(const ValueKey('syl-waiting-st_2')), findsOneWidget);
      expect(find.text('Waiting to send: saved on this phone'), findsOneWidget);
      expect(find.descendant(of: find.byKey(const ValueKey('syl-status-st_2')), matching: find.text('Done')),
          findsOneWidget, reason: 'the row shows what the teacher chose');
      expect(Ops.pending.value, 1);
      final opId = backend.puts.single['opId'];
      await tester.runAsync(Ops.flush);                         // the connection is back
      expect(Ops.pending.value, 0);
      expect(backend.puts, hasLength(2));
      expect(backend.puts.last['opId'], opId, reason: 'the same action, so the server applies it once');
      expectNoOverflow(tester);
    });

    testWidgets('Try again after a failed save resends the same opId', (tester) async {
      backend.putAnswers.addAll([500, 500]);
      await pumpPage(tester, const MySyllabusPage(), _wide);
      await pick(tester, 'st_2', 'Done');
      expect(find.byKey(const ValueKey('syl-failed-st_2')), findsOneWidget);
      await tapKey(tester, 'syl-retry-st_2');
      expect(find.byKey(const ValueKey('syl-failed-st_2')), findsOneWidget, reason: 'the 500 is shown too');
      await tapKey(tester, 'syl-retry-st_2');
      expect(find.byKey(const ValueKey('syl-failed-st_2')), findsNothing);
      final ops = [for (final b in backend.puts) b['opId']];
      expect(ops, hasLength(3));
      expect(ops.toSet(), hasLength(1), reason: 'one action, one opId, however often it is sent');
      await pick(tester, 'st_1', 'In progress');
      expect(backend.puts.last['opId'], isNot(ops.first), reason: 'the next action has its own');
    });

    testWidgets('Recalculate my plan asks first, then shows what it did', (tester) async {
      await pumpPage(tester, const MySyllabusPage(), _narrow);
      await tapKey(tester, 'syl-recalc');
      expect(find.byKey(const ValueKey('syl-recalc-confirm')), findsOneWidget);
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(backend.sent, isEmpty);
      final plans = backend.gets.where((g) => g == '/curriculum/macro/plan').length;
      await tapKey(tester, 'syl-recalc');
      await tester.tap(find.byKey(const ValueKey('syl-recalc-yes')));
      await tester.pumpAndSettle();
      final (m, path, _, body) = backend.sent.single;
      expect((m, path), ('POST', '/curriculum/syllabus/recalculate'));
      expect(body, {'bookId': 'book_sci9', 'sectionId': 'sec_a'});
      expect(find.text('Plan recalculated: 7 lessons laid from today, 3 kept.'), findsOneWidget);
      expect(find.textContaining('1 subtopics do not fit'), findsOneWidget);
      expect(backend.gets.where((g) => g == '/curriculum/macro/plan').length, plans + 1, reason: 'the plan is read again');
      expectNoOverflow(tester);
    });
  });

  group('Exam syllabus (principal)', () {
    setUp(() => signIn('principal', 'p_1'));

    for (final screen in [_narrow, _wide]) {
      testWidgets('the scopes, and a draft in full with its partly taught chapters (${screen.size.width})',
          (tester) async {
        await pumpPage(tester, const ExamSyllabusPage(), screen);
        expectNoOverflow(tester);
        expect(find.byKey(const ValueKey('xs-scope-lk_draft')), findsOneWidget);
        expect(find.byKey(const ValueKey('xs-scope-lk_locked')), findsOneWidget);
        expect(find.text('Draft'), findsOneWidget);
        await tapKey(tester, 'xs-open-lk_draft');
        await show(tester, find.byKey(const ValueKey('xs-ch-ch_3')));
        expect(find.text('2 of 2 done, 2 planned by the cutoff'), findsOneWidget);
        expect(find.text('1 of 2 done, 2 planned by the cutoff'), findsOneWidget);
        expect(find.byKey(const ValueKey('xs-partial')), findsOneWidget);
        expect(find.text('• Is Matter Around Us Pure'), findsOneWidget);
        expectNoIds(tester);
        expectNoOverflow(tester);
      });
    }

    testWidgets('a draft\'s chapters are edited, saved, then locked after a confirmation', (tester) async {
      await pumpPage(tester, const ExamSyllabusPage(), _narrow);
      await tapKey(tester, 'xs-open-lk_draft');
      await tapKey(tester, 'xs-ch-ch_2');
      final lock = tester.widget<ButtonStyleButton>(find.byKey(const ValueKey('xs-lock')));
      expect(lock.onPressed, isNull, reason: 'unsaved chapters: save first');
      await tapKey(tester, 'xs-save');
      final (m, path, _, body) = backend.sent.single;
      expect((m, path), ('PUT', '/curriculum/syllabus/locks/lk_draft'));
      expect(body, {'chapterIds': ['ch_1', 'ch_2', 'ch_3']}, reason: 'in the book\'s order');
      await tapKey(tester, 'xs-lock');
      expect(find.byKey(const ValueKey('xs-lock-confirm')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('xs-lock-yes')));
      await tester.pumpAndSettle();
      expect(backend.sent.last.$2, '/curriculum/syllabus/locks/lk_draft/lock');
    });

    testWidgets('Reopen needs a reason', (tester) async {
      await pumpPage(tester, const ExamSyllabusPage(), _narrow);
      await tapKey(tester, 'xs-open-lk_locked');
      expect(find.byKey(const ValueKey('xs-ch-ch_1')), findsOneWidget);
      final box = tester.widget<CheckboxListTile>(find.byKey(const ValueKey('xs-ch-ch_1')));
      expect(box.onChanged, isNull, reason: 'a locked scope is read-only');
      await tapKey(tester, 'xs-reopen');
      await tester.tap(find.byKey(const ValueKey('xs-reopen-yes')));
      await tester.pumpAndSettle();
      expect(backend.sent, isEmpty, reason: 'no reason: nothing sent');
      expect(find.text('Say why in a few words; it is kept with the locked version.'), findsOneWidget);
      await tester.enterText(find.byKey(const ValueKey('xs-reopen-reason')), 'Chapter 3 moved to the final exam');
      await tester.tap(find.byKey(const ValueKey('xs-reopen-yes')));
      await tester.pumpAndSettle();
      final (m, path, _, body) = backend.sent.single;
      expect((m, path), ('POST', '/curriculum/syllabus/locks/lk_locked/unlock'));
      expect(body, {'reason': 'Chapter 3 moved to the final exam'});
      expect(find.byKey(const ValueKey('xs-detail-lk_new')), findsOneWidget, reason: 'the new draft opens');
    });

    testWidgets('a new draft: name, class, subject, cutoff and basis', (tester) async {
      await pumpPage(tester, const ExamSyllabusPage(), _narrow);
      await tapKey(tester, 'xs-new');
      await tester.tap(find.byKey(const ValueKey('xs-create')));
      await tester.pumpAndSettle();
      expect(backend.sent, isEmpty);
      expect(find.byKey(const ValueKey('xs-new-error')), findsOneWidget);
      await tester.enterText(find.byKey(const ValueKey('xs-label')), 'Half-yearly');
      await tester.tap(find.byKey(const ValueKey('xs-grade')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Class 9').last);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('xs-subject-9')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Science').last);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('xs-section-9')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('9-B').last);
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const ValueKey('xs-cutoff')));
      await tester.tap(find.byKey(const ValueKey('xs-cutoff')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('OK'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byKey(const ValueKey('xs-basis-planned')));
      await tester.tap(find.byKey(const ValueKey('xs-basis-planned')));
      await tester.pumpAndSettle();
      expectNoOverflow(tester);
      await tester.tap(find.byKey(const ValueKey('xs-create')));
      await tester.pumpAndSettle();
      final (m, path, _, body) = backend.sent.single;
      expect((m, path), ('POST', '/curriculum/syllabus/locks'));
      final b = body as Map;
      expect(b['label'], 'Half-yearly');
      expect(b['bookId'], 'book_sci9');
      expect(b['sectionId'], 'sec_b');
      expect(b['basis'], 'planned');
      expect('${b['cutoffDate']}', matches(RegExp(r'^\d{4}-\d{2}-\d{2}$')));
      expect(find.byKey(const ValueKey('xs-new-dialog')), findsNothing);
      expect(find.byKey(const ValueKey('xs-detail-lk_new')), findsOneWidget, reason: 'the new draft opens');
    });
  });

  group('Syllabus (student)', () {
    setUp(() => signIn('student', 's_1'));

    for (final screen in [_narrow, _wide]) {
      testWidgets('class completion, said as such, and only the locked exam syllabus (${screen.size.width})',
          (tester) async {
        await pumpPage(tester, const MySyllabusProgressPage(), screen);
        expectNoOverflow(tester);
        expect(find.text('Class completion: what the class has been taught, not what you have mastered'),
            findsOneWidget);
        expect(find.text('25% taught'), findsOneWidget);
        expect(find.byKey(const ValueKey('syl-scope-lk_locked')), findsOneWidget);
        expect(find.byKey(const ValueKey('syl-scope-lk_draft')), findsNothing, reason: 'drafts never reach a student');
        expect(find.text('Unit test 2 · Science'), findsNothing);
        final tracker = backend.gets.where((g) => g == '/curriculum/syllabus/class-tracker');
        expect(tracker, hasLength(1));
        await tester.tap(find.text('Science').first);
        await tester.pumpAndSettle();
        expect(find.text('Matter in Our Surroundings'), findsWidgets);
        expect(find.text('In progress'), findsOneWidget);
        expectNoIds(tester);
        expectNoOverflow(tester);
      });
    }
  });
}
