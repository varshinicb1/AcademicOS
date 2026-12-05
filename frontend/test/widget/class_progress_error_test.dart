// Class progress showed a failed load as one bare red line with nothing to press.
// It now shows the shared failure view: what happened, and Retry.
import 'dart:async';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/class_progress_page.dart';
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
    tmp = Directory.systemTemp.createTempSync('class_progress_error_test_');
    Hive.init(tmp.path);
    await Hive.openBox('academicos_cache');
  });

  setUp(() {
    GetIt.instance.registerSingleton<Dio>(Dio()..httpClientAdapter = _Empty());
    LocalStore.instance.authUser = {'id': 's_1', 'schoolId': 'school_1', 'role': 'principal', 'name': 'Asha'};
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
      print('class_progress_error_test: Hive.close() did not return within 10s -- proceeding.');
    }
    try {
      tmp.deleteSync(recursive: true);
    } on FileSystemException {
      // A leaked temp dir is harmless.
    }
  });

  testWidgets('a failed load shows the failure view with Retry, not a bare red line', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: ClassProgressPage()));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 300)));
    await tester.pump(const Duration(seconds: 30));
    expect(find.text("This didn't load"), findsOneWidget);
    expect(find.text('Retry'), findsOneWidget);
  });
}
