// Admission enquiries (ADM-1): the list with counts and due follow-ups, adding one with an opId, moving its
// status, deleting it after a confirmation, and the server's refusal shown as it words it.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/admissions_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

class _Backend implements HttpClientAdapter {
  final List<RequestOptions> writes = [];
  int? failWith;
  List<Map<String, dynamic>> rows = [
    {'id': 'e1', 'childName': 'Riya Sharma', 'gradeSought': 1, 'parentName': 'Anil', 'parentPhone': '9876543210',
      'source': '', 'status': 'new', 'nextFollowUp': '2026-12-01', 'note': '', 'createdAt': 'x', 'updatedAt': 'x'},
  ];
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  ResponseBody _ok(Object b) => ResponseBody.fromString(jsonEncode(b), 200, headers: _json);

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    if (o.path == '/curriculum/academic-years') {
      return _ok([{'id': 'ay_1', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31'}]);
    }
    if (o.path == '/curriculum/academic-years/ay_1/sections') {
      return _ok([{'id': 'sec_a', 'gradeNumber': 1, 'name': 'A', 'gradeId': 'g1'}]);
    }
    if (o.path.endsWith('/admit')) {
      writes.add(o);
      rows[0]['status'] = 'admitted';
      return _ok({'studentId': 's1', 'name': 'Riya Sharma', 'login': 'a1@students.school_1', 'pin': 'K7M2P9QX', 'enquiry': rows[0]});
    }
    if (o.path.startsWith('/admissions/enquiries')) {
      if (o.method != 'GET') {
        if (failWith != null) {
          return ResponseBody.fromString(jsonEncode({'detail': 'That mobile number is not valid. Check it and try again.'}), failWith!, headers: _json);
        }
        writes.add(o);
        if (o.method == 'DELETE') rows = [];
        if (o.method == 'PATCH') rows[0]['status'] = (o.data as Map)['status'];
        if (o.method == 'POST') rows.add({...(o.data as Map).cast<String, dynamic>(), 'id': 'e2', 'status': 'new', 'source': '', 'createdAt': 'x', 'updatedAt': 'x'});
        return _ok({'deleted': true});
      }
      return _ok({'enquiries': rows, 'counts': {'new': rows.length, 'contacted': 0, 'visited': 0, 'applied': 0, 'admitted': 0, 'declined': 0, 'lost': 0},
        'followUpsDue': rows.isEmpty ? 0 : 1});
    }
    return ResponseBody.fromString('{"detail":"no route"}', 404, headers: _json);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  late Directory tmp;
  late _Backend backend;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('notices_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    backend = _Backend();
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = backend);
    LocalStore.instance.authUser = {'id': 'p_1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Priya'};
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
      print('notices_page_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // a leaked temp dir is harmless
    }
  });

  Future<void> pump(WidgetTester tester) async {
    tester.view.physicalSize = const Size(375, 812);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: AdmissionsPage()));
    await tester.pumpAndSettle();
  }

  testWidgets('the list shows each enquiry, the follow-ups due, and a new enquiry is sent with an opId', (tester) async {
    await pump(tester);
    expect(find.text('Riya Sharma, Class 1'), findsOneWidget);
    expect(find.byKey(const ValueKey('follow-ups-due')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('enquiry-add')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('enq-save')));
    await tester.pumpAndSettle();
    expect(find.text('Write the child\'s name first.'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('enq-child')), 'Arjun Rao');
    await tester.tap(find.byKey(const ValueKey('enq-save')));
    await tester.pumpAndSettle();
    final post = backend.writes.single.data as Map;
    expect((post['childName'], post['gradeSought']), ('Arjun Rao', 1));
    expect((post['opId'] as String).startsWith('op_'), isTrue);
    expect(find.text('Arjun Rao, Class 1'), findsOneWidget);
    expect(tester.takeException(), isNull, reason: 'fits a phone');
  });

  testWidgets('a status change is sent, and a delete asks first', (tester) async {
    await pump(tester);
    await tester.tap(find.byKey(const ValueKey('enquiry-status-e1')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Visited').last);
    await tester.pumpAndSettle();
    expect(backend.writes.single.method, 'PATCH');
    expect(backend.writes.single.data, {'status': 'visited'});
    await tester.tap(find.byKey(const ValueKey('enquiry-delete-e1')));
    await tester.pumpAndSettle();
    expect(find.text('Delete this enquiry?'), findsOneWidget);
    expect(backend.writes.length, 1, reason: 'nothing deleted before the confirmation');
    await tester.tap(find.text('Delete').last);
    await tester.pumpAndSettle();
    expect(backend.writes.last.method, 'DELETE');
    expect(find.text('No enquiries here yet.'), findsOneWidget);
  });

  testWidgets('admitting asks for a class and a number, then shows the sign-in slip once', (tester) async {
    await pump(tester);
    await tester.tap(find.byKey(const ValueKey('enquiry-admit-e1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('admit-go')));
    await tester.pumpAndSettle();
    expect(find.text('Choose a class and write the admission number.'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('admit-class')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('1-A').last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('admit-number')), 'A1');
    await tester.tap(find.byKey(const ValueKey('admit-go')));
    await tester.pumpAndSettle();
    expect(backend.writes.single.data, {'sectionId': 'sec_a', 'admissionNo': 'A1'});
    expect(find.byKey(const ValueKey('slip-pin')), findsOneWidget);
    expect(find.text('K7M2P9QX'), findsOneWidget);
  });

  testWidgets('a refusal is shown as the server words it', (tester) async {
    await pump(tester);
    backend.failWith = 422;
    await tester.tap(find.byKey(const ValueKey('enquiry-delete-e1')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete').last);
    await tester.pumpAndSettle();
    expect(find.text('That mobile number is not valid. Check it and try again.'), findsOneWidget);
    expect(find.text('Riya Sharma, Class 1'), findsOneWidget);
  });
}
