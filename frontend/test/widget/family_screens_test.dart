// FAM-1: what a parent or student sees: paying a fee by UPI, the progress card, and checking a certificate.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:academicos/core/download/pdf_saver.dart';
import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/theme/app_theme.dart';
import 'package:academicos/presentation/workspace/hpc_card_page.dart';
import 'package:academicos/presentation/workspace/upi_pay.dart';
import 'package:academicos/presentation/workspace/verify_page.dart';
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
  bool upiOn = true, frameworkLoaded = true;
  String verifyStatus = 'valid';
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  Map<String, dynamic> get _created => {
        'id': 'i1', 'studentId': 's1', 'feeHeadId': 'h1', 'feeHeadName': 'Tuition', 'amountPaise': 450000,
        'reference': 'ACOS-4F2A', 'status': 'created', 'utr': '', 'createdAt': '2026-12-02T08:00:00+05:30',
        'decisionNote': '', 'upiLink': 'upi://pay?pa=school@okbank', 'payeeName': 'Sunrise School', 'vpa': 'school@okbank',
        'studentName': 'Asha',
      };

  Map<String, dynamic> card() => {
        'studentId': 's1', 'studentName': 'Asha Rao', 'section': '4-A', 'termId': 't1', 'termName': 'Term 1',
        'yearLabel': '2026-27', 'stage': 'preparatory', 'frameworkLoaded': frameworkLoaded, 'note': '',
        'rows': frameworkLoaded
            ? [
                {'competencyId': 'c1', 'area': 'Communication', 'competency': 'Speaks clearly about a topic',
                  'views': {'teacher': {'level': 'progressing', 'note': ''}, 'parent': {'level': 'beginner', 'note': ''}}},
                {'competencyId': 'c2', 'area': 'Numeracy', 'competency': 'Solves word problems with two steps', 'views': {}},
              ]
            : [],
        'reflections': {'teacher': 'Thoughtful and shy.'},
      };

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    ResponseBody ok(Object v) => ResponseBody.fromString(jsonEncode(v), 200, headers: _json);
    if (o.method != 'GET') {
      writes.add('${o.method} ${o.path} ${jsonEncode(o.data)}');
      if (o.path.endsWith('/paid')) return ok({..._created, 'status': 'claimed', 'upiLink': null});
      if (o.path.endsWith('/mine')) return ok(card());
      return ok(_created);
    }
    switch (o.path) {
      case '/children/s1/fees/upi':
        return ok({'enabled': upiOn, 'payeeName': 'Sunrise School', 'intents': upiOn ? [_created, {..._created, 'id': 'i0', 'reference': 'ACOS-0001', 'status': 'confirmed', 'upiLink': null, 'decisionNote': 'Seen on the statement'}] : []});
      case '/hpc/students/s1':
        return ok(card());
    }
    if (o.path.startsWith('/verify/')) {
      final code = Uri.decodeComponent(o.path.substring(8));
      if (code == 'NOPE') return ok({'valid': false, 'status': 'unknown', 'note': 'This confirms the school issued a document with this code.'});
      return ok({'valid': verifyStatus == 'valid', 'status': verifyStatus, 'kind': 'bonafide', 'title': 'Bonafide certificate',
        'school': 'Sunrise School', 'number': 12, 'issuedOn': '2026-12-01', 'student': 'Asha R.',
        'revokedOn': verifyStatus == 'revoked' ? '2026-12-02' : null,
        'note': 'This confirms the school issued a document with this code. It does not show the document contents.'});
    }
    return ResponseBody.fromString('{}', 404, headers: _json);
  }

  @override
  void close({bool force = false}) {}
}

final _rows = <Map>[
  {'head': {'id': 'h1', 'name': 'Tuition', 'amountPaise': 900000}, 'balancePaise': 450000},
  {'head': {'id': 'h2', 'name': 'Bus', 'amountPaise': 100000}, 'balancePaise': 0},
];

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
    LocalStore.instance.authUser = {'id': 'p1', 'schoolId': 'school_1', 'role': 'parent', 'name': 'Meena'};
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

  testWidgets('a school with UPI off shows the parent no Pay by UPI button', (tester) async {
    server.upiOn = false;
    await pump(tester, Scaffold(body: UpiPayCard(studentId: 's1', rows: _rows, onChanged: () {})));
    expect(find.byKey(const ValueKey('pay-upi')), findsNothing);
  });

  testWidgets('paying: choose the fee, open the UPI app details, then report the reference', (tester) async {
    var changed = 0;
    await pump(tester, Scaffold(body: UpiPayCard(studentId: 's1', rows: _rows, onChanged: () => changed++)));
    expect(find.textContaining('Seen on the statement'), findsOneWidget);
    await shot(tester, 'family-upi-card');
    await tester.tap(find.byKey(const ValueKey('pay-upi')));
    await tester.pumpAndSettle();
    expect(tester.widget<TextField>(find.byKey(const ValueKey('upi-amount'))).controller!.text, '4500', reason: 'the balance is the default');
    await tester.tap(find.byKey(const ValueKey('upi-start')));
    await settle(tester);
    expect(server.writes.single, 'POST /children/s1/fees/upi-intents {"feeHeadId":"h1","amountPaise":450000}');
    expect(find.byKey(const ValueKey('upi-vpa-shown')), findsOneWidget);
    expect(find.textContaining('school@okbank'), findsWidgets);
    await shot(tester, 'family-upi-dialog');
    await tester.enterText(find.byKey(const ValueKey('upi-utr')), '412345678901');
    await tester.tap(find.byKey(const ValueKey('upi-paid')));
    await settle(tester);
    expect(server.writes.last, 'POST /children/s1/fees/upi-intents/i1/paid {"utr":"412345678901"}');
    expect(changed, 1, reason: 'the statement reloads');
  });

  testWidgets('an unpaid payment can be continued', (tester) async {
    await pump(tester, Scaffold(body: UpiPayCard(studentId: 's1', rows: _rows, onChanged: () {})));
    await tester.tap(find.byKey(const ValueKey('resume-i1')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('upi-vpa-shown')), findsOneWidget);
    expect(server.writes, isEmpty, reason: 'no second payment is started');
  });

  testWidgets('the card shows the family\'s view and sends only what changed', (tester) async {
    await pump(tester, const HpcCardPage(studentId: 's1', name: 'Asha'));
    expect(tester.takeException(), isNull);
    expect(find.textContaining('Teacher: Progressing'), findsOneWidget);
    expect(tester.widget<ChoiceChip>(find.byKey(const ValueKey('mine-c1-beginner'))).selected, isTrue);
    expect(find.text('Thoughtful and shy.'), findsOneWidget);
    await shot(tester, 'family-hpc');
    await tester.ensureVisible(find.byKey(const ValueKey('mine-c2-proficient')));
    await tester.tap(find.byKey(const ValueKey('mine-c2-proficient')));
    await tester.pump();
    await tester.ensureVisible(find.byKey(const ValueKey('hpc-own-save')));
    await tester.tap(find.byKey(const ValueKey('hpc-own-save')));
    await settle(tester);
    expect(server.writes.single,
        'PUT /hpc/students/s1/mine {"entries":[{"studentId":"s1","competencyId":"c2","level":"proficient"}],"reflection":""}');
  });

  testWidgets('a card the school has not set up says so, with nothing to fill', (tester) async {
    server.frameworkLoaded = false;
    await pump(tester, const HpcCardPage(studentId: 's1', name: 'Asha'));
    expect(find.text('Not ready yet'), findsOneWidget);
    expect(find.byKey(const ValueKey('hpc-own-save')), findsNothing);
  });

  testWidgets('a valid certificate code shows the school, number and short name', (tester) async {
    await pump(tester, const VerifyPage(code: 'K7M2-9QPA'));
    expect(find.byKey(const ValueKey('verify-valid')), findsOneWidget);
    expect(find.text('Sunrise School'), findsOneWidget);
    expect(find.textContaining('Asha R.'), findsOneWidget);
    expect(find.textContaining('does not show the document contents'), findsOneWidget);
    await shot(tester, 'verify');
  });

  testWidgets('a withdrawn certificate and an unknown code are each said plainly', (tester) async {
    server.verifyStatus = 'revoked';
    await pump(tester, const VerifyPage(code: 'K7M2-9QPA'));
    expect(find.byKey(const ValueKey('verify-revoked')), findsOneWidget);
    expect(find.textContaining('Withdrawn on 2026-12-02'), findsOneWidget);
    await pump(tester, const VerifyPage());
    await tester.enterText(find.byKey(const ValueKey('verify-code')), 'NOPE');
    await tester.tap(find.byKey(const ValueKey('verify-go')));
    await settle(tester);
    expect(find.byKey(const ValueKey('verify-unknown')), findsOneWidget);
  });

  testWidgets('desktop width lays the screens out without overflow', (tester) async {
    await pump(tester, const HpcCardPage(studentId: 's1', name: 'Asha'), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'family-hpc-desktop');
    await pump(tester, const VerifyPage(code: 'K7M2-9QPA'), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'verify-desktop');
  });
}
