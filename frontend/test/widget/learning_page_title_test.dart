// On a phone the student's progress page had two text buttons (Ask the tutor,
// Attendance) that took the whole app bar, so its title was not drawn at all.
// They are icons with tooltips on a narrow screen, and the title shows.
import 'dart:async';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/student_pages.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

class _Empty implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async =>
      ResponseBody.fromString('{"detail":"not found"}', 404, headers: {Headers.contentTypeHeader: ['application/json']});

  @override
  void close({bool force = false}) {}
}

void main() {
  late Directory tmp;

  setUpAll(() async {
    tmp = Directory.systemTemp.createTempSync('learning_page_title_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = _Empty());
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
      print('learning_page_title_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // A leaked temp dir is harmless.
    }
  });

  testWidgets('at phone width the page title is drawn and the two actions are icons', (tester) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: LearningPage()));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 200)));
    await tester.pump(const Duration(seconds: 30));
    expect(find.text('My progress'), findsOneWidget);
    expect(find.byTooltip('Ask the tutor'), findsOneWidget);
    expect(find.byTooltip('Attendance'), findsOneWidget);
    expect(find.text('Ask the tutor'), findsNothing);
  });
}
