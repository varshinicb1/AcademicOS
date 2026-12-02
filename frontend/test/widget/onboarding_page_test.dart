// ONB-1 / ONB-2: the school onboarding wizard and its upload panel, against a fake server that answers in
// the server's shapes (operations/onboarding_routes.py) and records what was sent.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/onboarding_page.dart';
import 'package:academicos/presentation/workspace/onboarding_upload.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:go_router/go_router.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart';

class _Server implements HttpClientAdapter {
  final List<(String, String, Object?)> sent = [];
  bool refuseSchool = false;
  bool ready = false;
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  Map<String, dynamic> get overview => {
        'sections': [
          {
            'key': 'school', 'title': 'About your school', 'titleHi': 'आपके स्कूल के बारे में',
            'intro': 'These appear on every paper.', 'uploads': <String>[], 'action': null, 'link': null,
            'answers': <String, dynamic>{}, 'version': 0, 'status': 'todo', 'items': [_item('school.name', 'School name', false)],
            'fields': [
              _field('name', 'School name', 'text', required: true),
              _field('board', 'Board', 'choice', required: true, choices: [['cbse', 'CBSE'], ['icse', 'ICSE / ISC'], ['other', 'Other']], dflt: 'cbse'),
              {..._field('board_other', 'Name of the board', 'text'), 'showIf': ['board', 'other']},
            ],
          },
          {
            'key': 'people', 'title': 'Teachers, students and parents', 'titleHi': 'शिक्षक', 'intro': 'Upload a spreadsheet for each.',
            'uploads': ['students'], 'action': null, 'link': null, 'answers': <String, dynamic>{}, 'version': 0, 'status': 'todo',
            'items': <Object>[], 'fields': <Object>[],
          },
          {
            'key': 'launch', 'title': 'Check and go live', 'titleHi': 'जाँचें', 'intro': 'Everything below must be green.',
            'uploads': <String>[], 'action': null, 'link': null, 'answers': <String, dynamic>{}, 'version': 0, 'status': 'info',
            'items': <Object>[], 'fields': <Object>[],
          },
        ],
        'items': [
          _item('school.name', 'School name', ready),
          _item('school.logo', 'Logo', false, level: 'recommended'),
          _item('operator.sms', 'SMS gateway switched on', false, level: 'optional', owner: 'operator'),
        ],
        'percent': ready ? 100 : 12, 'readyToLaunch': ready, 'blockers': ready ? <String>[] : ['school.name'], 'next': 'school.name',
        'launchedAt': null,
        'uploads': <Object>[],
      };

  static Map<String, dynamic> _item(String key, String title, bool done, {String level = 'required', String owner = 'school'}) =>
      {'key': key, 'section': 'school', 'title': title, 'level': level, 'done': done, 'skipped': false,
        'detail': done ? 'Done' : 'Not yet', 'owner': owner, 'fix': 'school'};

  static Map<String, dynamic> _field(String key, String label, String type,
          {bool required = false, List<List<String>> choices = const [], Object? dflt}) =>
      {'key': key, 'label': label, 'type': type, 'required': required, 'help': '', 'patternHint': '', 'maxLength': 120,
        'choices': [for (final c in choices) {'value': c[0], 'label': c[1]}], 'default': dflt, 'showIf': null};

  Map<String, dynamic> preview({bool errors = true}) => {
        'upload': {'id': 'u1', 'kind': 'students', 'filename': 'class10.xlsx', 'size': 100, 'contentType': 'x', 'status': errors ? 'has_errors' : 'ready',
          'scanned': 'structural', 'notes': <String>[], 'counts': <String, dynamic>{}, 'appliedTotal': 0, 'lastRun': <String, dynamic>{},
          'filePresent': true, 'createdAt': 'a', 'updatedAt': 'a', 'duplicate': true},
        'columns': ['name', 'email', 'grade', 'section'], 'renamed': ["read column 'Class' as 'grade'"], 'ignored': ["column 'Mobile' was not used"],
        'notes': <String>[], 'problems': <String>[], 'counts': {'ok': 2, 'skip': 1, 'error': errors ? 1 : 0},
        'rows': [
          {'row': 3, 'status': 'error', 'message': 'there is no section 10-Z this year; import sections first', 'cells': {'name': 'Zed', 'email': 'zed@x.org'}},
          {'row': 2, 'status': 'ok', 'message': 'invite Nina as a student of 10-B', 'cells': {'name': 'Nina', 'email': 'nina@x.org'}},
        ],
        'truncated': false, 'canApply': !errors, 'canApplyValidRows': errors,
      };

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    Object? data;
    if (o.data != null) data = o.data;
    sent.add((o.method, o.path, data));
    Object? answer;
    var status = 200;
    switch ((o.method, o.path)) {
      case ('GET', '/admin/onboarding'):
        answer = overview;
      case ('GET', '/admin/onboarding/kinds'):
        answer = [
          {'key': 'students', 'title': 'Students', 'help': 'One row per student.', 'kind': 'sheet', 'columns': ['name', 'email', 'grade', 'section'],
            'requiredColumns': ['email'], 'example': <String>[], 'accepts': ['csv', 'xlsx'], 'maxBytes': 2000000, 'needs': ['sections']},
        ];
      case ('PUT', '/admin/onboarding/sections/school'):
        if (refuseSchool) {
          status = 422;
          answer = {'detail': {'message': 'some answers need another look', 'fields': {'name': 'School name: that is the template\'s placeholder'}}};
        } else {
          answer = {'version': 1, 'answers': <String, dynamic>{}};
        }
      case ('POST', '/admin/onboarding/uploads/u1/preview'):
        answer = preview();
      case ('POST', '/admin/onboarding/uploads/u1/apply'):
        answer = {
          'upload': preview()['upload'], 'applied': 2, 'failed': <Object>[], 'leftWithErrors': 1, 'finished': false,
          'invites': [{'row': 2, 'name': 'Nina', 'email': 'nina@x.org', 'code': 'CODE1'}],
        };
      default:
        status = 404;
        answer = {'detail': 'not found'};
    }
    return ResponseBody.fromString(jsonEncode(answer), status, headers: _json);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  useAppFonts();
  late Directory tmp;
  late _Server server;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('onboarding_page_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    server = _Server();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = server);
    LocalStore.instance.authUser = {'id': 'p_1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Farida Khan'};
  });

  tearDown(() async {
    LocalStore.instance.clearAuth();
    await GetIt.instance.reset();
  });

  tearDownAll(() async {
    try {
      await Hive.close().timeout(const Duration(seconds: 10));
    } on TimeoutException {
      // ignore: avoid_print
      print('onboarding_page_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // a leaked temp dir is harmless
    }
  });

  Future<void> pump(WidgetTester tester, Screen screen, Widget page) async {
    useScreen(tester, screen);
    await tester.pumpWidget(MaterialApp.router(routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => page)])));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 200)));
    await tester.pumpAndSettle();
  }

  for (final entry in {'phone': phoneScreen, 'laptop': laptopScreen}.entries) {
    testWidgets('the wizard shows the steps and the school step\'s questions on the ${entry.key}', (tester) async {
      await pump(tester, entry.value, const OnboardingPage());
      expectNoOverflow(tester);
      expect(find.text('About your school'), findsWidgets);
      expect(find.byKey(const ValueKey('field-name')), findsOneWidget);
      expect(find.byKey(const ValueKey('field-board')), findsOneWidget);
      expect(find.byKey(const ValueKey('field-board_other')), findsNothing, reason: 'shown only when the board is Other');
      expect(find.byKey(const ValueKey('onboarding-percent')), findsOneWidget);
      if (entry.key == 'phone') {
        expect(find.byKey(const ValueKey('step-picker')), findsOneWidget);
      } else {
        expect(find.byKey(const ValueKey('step-people')), findsOneWidget);
      }
    });
  }

  testWidgets('a wrong answer is shown beside its field and the step stays', (tester) async {
    server.refuseSchool = true;
    await pump(tester, phoneScreen, const OnboardingPage());
    await tester.enterText(find.byKey(const ValueKey('field-name')), 'Default CBSE Template');
    await tester.ensureVisible(find.byKey(const ValueKey('save-answers')));
    await tester.tap(find.byKey(const ValueKey('save-answers')));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
    await tester.pumpAndSettle();
    expect(find.textContaining('placeholder'), findsOneWidget);
    expect(find.byKey(const ValueKey('form-problem')), findsOneWidget);
    final put = server.sent.firstWhere((s) => s.$1 == 'PUT');
    expect((put.$3 as Map)['baseVersion'], 0);
    expect(((put.$3 as Map)['answers'] as Map)['name'], 'Default CBSE Template');
  });

  testWidgets('a saved step sends its answers once and says so', (tester) async {
    await pump(tester, phoneScreen, const OnboardingPage());
    await tester.enterText(find.byKey(const ValueKey('field-name')), 'Sunrise Public School');
    await tester.ensureVisible(find.byKey(const ValueKey('save-answers')));
    await tester.tap(find.byKey(const ValueKey('save-answers')));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
    await tester.pumpAndSettle();
    final puts = server.sent.where((s) => s.$1 == 'PUT').toList();
    expect(puts, hasLength(1));
    expect(((puts.single.$3 as Map)['answers'] as Map)['board'], 'cbse', reason: 'the default is sent too');
    expect(find.text('Saved'), findsOneWidget);
  });

  testWidgets('the last step lists what is missing and keeps Go live off until it is done', (tester) async {
    await pump(tester, phoneScreen, const OnboardingPage());
    await tester.tap(find.byKey(const ValueKey('step-picker')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('pick-launch')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('item-school.name')), findsOneWidget);
    expect(find.byKey(const ValueKey('item-operator.sms')), findsOneWidget);
    expect(find.text('Waiting on our team'), findsNothing);
    expect(tester.widget<FilledButton>(find.byKey(const ValueKey('launch'))).onPressed, isNull);
    expect(find.text('Finish the items marked * to go live.'), findsOneWidget);
  });

  testWidgets('an upload shows what will happen row by row, then adds only the rows that are fine', (tester) async {
    final kind = UploadKind({'key': 'students', 'title': 'Students', 'help': 'One row per student.', 'kind': 'sheet',
      'columns': ['name', 'email'], 'accepts': ['csv', 'xlsx'], 'needs': ['sections']});
    var changed = 0;
    await pump(tester, phoneScreen, Scaffold(body: ListView(children: [
      UploadPanel(kind: kind, latest: const {'id': 'u1', 'filePresent': true, 'status': 'has_errors', 'filename': 'class10.xlsx'}, onChanged: () => changed++),
    ])));
    expect(find.byKey(const ValueKey('upload-preview')), findsOneWidget);
    expect(find.text('1 to fix'), findsOneWidget);
    expect(find.text('there is no section 10-Z this year; import sections first'), findsOneWidget);
    expect(find.text('invite Nina as a student of 10-B'), findsNothing, reason: 'the rows to fix are shown first');
    await tester.tap(find.byKey(const ValueKey('filter-all')));
    await tester.pumpAndSettle();
    expect(find.text('invite Nina as a student of 10-B'), findsOneWidget);
    expect(find.byKey(const ValueKey('apply-all')), findsNothing, reason: 'not while a row has an error');
    await tester.ensureVisible(find.byKey(const ValueKey('apply-valid')));
    await tester.tap(find.byKey(const ValueKey('apply-valid')));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
    await tester.pumpAndSettle();
    final apply = server.sent.firstWhere((s) => s.$2.endsWith('/apply'));
    expect((apply.$3 as Map)['mode'], 'valid_rows');
    expect(find.byKey(const ValueKey('upload-result')), findsOneWidget);
    expect(find.text('2 rows added. Some still need you.'), findsOneWidget);
    expect(find.byKey(const ValueKey('copy-invites')), findsOneWidget);
    expect(changed, greaterThan(0));
    expectNoOverflow(tester);
  });
}
