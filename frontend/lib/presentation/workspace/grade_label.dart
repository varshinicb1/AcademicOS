import 'strings.dart';

/// A class's name as a person says it. The server numbers the pre-primary
/// years Nursery -2, LKG -1 and UKG 0 (curriculum/grade_labels.py) so they
/// sort before class 1; showing the number would read "Class -1".
String gradeLabel(int grade) => switch (grade) {
      -2 => tr('Nursery'),
      -1 => 'LKG',
      0 => 'UKG',
      _ => '${tr('Class')} $grade',
    };

/// A section's short name, "LKG-A" or "10-B".
String sectionLabel(int grade, String name) => grade <= 0 ? '${gradeLabel(grade)}-$name' : '$grade-$name';
