// LANG-1: a language beyond English and Hindi is a registered table, and anything it lacks reads in English.
import 'package:flutter_test/flutter_test.dart';

import 'package:academicos/presentation/workspace/strings.dart';

import 'package:academicos/presentation/workspace/strings_te_review.dart';

import '../support/real_di.dart';

void main() {
  late RealTestEnv env;
  setUpAll(() async => env = await RealTestEnv.init('language_registry_test_'));
  tearDownAll(() async => env.dispose());
  tearDown(() {
    clearRegisteredUiLanguages();
    setUiLanguage('en');
  });

  test('English and Hindi are built in and cannot be replaced', () {
    expect(() => registerUiLanguage(const UiLanguage(code: 'hi', englishName: 'x', nativeName: 'x', table: {})),
        throwsArgumentError);
    expect(() => registerUiLanguage(const UiLanguage(code: 'en', englishName: 'x', nativeName: 'x', table: {})),
        throwsArgumentError);
    expect(uiLanguageChoices().keys, ['en', 'hi']);
  });

  test('a registered language is offered, says it is unreviewed, and translates what it has', () {
    registerUiLanguage(const UiLanguage(code: 'xx', englishName: 'Testish', nativeName: 'Tést', table: {'My week': 'Mi wik'}));
    expect(uiLanguageChoices()['xx'], 'Tést (Testish, not yet reviewed)');
    setUiLanguage('xx');
    expect(uiLanguageCode, 'xx');
    expect(uiHindi, isFalse);
    expect(tr('My week'), 'Mi wik');
    expect(tr('A string the table lacks'), 'A string the table lacks');
    expect(trf('Due {date}', {'date': 'today'}), 'Due today');
  });

  test('a reviewed language is listed without the note', () {
    registerUiLanguage(const UiLanguage(
        code: 'xx', englishName: 'Testish', nativeName: 'Tést', table: {}, reviewed: true));
    expect(uiLanguageChoices()['xx'], 'Tést (Testish)');
  });

  test('a saved language nothing registered reads in English, never blank', () {
    setUiLanguage('zz');
    expect(tr('My week'), 'My week');
    expect(uiHindi, isFalse);
  });

  test('Hindi still translates', () {
    setUiLanguage('hi');
    expect(uiHindi, isTrue);
    expect(tr('My week'), 'मेरा सप्ताह');
  });

  test('Telugu is offered but marked unreviewed, and anything it lacks reads in English', () {
    registerTelugu();
    expect(uiLanguageChoices()['te'], 'తెలుగు (Telugu, not yet reviewed)');
    expect(teluguLanguage.reviewed, isFalse);
    setUiLanguage('te');
    expect(tr('Ask the tutor'), 'ట్యూటర్‌ను అడగండి');
    expect(trf('{student} may need support', {'student': 'Ravi'}), 'Raviకు సహాయం అవసరం కావచ్చు');
    expect(tr('A string Telugu lacks'), 'A string Telugu lacks');
  });
}
