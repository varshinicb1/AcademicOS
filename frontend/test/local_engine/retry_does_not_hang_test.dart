// With the network gone, every screen showed a spinner for ever. The one silent
// retry lived in a QueuedInterceptorsWrapper, whose errors are handled one at a
// time: the first failed request waited on its own retry, and the retry's
// failure waited behind it. Two requests failing together must both fail.
import 'dart:typed_data';

import 'package:academicos/core/di/service_locator.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:get_it/get_it.dart';

import '../support/real_di.dart';

class _Down implements HttpClientAdapter {
  int calls = 0;

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? body, Future<void>? cancel) async {
    calls++;
    throw DioException(requestOptions: o, type: DioExceptionType.connectionError, error: 'offline');
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late RealTestEnv env;
  setUpAll(() async => env = await RealTestEnv.init('retry_does_not_hang_test_'));
  tearDownAll(() => env.dispose());

  test('requests that fail on a dead connection fail, retried once each, and never hang', () async {
    final sl = GetIt.asNewInstance();
    final down = _Down();
    registerNetworkClients(sl, offline: false, httpClientAdapter: down);
    final dio = sl<Dio>();
    Future<Object?> outcome(String path) =>
        dio.get<dynamic>(path).then<Object?>((_) => 'ok', onError: (Object e) => e).timeout(const Duration(seconds: 5));
    final results = await Future.wait([outcome('/a'), outcome('/b'), outcome('/c')]);
    expect(results.every((r) => r is DioException), isTrue);
    expect(down.calls, 6, reason: 'each of the three requests is sent twice: the first try and one retry');
  });
}
