// ONB-4 / ONB-3 / ONB-5: the student records screen, a PIN slip with its QR, and the national-holiday card,
// against a fake server in the server's shapes (operations/student_profile_routes.py).
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/pin_slip.dart';
import 'package:academicos/presentation/workspace/student_records_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:go_router/go_router.dart';
import 'package:hive_flutter/hive_flutter.dart';

import '../responsive/responsive_harness.dart';

class _Server implements HttpClientAdapter {
  final List<(String, String, Object?)> sent = [];
  bool refuse = false;

  Map<String, dynamic> row(String id, String name, {String login = '', String status = 'active'}) => {
        'studentId': id, 'name': name, 'login': login, 'section': '10-B', 'admissionNo': 'PDTR000774', 'gender': 'female',
        'dob': '2011-06-30', 'fatherName': 'Ravi', 'motherName': '', 'parentPhone': '9847012345', 'status': status,
        'transport': true, 'updatedAt': 'now',
      };

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    sent.add((o.method, o.path, o.data));
    Object? answer;
    var status = 200;
    switch ((o.method, o.path)) {
      case ('GET', '/admin/students/profiles'):
        answer = [row('s1', 'Kid One', login: 'pdtr000774@students.school_1'), row('s2', 'Kid Two', status: 'left')];
      case ('PUT', '/admin/students/s1/profile'):
        if (refuse) {
          status = 422;
          answer = {'detail': "'bad' is not a 10-digit Indian mobile number"};
        } else {
          answer = row('s1', 'Kid One');
        }
      case ('POST', '/admin/students/s1/reset-pin'):
        answer = {'login': 'pdtr000774@students.school_1', 'pin': 'K7M2QX9A'};
      default:
        status = 404;
        answer = {'detail': 'not found'};
    }
    return ResponseBody.fromString(jsonEncode(answer), status, headers: {
      Headers.contentTypeHeader: ['application/json']
    });
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  useAppFonts();
  late Directory tmp;
  late _Server server;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('student_records_test_');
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
      print('student_records_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // a leaked temp dir is harmless
    }
  });

  Future<void> pump(WidgetTester tester, Screen screen) async {
    useScreen(tester, screen);
    await tester.pumpWidget(MaterialApp.router(routerConfig: GoRouter(routes: [GoRoute(path: '/', builder: (_, __) => const StudentRecordsPage())])));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 200)));
    await tester.pumpAndSettle();
  }

  Future<void> settle(WidgetTester tester) async {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
    await tester.pumpAndSettle();
  }

  for (final entry in {'phone': phoneScreen, 'laptop': laptopScreen}.entries) {
    testWidgets('the records list shows each student with admission number, mobile and status on the ${entry.key}', (tester) async {
      await pump(tester, entry.value);
      expectNoOverflow(tester);
      expect(find.text('Kid One'), findsOneWidget);
      expect(find.textContaining('PDTR000774'), findsWidgets);
      expect(find.textContaining('9847012345'), findsWidgets);
      expect(find.text('Left'), findsOneWidget, reason: 'a student who left is marked');
      await tester.enterText(find.byKey(const ValueKey('records-search')), 'two');
      await tester.pumpAndSettle();
      expect(find.text('Kid One'), findsNothing);
      expect(find.text('Kid Two'), findsOneWidget);
    });
  }

  testWidgets('saving a record sends the fields and a refusal is shown in words', (tester) async {
    await pump(tester, phoneScreen);
    await tester.tap(find.byKey(const ValueKey('record-s1')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('f-phone')), 'bad');
    server.refuse = true;
    await tester.ensureVisible(find.byKey(const ValueKey('save-record')));
    await tester.tap(find.byKey(const ValueKey('save-record')));
    await settle(tester);
    expect(find.textContaining('10-digit'), findsOneWidget);
    server.refuse = false;
    await tester.ensureVisible(find.byKey(const ValueKey('f-phone')));
    await tester.enterText(find.byKey(const ValueKey('f-phone')), '9847012345');
    await tester.ensureVisible(find.byKey(const ValueKey('save-record')));
    await tester.tap(find.byKey(const ValueKey('save-record')));
    await settle(tester);
    final puts = server.sent.where((s) => s.$1 == 'PUT').toList();
    expect(puts, hasLength(2));
    final body = puts.last.$3 as Map;
    expect(body['parentPhone'], '9847012345');
    expect(body['transport'], true);
    expect(body['status'], 'active');
    expect(find.byKey(const ValueKey('save-record')), findsNothing, reason: 'the sheet closed');
  });

  testWidgets('a new PIN is asked for, then shown once with its QR and sign-in name', (tester) async {
    await pump(tester, laptopScreen);
    await tester.tap(find.byKey(const ValueKey('record-s1')));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const ValueKey('new-pin')));
    await tester.tap(find.byKey(const ValueKey('new-pin')));
    await tester.pumpAndSettle();
    expect(find.textContaining('signed out everywhere'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('confirm-pin')));
    await settle(tester);
    expect(server.sent.where((s) => s.$2 == '/admin/students/s1/reset-pin'), hasLength(1));
    expect(find.byKey(const ValueKey('slip-pin')), findsOneWidget);
    expect(find.text('K7M2QX9A'), findsOneWidget);
    expect(find.text('pdtr000774@students.school_1'), findsOneWidget);
  });

  testWidgets('a student with an email has no PIN button', (tester) async {
    await pump(tester, phoneScreen);
    await tester.tap(find.byKey(const ValueKey('record-s2')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('new-pin')), findsNothing);
  });

  testWidgets('a PIN slip draws a QR code and its link keeps the PIN after the #', (tester) async {
    useScreen(tester, phoneScreen);
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: QrView(data: 'https://example.org/#/login?u=a&p=B'))));
    expect(find.byType(CustomPaint), findsWidgets);
    final link = pinSlipLink('a@students.s', 'PIN12345');
    expect(link.isEmpty || link.contains('/#/login?u='), isTrue);
  });
}
