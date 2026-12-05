// Hall tickets (EX-9): a student downloads their own for a published exam; a refusal is shown as the server
// words it.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/download/pdf_saver.dart';
import 'package:academicos/presentation/workspace/student_pages.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

class _Saver implements PdfSaver {
  final List<(int, String)> saved = [];
  @override
  Future<void> save(Uint8List bytes, String filename) async => saved.add((bytes.length, filename));
}

class _Backend implements HttpClientAdapter {
  int? ticketStatus;
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    if (o.path == '/my-exams') {
      return ResponseBody.fromString(jsonEncode({'exams': [
        {'id': 'ex1', 'name': 'Unit test 1', 'startDate': '2026-06-01', 'endDate': '2026-06-05', 'grades': [10],
          'status': 'published', 'unfilled': [], 'duties': [],
          'papers': [{'id': 'p1', 'grade': 10, 'subjectId': 's', 'subjectName': 'Science', 'date': '2026-06-01',
            'startTime': '09:00', 'endTime': '10:00'}]},
      ]}), 200, headers: _json);
    }
    if (o.path == '/my-exams/ex1/hall-ticket/pdf') {
      if (ticketStatus != null) {
        return ResponseBody.fromString(jsonEncode({'detail': 'The datesheet is not published yet.'}), ticketStatus!, headers: _json);
      }
      return ResponseBody.fromBytes(Uint8List.fromList(utf8.encode('%PDF-1.4 fake')), 200,
          headers: {Headers.contentTypeHeader: ['application/pdf']});
    }
    return ResponseBody.fromString('{"detail":"no route"}', 404, headers: _json);
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  late Directory tmp;
  late _Backend backend;
  late _Saver saver;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('notices_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    backend = _Backend();
    saver = _Saver();
    GetIt.instance.registerSingleton<PdfSaver>(saver);
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = backend);
    LocalStore.instance.authUser = {'id': 's_1', 'schoolId': 'school_1', 'role': 'student', 'name': 'Asha'};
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
    await tester.pumpWidget(const MaterialApp(home: MyExamsPage()));
    await tester.pumpAndSettle();
  }

  testWidgets("a student's hall ticket downloads as a PDF", (tester) async {
    await pump(tester);
    expect(find.text('Science'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('hall-ticket-ex1')));
    await tester.pumpAndSettle();
    expect(saver.saved.single.$2, 'hall-tickets.pdf');
    expect(find.text('Hall tickets downloaded'), findsOneWidget);
    expect(tester.takeException(), isNull, reason: 'fits a phone');
  });

  testWidgets('a refusal is shown as the server words it and nothing is saved', (tester) async {
    await pump(tester);
    backend.ticketStatus = 409;
    await tester.tap(find.byKey(const ValueKey('hall-ticket-ex1')));
    await tester.pumpAndSettle();
    expect(find.text('The datesheet is not published yet.'), findsOneWidget);
    expect(saver.saved, isEmpty);
  });
}
