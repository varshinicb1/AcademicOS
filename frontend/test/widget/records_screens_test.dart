// DOC-1, UPI-1: the screens for certificates and for fees paid by UPI.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:academicos/core/download/pdf_saver.dart';
import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/theme/app_theme.dart';
import 'package:academicos/presentation/workspace/documents_page.dart';
import 'package:academicos/presentation/workspace/upi_page.dart';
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

  static final _docs = [
    {'id': 'd1', 'kind': 'bonafide', 'title': 'Bonafide certificate: Asha Rao', 'number': 12, 'studentId': 's1',
      'code': 'K7M2-9QPA', 'issuedAt': '2026-12-01T10:00:00+05:30', 'issuedBy': 'p1', 'status': 'valid',
      'wordingVersion': '1', 'pushedTo': ''},
    {'id': 'd2', 'kind': 'report_card', 'title': 'Report card: Ravi Das', 'number': 13, 'studentId': 's2',
      'code': 'B4TT-2XNE', 'issuedAt': '2026-12-01T11:00:00+05:30', 'issuedBy': 'p1', 'status': 'revoked',
      'revokeReason': 'Marks corrected', 'wordingVersion': '1', 'pushedTo': ''},
  ];
  static final _intents = [
    {'id': 'i1', 'studentId': 's1', 'feeHeadId': 'h1', 'feeHeadName': 'Tuition', 'amountPaise': 450000,
      'reference': 'ACOS-4F2A', 'status': 'claimed', 'utr': '412345678901', 'createdAt': '2026-12-02T08:00:00+05:30',
      'decisionNote': '', 'studentName': 'Asha Rao'},
    {'id': 'i2', 'studentId': 's2', 'feeHeadId': 'h1', 'feeHeadName': 'Tuition', 'amountPaise': 450000,
      'reference': 'ACOS-77B1', 'status': 'confirmed', 'utr': '412345678999', 'createdAt': '2026-12-01T08:00:00+05:30',
      'decisionNote': 'Seen on the statement', 'studentName': 'Ravi Das'},
  ];

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    ResponseBody ok(Object v) => ResponseBody.fromString(jsonEncode(v), 200, headers: _json);
    if (o.method != 'GET') {
      writes.add('${o.method} ${o.path} ${jsonEncode(o.data)}');
      if (refuse) {
        return ResponseBody.fromString(jsonEncode({'detail': 'Say why in a few words.'}), 422, headers: _json);
      }
      if (o.path == '/fees/upi-settings') return ok({'enabled': true, 'vpa': 'school@okbank', 'payeeName': 'Sunrise School', 'howItWorks': 'How.'});
      if (o.path.startsWith('/fees/upi-intents')) return ok(_intents.first);
      return ok(_docs.first);
    }
    switch (o.path) {
      case '/documents':
        return ok(_docs);
      case '/documents/d1/pdf':
        return ResponseBody.fromBytes(utf8.encode('%PDF-1.4'), 200);
      case '/admin/students/profiles':
        return ok([{'studentId': 's1', 'name': 'Asha Rao', 'section': '10-A'}, {'studentId': 's2', 'name': 'Ravi Das', 'section': '10-A'}]);
      case '/curriculum/academic-years':
        return ok([{'id': 'y1', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31', 'status': 'active'}]);
      case '/curriculum/academic-years/y1/terms':
        return ok([{'id': 't1', 'name': 'Term 1'}]);
      case '/fees/upi-intents':
        return ok(_intents);
      case '/fees/upi-settings':
        return ok({'enabled': false, 'vpa': '', 'payeeName': '', 'howItWorks': 'Parents pay the school UPI address from any UPI app, then tell the office. AcademicOS never touches the money.'});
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

  testWidgets('issued certificates list with their code, and a withdrawn one says why', (tester) async {
    await pump(tester, const DocumentsPage());
    expect(tester.takeException(), isNull);
    expect(find.textContaining('Bonafide certificate · 12'), findsOneWidget);
    expect(find.textContaining('K7M2-9QPA'), findsOneWidget);
    expect(find.textContaining('Withdrawn: Marks corrected'), findsOneWidget);
    expect(find.byKey(const ValueKey('revoke-d2')), findsNothing, reason: 'already withdrawn');
    await shot(tester, 'documents');
  });

  testWidgets('a bonafide certificate is issued for a chosen student', (tester) async {
    await pump(tester, const DocumentsPage());
    await tester.tap(find.byKey(const ValueKey('issue-document')));
    await tester.pumpAndSettle();
    await settle(tester);
    await tester.tap(find.byKey(const ValueKey('doc-student')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Asha Rao · 10-A').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('doc-save')));
    await settle(tester);
    expect(server.writes.single, 'POST /documents {"kind":"bonafide","studentId":"s1"}');
  });

  testWidgets('the PDF downloads and a withdrawal needs its reason', (tester) async {
    await pump(tester, const DocumentsPage());
    await tester.tap(find.byKey(const ValueKey('pdf-d1')));
    await settle(tester);
    expect(saver.saved.single, startsWith('document-12.pdf'));
    server.refuse = true;
    await tester.tap(find.byKey(const ValueKey('revoke-d1')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('revoke-reason')), 'x');
    await tester.tap(find.byKey(const ValueKey('revoke-save')));
    await settle(tester);
    expect(find.text('Say why in a few words.'), findsOneWidget);
    expect(server.writes.single, 'POST /documents/d1/revoke {"reason":"x"}');
  });

  testWidgets('a payment parents claim is confirmed by the office; a confirmed one has no buttons', (tester) async {
    await pump(tester, const UpiPage());
    expect(find.text('Asha Rao'), findsOneWidget);
    expect(find.textContaining('UTR 412345678901'), findsOneWidget);
    expect(find.byKey(const ValueKey('confirm-i2')), findsNothing);
    await shot(tester, 'upi-payments');
    await tester.tap(find.byKey(const ValueKey('confirm-i1')));
    await settle(tester);
    expect(server.writes.single, 'POST /fees/upi-intents/i1/confirm {}');
  });

  testWidgets('a payment not found is sent back with a reason', (tester) async {
    await pump(tester, const UpiPage());
    await tester.tap(find.byKey(const ValueKey('reject-i1')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('reject-reason')), 'Not on the statement');
    await tester.tap(find.byKey(const ValueKey('reject-save')));
    await settle(tester);
    expect(server.writes.single, 'POST /fees/upi-intents/i1/reject {"reason":"Not on the statement"}');
  });

  testWidgets('the school UPI address is saved from the second tab', (tester) async {
    await pump(tester, const UpiPage());
    await tester.tap(find.text('UPI address'));
    await tester.pumpAndSettle();
    await settle(tester);
    expect(find.text('UPI is off'), findsOneWidget);
    await shot(tester, 'upi-settings');
    await tester.enterText(find.byKey(const ValueKey('upi-vpa')), 'school@okbank');
    await tester.enterText(find.byKey(const ValueKey('upi-payee')), 'Sunrise School');
    await tester.tap(find.byKey(const ValueKey('upi-save')));
    await settle(tester);
    expect(server.writes.single, 'PUT /fees/upi-settings {"vpa":"school@okbank","payeeName":"Sunrise School"}');
    expect(find.text('Saved.'), findsOneWidget);
  });

  testWidgets('desktop width lays the screens out without overflow', (tester) async {
    await pump(tester, const DocumentsPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'documents-desktop');
    await pump(tester, const UpiPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'upi-payments-desktop');
  });
}
