// PRIV-1, UDISE-1: the screens for data requests, incidents and census/APAAR readiness.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:academicos/core/download/pdf_saver.dart';
import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/theme/app_theme.dart';
import 'package:academicos/presentation/workspace/privacy_page.dart';
import 'package:academicos/presentation/workspace/readiness_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart' show useAppFonts;
import '../support/screenshot.dart';

class _Saver implements PdfSaver {
  final List<String> saved = [];
  @override
  Future<void> save(Uint8List bytes, String filename) async => saved.add('$filename ${bytes.length}');
}

class _Server implements HttpClientAdapter {
  final List<String> writes = [];
  bool refuse = false;
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  static final _requests = {
    'today': '2026-12-02',
    'open': 1,
    'overdue': 1,
    'requests': [
      {'id': 'r1', 'kind': 'erasure', 'requesterRole': 'parent', 'receivedOn': '2026-11-10', 'dueOn': '2026-12-10',
        'note': '', 'status': 'overdue', 'daysLeft': -1},
      {'id': 'r2', 'kind': 'access', 'requesterRole': 'guardian', 'receivedOn': '2026-11-28', 'dueOn': '2026-12-28',
        'note': '', 'status': 'open', 'daysLeft': 26},
      {'id': 'r3', 'kind': 'correction', 'requesterRole': 'parent', 'receivedOn': '2026-10-01', 'dueOn': '2026-10-31',
        'note': '', 'status': 'closed', 'outcome': 'done', 'outcomeNote': 'Phone number changed', 'closedOn': '2026-10-03'},
    ],
  };
  static final _breaches = [
    {'id': 'b1', 'kind': 'phishing', 'awareAt': '2026-12-01T09:00:00+05:30', 'summary': 'A teacher shared a login.',
      'certInDueAt': '2026-12-01T15:00:00+05:30', 'boardReportDueAt': '2026-12-04T09:00:00+05:30', 'status': 'overdue',
      'steps': [
        {'step': 'cert_in_reported', 'dueAt': '2026-12-01T15:00:00+05:30', 'doneAt': '2026-12-01T13:00:00+05:30', 'notNeeded': false, 'reason': '', 'late': false},
        {'step': 'board_intimated', 'dueAt': '2026-12-04T09:00:00+05:30', 'doneAt': null, 'notNeeded': false, 'reason': '', 'late': false},
      ]},
  ];
  static const _readiness = {
    'asOf': '2026-12-02', 'yearLabel': '2026-27', 'total': 3, 'ready': 1, 'apaarDone': 1,
    'classes': [
      {'section': '10-A', 'students': 2, 'ready': 1, 'apaarDone': 1},
      {'section': '9-B', 'students': 1, 'ready': 0, 'apaarDone': 0},
    ],
    'students': [
      {'studentId': 's1', 'name': 'Asha Rao', 'section': '10-A', 'issues': [], 'ready': true, 'apaarDone': true},
      {'studentId': 's2', 'name': 'Ravi Das', 'section': '10-A', 'ready': false, 'apaarDone': false,
        'issues': [{'code': 'dob', 'severity': 'error', 'text': 'Date of birth is missing.'}]},
      {'studentId': 's3', 'name': 'Meena Pillai', 'section': '9-B', 'ready': false, 'apaarDone': false,
        'issues': [{'code': 'phone', 'severity': 'error', 'text': 'Parent phone is missing.'},
          {'code': 'apaar', 'severity': 'warning', 'text': 'APAAR ID not started.'}]},
    ],
    'issueCounts': {'dob': 1, 'phone': 1},
    'whatThisIsNot': 'This is a checklist. It does not send anything to UDISE+ or APAAR.',
  };

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    ResponseBody ok(Object v) => ResponseBody.fromString(jsonEncode(v), 200, headers: _json);
    if (o.method != 'GET') {
      writes.add('${o.method} ${o.path} ${jsonEncode(o.data)}');
      if (refuse) {
        return ResponseBody.fromString(jsonEncode({'detail': 'Say what you told the family.'}), 422, headers: _json);
      }
      if (o.path.endsWith('/steps') || o.path.endsWith('/close')) return ok(_breaches.first);
      return ok((_requests['requests']! as List).first as Map);
    }
    switch (o.path) {
      case '/privacy/requests':
        return ok(_requests);
      case '/privacy/breaches':
        return ok(_breaches);
      case '/readiness':
        return ok(_readiness);
      case '/readiness/export':
        return ResponseBody.fromBytes(utf8.encode('admission_no,name\n'), 200);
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
  late _Saver saver;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('compliance_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    server = _Server();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = server);
    saver = _Saver();
    GetIt.instance.registerSingleton<PdfSaver>(saver);
    LocalStore.instance.authUser = {'id': 'p1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Priya'};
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

  testWidgets('requests show their deadline and status', (tester) async {
    await pump(tester, const PrivacyPage());
    expect(tester.takeException(), isNull);
    expect(find.text('1 open, 1 overdue.'), findsOneWidget);
    expect(find.text('Erase their data'), findsOneWidget);
    expect(find.text('26 days left', skipOffstage: false), findsNothing, reason: 'the days-left text sits in the subtitle line');
    expect(find.textContaining('26 days left'), findsOneWidget);
    expect(find.textContaining('1 days late'), findsOneWidget);
    expect(find.textContaining('Phone number changed'), findsOneWidget);
    await shot(tester, 'privacy-requests');
  });

  testWidgets('a request is logged with its kind and who asked', (tester) async {
    await pump(tester, const PrivacyPage());
    await tester.tap(find.byKey(const ValueKey('new-request')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('request-note')), 'Mother rang the office');
    await tester.tap(find.byKey(const ValueKey('request-save')));
    await settle(tester);
    expect(server.writes.single, 'POST /privacy/requests {"kind":"access","requesterRole":"parent","note":"Mother rang the office"}');
  });

  testWidgets('closing a request sends the outcome, and the server\'s refusal is shown in its words', (tester) async {
    server.refuse = true;
    await pump(tester, const PrivacyPage());
    await tester.tap(find.byKey(const ValueKey('resolve-r1')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('resolve-note')), 'x');
    await tester.tap(find.byKey(const ValueKey('resolve-save')));
    await settle(tester);
    expect(find.text('Say what you told the family.'), findsOneWidget);
    expect(server.writes.single, startsWith('POST /privacy/requests/r1/resolve '));
  });

  testWidgets('an incident shows its steps and a pending step is marked done', (tester) async {
    await pump(tester, const PrivacyPage());
    await tester.tap(find.text('Incidents'));
    await tester.pumpAndSettle();
    await settle(tester);
    expect(find.text('Reported to CERT-In'), findsOneWidget);
    expect(find.byKey(const ValueKey('mark-b1-cert_in_reported')), findsNothing, reason: 'already recorded');
    await shot(tester, 'privacy-incidents');
    await tester.tap(find.byKey(const ValueKey('mark-b1-board_intimated')));
    await settle(tester);
    expect(server.writes.single, 'POST /privacy/breaches/b1/steps {"step":"board_intimated"}');
  });

  testWidgets('readiness lists only the students with gaps, and the sheet downloads', (tester) async {
    await pump(tester, const ReadinessPage());
    expect(tester.takeException(), isNull);
    expect(find.text('Ravi Das'), findsOneWidget);
    expect(find.text('Asha Rao'), findsNothing, reason: 'complete records are hidden until asked for');
    expect(find.textContaining('does not send anything'), findsOneWidget);
    await shot(tester, 'readiness');
    await tester.tap(find.byKey(const ValueKey('only-gaps')));
    await settle(tester);
    expect(find.text('Asha Rao'), findsOneWidget);
    await tester.ensureVisible(find.byKey(const ValueKey('export-sheet')));
    await tester.tap(find.byKey(const ValueKey('export-sheet')));
    await settle(tester);
    expect(saver.saved.single, startsWith('udise-apaar-prep.csv'));
  });

  testWidgets('desktop width lays the screens out without overflow', (tester) async {
    await pump(tester, const PrivacyPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'privacy-requests-desktop');
    await pump(tester, const ReadinessPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'readiness-desktop');
  });
}
