// School notices (NOTICE-1): the principal composes a circular, picks the audience and a class, sends it once
// (the same opId on a retry), and sees it in the sent list; the server's refusal is shown as it words it.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/presentation/workspace/notices_page.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';
import 'package:hive_flutter/hive_flutter.dart';

class _Backend implements HttpClientAdapter {
  final List<Map> posts = [];
  final List<Map<String, dynamic>> sent = [];
  int? failWith;
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  ResponseBody _ok(Object b) => ResponseBody.fromString(jsonEncode(b), 200, headers: _json);

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    switch (o.path) {
      case '/notices':
        if (o.method == 'POST') {
          if (failWith != null) {
            return ResponseBody.fromString(jsonEncode({'detail': 'Could not send. Try again.'}), failWith!, headers: _json);
          }
          final b = Map<String, dynamic>.from(o.data as Map);
          posts.add(b);
          sent.insert(0, {'id': 'n${posts.length}', 'title': b['title'], 'body': b['body'], 'titleHi': '', 'bodyHi': '',
            'audience': b['audience'], 'sectionId': b['sectionId'] ?? '', 'createdAt': '2026-12-05T10:00:00+00:00',
            'recipients': 12});
          return _ok(sent.first);
        }
        return _ok(sent);
      case '/curriculum/academic-years':
        return _ok([{'id': 'ay_1', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31'}]);
      case '/curriculum/academic-years/ay_1/sections':
        return _ok([{'id': 'sec_a', 'gradeNumber': 10, 'name': 'A', 'gradeId': 'g10'}]);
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
    await tester.pumpWidget(const MaterialApp(home: NoticesPage()));
    await tester.pumpAndSettle();
  }

  testWidgets('a notice is composed, sent once with its opId, and listed', (tester) async {
    await pump(tester);
    expect(find.text('No notices sent yet.'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('notice-title')), 'PTM on Saturday');
    await tester.enterText(find.byKey(const ValueKey('notice-body')), 'Parent-teacher meeting, 10 am.');
    await tester.ensureVisible(find.byKey(const ValueKey('notice-send')));
    await tester.tap(find.byKey(const ValueKey('notice-send')));
    await tester.pumpAndSettle();
    final p = backend.posts.single;
    expect((p['title'], p['audience'], p['sectionId']), ('PTM on Saturday', 'parents', null));
    expect((p['opId'] as String).startsWith('op_'), isTrue);
    expect(find.text('PTM on Saturday'), findsOneWidget);
    expect(tester.takeException(), isNull, reason: 'fits a phone');
  });

  testWidgets('an empty notice is not sent, and a refusal keeps the text and says what to do', (tester) async {
    await pump(tester);
    await tester.ensureVisible(find.byKey(const ValueKey('notice-send')));
    await tester.tap(find.byKey(const ValueKey('notice-send')));
    await tester.pumpAndSettle();
    expect(find.text('Write a title and the notice itself first.'), findsOneWidget);
    expect(backend.posts, isEmpty);
    backend.failWith = 500;
    await tester.enterText(find.byKey(const ValueKey('notice-title')), 'Holiday');
    await tester.enterText(find.byKey(const ValueKey('notice-body')), 'School closed Monday.');
    await tester.tap(find.byKey(const ValueKey('notice-send')));
    await tester.pumpAndSettle();
    expect(find.text('Could not send. Try again.'), findsOneWidget);
    expect(find.text('Holiday'), findsOneWidget, reason: 'the text stays for another try');
  });
}
