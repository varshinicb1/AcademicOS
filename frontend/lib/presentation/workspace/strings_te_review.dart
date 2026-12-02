// LANG-2: Telugu for the student's tutor screens and the words around them.
//
// MACHINE-TRANSLATED. No native Telugu reader has reviewed this file. The language picker says "not yet
// reviewed" beside it and every string it lacks reads in English. Fix a line by editing its value; the English
// text is the key and must not change. When a native reader has been through it, set `reviewed: true` in
// [teluguLanguage]. Do not describe the app as available in Telugu to a school until then.
import 'strings.dart';

const teluguMachineTranslated = <String, String>{
  'Ask the tutor': 'ట్యూటర్‌ను అడగండి',
  'Answers come from your class material': 'సమాధానాలు మీ తరగతి పాఠ్య సామగ్రి నుండి వస్తాయి',
  'If it is not in your class material, the tutor will say so instead of guessing.':
      'అది మీ తరగతి పాఠ్య సామగ్రిలో లేకపోతే, ట్యూటర్ ఊహించకుండా అదే చెబుతుంది.',
  'Your teacher can see what you ask.': 'మీరు అడిగినది మీ ఉపాధ్యాయులు చూడగలరు.',
  'Pick a subject and ask your doubt below.': 'ఒక సబ్జెక్టు ఎంచుకుని మీ సందేహాన్ని క్రింద అడగండి.',
  'Type your doubt': 'మీ సందేహాన్ని టైప్ చేయండి',
  'Ask': 'అడగండి',
  'You are not alone': 'మీరు ఒంటరి కాదు',
  'Not in your class material': 'మీ తరగతి పాఠ్య సామగ్రిలో లేదు',
  'From your class material': 'మీ తరగతి పాఠ్య సామగ్రి నుండి',
  'Student doubts': 'విద్యార్థుల సందేహాలు',
  'All doubts': 'అన్ని సందేహాలు',
  'Needs a look': 'పరిశీలన అవసరం',
  'No doubts yet.': 'ఇంకా సందేహాలు లేవు.',
  '{student} may need support': '{student}కు సహాయం అవసరం కావచ్చు',
  'Please see them today. The tutor gave a caring reply and a helpline.':
      'దయచేసి ఈ రోజే వారిని కలవండి. ట్యూటర్ ఆప్యాయంగా సమాధానమిచ్చి హెల్ప్‌లైన్ ఇచ్చింది.',
  'The tutor would not guess: this is not in the class material.':
      'ట్యూటర్ ఊహించలేదు: ఇది తరగతి పాఠ్య సామగ్రిలో లేదు.',
  'Safeguarding reply sent.': 'భద్రతా సమాధానం పంపబడింది.',
  'Language': 'భాష',
  'Science': 'సైన్స్',
  'Mathematics': 'గణితం',
  'English': 'ఇంగ్లీష్',
  'Hindi': 'హిందీ',
};

const teluguLanguage = UiLanguage(
    code: 'te', englishName: 'Telugu', nativeName: 'తెలుగు', table: teluguMachineTranslated, reviewed: false);

/// Offer Telugu in the language picker, marked as not yet reviewed.
void registerTelugu() => registerUiLanguage(teluguLanguage);
