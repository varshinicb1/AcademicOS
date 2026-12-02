// HPC-1: the Holistic Progress Card screen.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:academicos/core/download/pdf_saver.dart';
import 'package:academicos/core/local_engine/local_store.dart';
import 'package:academicos/core/theme/app_theme.dart';
import 'package:academicos/presentation/workspace/hpc_page.dart';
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
  bool loaded = true;
  static const _json = {Headers.contentTypeHeader: ['application/json']};

  Map<String, dynamic> sheet() => {
        'section': '4-A', 'termId': 't1', 'termName': 'Term 1', 'stage': 'preparatory', 'frameworkLoaded': loaded,
        'note': loaded ? '' : 'This school has not loaded the competencies for this stage.',
        'competencies': loaded
            ? [
                {'id': 'c1', 'area': 'Communication', 'competency': 'Speaks clearly about a topic'},
                {'id': 'c2', 'area': 'Numeracy', 'competency': 'Solves word problems with two steps'},
              ]
            : [],
        'students': [
          {'studentId': 's1', 'name': 'Asha Rao', 'entries': {'c1': {'level': 'progressing', 'note': ''}}, 'peer': {}, 'teacherReflection': 'Shy but thoughtful.'},
          {'studentId': 's2', 'name': 'Ravi Das', 'entries': {}, 'peer': {}, 'teacherReflection': ''},
        ],
      };

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<List<int>>? body, Future<void>? cancel) async {
    ResponseBody ok(Object v) => ResponseBody.fromString(jsonEncode(v), 200, headers: _json);
    if (o.method != 'GET') {
      writes.add('${o.method} ${o.path} ${jsonEncode(o.data)}');
      if (o.path.startsWith('/hpc/framework')) return ok({'stages': {}, 'levels': [], 'perspectives': []});
      return ok(sheet());
    }
    switch (o.path) {
      case '/curriculum/academic-years':
        return ok([{'id': 'y1', 'label': '2026-27', 'startDate': '2026-04-01', 'endDate': '2027-03-31', 'status': 'active'}]);
      case '/curriculum/academic-years/y1/sections':
        return ok([{'id': 'sec1', 'name': 'A', 'gradeNumber': 4}]);
      case '/hpc/sections/sec1':
        return ok(sheet());
      case '/hpc/framework':
        return ok({'stages': {'preparatory': [{'id': 'c1', 'area': 'Communication', 'competency': 'Speaks clearly about a topic'}]}, 'levels': [], 'perspectives': []});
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

  testWidgets('the sheet shows the first student with their saved level and reflection', (tester) async {
    await pump(tester, const HpcPage());
    expect(tester.takeException(), isNull);
    expect(find.text('Speaks clearly about a topic'), findsOneWidget);
    final chip = tester.widget<ChoiceChip>(find.byKey(const ValueKey('level-c1-progressing')));
    expect(chip.selected, isTrue);
    expect(find.text('Shy but thoughtful.'), findsOneWidget);
    await shot(tester, 'hpc');
  });

  testWidgets('a changed level is sent for that student only, as the teacher\'s view', (tester) async {
    await pump(tester, const HpcPage());
    await tester.ensureVisible(find.byKey(const ValueKey('level-c2-proficient')));
    await tester.tap(find.byKey(const ValueKey('level-c2-proficient')));
    await tester.pump();
    await tester.ensureVisible(find.byKey(const ValueKey('hpc-save')));
    await tester.tap(find.byKey(const ValueKey('hpc-save')));
    await settle(tester);
    expect(server.writes.single,
        'PUT /hpc/sections/sec1/entries {"perspective":"teacher","entries":[{"studentId":"s1","competencyId":"c2","level":"proficient"}],"teacherReflections":[{"studentId":"s1","text":"Shy but thoughtful."}]}');
    expect(find.text('Saved.'), findsOneWidget);
  });

  testWidgets('with no competencies loaded the page says so and offers the principal the loader', (tester) async {
    server.loaded = false;
    await pump(tester, const HpcPage());
    expect(find.byKey(const ValueKey('hpc-no-framework')), findsOneWidget);
    expect(find.byKey(const ValueKey('hpc-save')), findsNothing, reason: 'nothing to record against');
    await shot(tester, 'hpc-empty');
    await tester.tap(find.byKey(const ValueKey('load-competencies')));
    await tester.pumpAndSettle();
    await settle(tester);
    await tester.enterText(find.byKey(const ValueKey('framework-text')), 'Numeracy | Counts to 100\nbad line');
    await tester.tap(find.byKey(const ValueKey('framework-save')));
    await tester.pumpAndSettle();
    expect(find.textContaining('This line has no bar: bad line'), findsOneWidget);
    expect(server.writes, isEmpty, reason: 'a malformed list is not sent');
    await tester.enterText(find.byKey(const ValueKey('framework-text')), 'Numeracy | Counts to 100');
    await tester.tap(find.byKey(const ValueKey('framework-save')));
    await settle(tester);
    expect(server.writes.single, 'PUT /hpc/framework/preparatory {"competencies":[{"area":"Numeracy","competency":"Counts to 100"}]}');
  });

  testWidgets('desktop width lays the screen out without overflow', (tester) async {
    await pump(tester, const HpcPage(), size: const Size(1280, 800));
    expect(tester.takeException(), isNull);
    await shot(tester, 'hpc-desktop');
  });
}
