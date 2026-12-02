// ERP-2, ERP-3: the screens for payroll, the fee master, dues carried over and the fee report.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:academicos/core/download/pdf_saver.dart';
import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/theme/app_theme.dart';
import 'package:academicos/presentation/workspace/fee_tools_page.dart';
import 'package:academicos/presentation/workspace/grade_label.dart';
import 'package:academicos/presentation/workspace/payroll_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart' show useAppFonts;

class _Saver implements PdfSaver {
  final List<String> saved = [];
  @override
  Future<void> save(Uint8List bytes, String filename) async => saved.add('$filename ${bytes.length}');
}

class _Server implements HttpClientAdapter {
  final List<String> writes = [];
  final List<String> reads = [];
  bool refuse = false;
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  static final _rows = [
    {'id': 'pm1', 'staffId': 'st1', 'staffCode': 'T01', 'staffName': 'Meera Rao', 'department': 'Science',
      'month': '2026-12', 'basicPaise': 3000000, 'allowancesPaise': 500000, 'deductionsPaise': 100000,
      'netPaise': 3400000, 'status': 'draft', 'note': '', 'paidOn': null, 'payMethod': null, 'payReference': ''},
    {'id': 'pm2', 'staffId': 'st2', 'staffCode': 'T02', 'staffName': 'Kiran Das', 'department': 'Maths',
      'month': '2026-12', 'basicPaise': 2000000, 'allowancesPaise': 0, 'deductionsPaise': 0,
      'netPaise': 2000000, 'status': 'approved', 'note': '', 'paidOn': null, 'payMethod': null, 'payReference': ''},
  ];
  static final _staff = [
    for (final r in _rows) {'id': r['staffId'], 'staffCode': r['staffCode'], 'name': r['staffName'], 'department': r['department'],
      'designation': '', 'phone': '', 'joiningDate': null, 'status': 'active', 'userId': null},
    {'id': 'st3', 'staffCode': 'T03', 'name': 'Latha Nair', 'department': 'Arts', 'designation': '', 'phone': '',
      'joiningDate': null, 'status': 'active', 'userId': null},
  ];
  static const _summary = {'month': '2026-12', 'activeStaff': 3, 'staffWithPay': 2, 'totalNetPaise': 5400000,
    'paidPaise': 0, 'unpaidPaise': 5400000};

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    ResponseBody ok(Object v) => ResponseBody.fromString(jsonEncode(v), 200, headers: _json);
    if (o.method != 'GET') {
      writes.add('${o.method} ${o.path} ${jsonEncode(o.data)}');
      if (refuse) {
        return ResponseBody.fromString(jsonEncode({'detail': 'The person who prepared a month cannot approve it.'}), 409,
            headers: _json);
      }
      if (o.path == '/fees/rollover') {
        final dry = (o.data as Map)['dryRun'] == true;
        return ok({'dryRun': dry, 'studentsWithDues': 3, 'carried': 3, 'alreadyCarried': 0, 'carriedPaise': 450000});
      }
      if (o.path == '/payroll/months/copy') return ok({'created': 2, 'skipped': 0});
      return ok(_rows.first);
    }
    reads.add('${o.path} ${o.queryParameters}');
    switch (o.path) {
      case '/payroll/months':
        return ok(_rows);
      case '/my-payslips':
        return ok([{..._rows.first, 'status': 'paid', 'paidOn': '2026-11-30', 'month': '2026-11'}]);
      case '/payroll/staff':
        return ok(_staff);
      case '/payroll/summary':
        return ok(_summary);
      case '/payroll/months/export':
        return ResponseBody.fromBytes(utf8.encode('staff_id,name\n'), 200);
      case '/curriculum/academic-years':
        return ok([
          {'id': 'y1', 'label': '2025-26', 'startDate': '2025-04-01', 'endDate': '2026-03-31', 'status': 'closed'},
          {'id': 'y2', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31', 'status': 'active'},
        ]);
      case '/curriculum/academic-years/y2/sections':
        return ok([
          {'id': 'sa', 'name': 'TULIP', 'gradeNumber': -1},
          {'id': 'sb', 'name': 'B', 'gradeNumber': 10},
        ]);
      case '/fees/heads':
        return ok([
          {'id': 'h1', 'academicYearId': 'y2', 'grade': 10, 'name': 'Tuition', 'amountPaise': 4000000,
            'dueDate': '2026-06-01', 'appliesTo': 'all', 'studentId': null},
        ]);
      case '/fees/report/export':
        return ResponseBody.fromBytes(utf8.encode('PK-fake'), 200);
    }
    return ResponseBody.fromString('{"detail":"not found"}', 404, headers: _json);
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
    tmp = Directory.systemTemp.createTempSync('fee_payroll_test_');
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
      // not-a-failure: the box file is released when the test process exits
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

  test('the pre-primary years are named, never shown as a negative class', () {
    expect(gradeLabel(-2), 'Nursery');
    expect(gradeLabel(-1), 'LKG');
    expect(gradeLabel(0), 'UKG');
    expect(gradeLabel(10), 'Class 10');
    expect(sectionLabel(-1, 'TULIP'), 'LKG-TULIP');
    expect(sectionLabel(10, 'B'), '10-B');
  });

  test('rupees typed by a person become paise, and nonsense is refused', () {
    expect(rupeesToPaise('1,500'), 150000);
    expect(rupeesToPaise(''), 0);
    expect(rupeesToPaise('12.5'), 1250);
    expect(rupeesToPaise('abc'), isNull);
    expect(rupeesToPaise('-5'), isNull);
  });

  testWidgets('payroll lists the month, with who has no pay yet', (tester) async {
    await pump(tester, const PayrollPage());
    expect(tester.takeException(), isNull);
    expect(find.text('Meera Rao'), findsOneWidget);
    expect(find.text('Rs 34,000'), findsOneWidget);
    expect(find.text('Draft'), findsOneWidget);
    expect(find.text('Approved'), findsOneWidget);
    expect(find.text('Latha Nair'), findsOneWidget, reason: 'listed under no pay prepared yet');
    expect(find.text('2 of 3 staff have pay prepared.'), findsOneWidget);
  });

  testWidgets('a draft is approved from its menu', (tester) async {
    await pump(tester, const PayrollPage());
    await tester.tap(find.byKey(const ValueKey('pay-menu-T01')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Approve'));
    await settle(tester);
    expect(server.writes.single, 'POST /payroll/months/pm1/approve {}');
  });

  testWidgets('the server refusing an approval is shown, in the server\'s own words', (tester) async {
    server.refuse = true;
    await pump(tester, const PayrollPage());
    await tester.tap(find.byKey(const ValueKey('pay-menu-T01')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Approve'));
    await settle(tester);
    expect(find.text('The person who prepared a month cannot approve it.'), findsOneWidget);
  });

  testWidgets('an approved month is marked paid with a method and reference', (tester) async {
    await pump(tester, const PayrollPage());
    await tester.tap(find.byKey(const ValueKey('pay-menu-T02')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Mark as paid'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('pay-reference')), 'NEFT 991');
    await tester.tap(find.byKey(const ValueKey('save-paid')));
    await settle(tester);
    final w = server.writes.single;
    expect(w, startsWith('POST /payroll/months/pm2/pay '));
    expect(w, contains('"method":"bank"'));
    expect(w, contains('"reference":"NEFT 991"'));
  });

  testWidgets('pay is prepared for a person with none; the net is not typed', (tester) async {
    await pump(tester, const PayrollPage());
    await tester.tap(find.text('Prepare pay'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('save-pay')));
    await tester.pump();
    expect(find.text('Enter the basic pay, and rupees as numbers.'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('pay-basic')), '25000');
    await tester.enterText(find.byKey(const ValueKey('pay-allowances')), '2,000');
    await tester.enterText(find.byKey(const ValueKey('pay-deductions')), '500');
    await tester.tap(find.byKey(const ValueKey('save-pay')));
    await settle(tester);
    final w = server.writes.single;
    expect(w, startsWith('POST /payroll/months '));
    expect(w, contains('"staffId":"st3"'));
    expect(w, contains('"basicPaise":2500000'));
    expect(w, contains('"allowancesPaise":200000'));
    expect(w, contains('"deductionsPaise":50000'));
    expect(w, isNot(contains('netPaise')));
  });

  testWidgets('last month is copied, and the month downloads as CSV', (tester) async {
    await pump(tester, const PayrollPage());
    await tester.tap(find.byKey(const ValueKey('copy-last-month')));
    await settle(tester);
    expect(server.writes.single, startsWith('POST /payroll/months/copy {"fromMonth":'));
    expect(find.textContaining('2 drafted from last month'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('export-month')));
    await settle(tester);
    expect(saver.saved.single, startsWith('payroll-'));
  });

  testWidgets('the fee master is filled from what is there and saved for every class at once', (tester) async {
    await pump(tester, const FeeToolsPage());
    expect(tester.takeException(), isNull);
    expect(find.text('LKG'), findsOneWidget, reason: 'the pre-primary class has its own name');
    expect(find.textContaining('-1'), findsNothing);
    expect(tester.widget<TextField>(find.byKey(const ValueKey('master-10-0'))).controller!.text, '40000');
    await tester.tap(find.byKey(const ValueKey('master-save')));
    await tester.pump();
    expect(find.text('Choose the due date these fees fall due on.'), findsNothing,
        reason: 'the due date came from the existing fee');
    await settle(tester);
    await tester.enterText(find.byKey(const ValueKey('master--1-0')), '12000');
    await tester.enterText(find.byKey(const ValueKey('master--1-1')), 'x');
    await tester.ensureVisible(find.byKey(const ValueKey('master-save')));
    await tester.tap(find.byKey(const ValueKey('master-save')));
    await tester.pump();
    expect(find.textContaining('enter rupees as a number'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('master--1-1')), '');
    await tester.tap(find.byKey(const ValueKey('master-save')));
    await settle(tester);
    final w = server.writes.last;
    expect(w, startsWith('PUT /fees/master '));
    expect(w, contains('"grade":-1,"tuitionPaise":1200000'));
    expect(w, contains('"grade":10,"tuitionPaise":4000000'));
  });

  testWidgets('dues are previewed first and carried only on a second step', (tester) async {
    await pump(tester, const FeeToolsPage());
    await tester.tap(find.text('Carry dues over'));
    await tester.pumpAndSettle();
    expect(find.textContaining('before you promote students'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('rollover-preview')));
    await tester.pump();
    expect(find.textContaining('Choose last year'), findsOneWidget);
    expect(server.writes, isEmpty, reason: 'nothing is sent without a due date');
    // The date picker is exercised by the app; here the preview call is driven with a due date.
    await tester.tap(find.byKey(const ValueKey('rollover-due')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('OK'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('rollover-preview')));
    await settle(tester);
    expect(server.writes.single, contains('"dryRun":true'));
    expect(find.text('3 students owe Rs 4,500 from last year, to be carried now.'), findsOneWidget);
    await tester.ensureVisible(find.byKey(const ValueKey('rollover-apply')));
    await tester.tap(find.byKey(const ValueKey('rollover-apply')));
    await settle(tester);
    expect(server.writes.last, contains('"dryRun":false'));
    expect(find.text('Carried Rs 4,500 for 3 students.'), findsOneWidget);
  });

  testWidgets('the fee report downloads with the class and status chosen', (tester) async {
    await pump(tester, const FeeToolsPage());
    await tester.tap(find.text('Fee report'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('report-status')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Part paid').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('report-xlsx')));
    await settle(tester);
    expect(server.reads.last, contains('/fees/report/export'));
    expect(server.reads.last, contains('status: partial'));
    expect(server.reads.last, contains('format: xlsx'));
    expect(saver.saved.single, startsWith('fee-report.xlsx '));
  });

  testWidgets('desktop width lays the same screens out without overflow', (tester) async {
    await pump(tester, const PayrollPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await pump(tester, const FeeToolsPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
  });

  testWidgets('a staff member reads their own paid month, with the net worked out by the server', (tester) async {
    await pump(tester, const MyPayslipsPage());
    expect(tester.takeException(), isNull);
    expect(find.text('November 2026'), findsOneWidget);
    expect(find.text('Net pay: Rs 34,000'), findsOneWidget);
    expect(find.text('Basic pay: Rs 30,000'), findsOneWidget);
    expect(server.reads.single, startsWith('/my-payslips'));
  });
}
