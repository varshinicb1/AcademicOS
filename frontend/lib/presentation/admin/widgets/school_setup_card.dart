import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../../core/constants/release_scope.dart';
import '../../../data/datasources/api/curriculum_api.dart';
import '../../shared/widgets/common_widgets.dart';
import '../../workspace/notice.dart';
import 'terms_card.dart';
import '../../workspace/strings.dart';

/// A new school's first step on the web: its academic year and the CBSE
/// classes this release serves, with their subjects, books and chapters, and
/// how many sections each class has (M1.1; 1 gives each class section A).
///
/// The admin console opened on "No curriculum yet. Seed the curriculum ..."
/// and nothing on the web could seed it -- only the API could (audit D27), so
/// a school onboarded the documented way had no classes, no calendar and no
/// term. This runs the same idempotent seed the API offers
/// (POST /curriculum/seed/cbse), one class at a time: a class that fails can
/// be retried and the ones already set up are reused, not duplicated.
///
/// Classes 6-10 have CBSE syllabus files and always get their subjects.
/// Classes 1-5 get subjects only where the server holds their NCERT books;
/// a deployment without them creates those classes with sections and no
/// subjects. The card said "with their subjects, books, chapters" for all
/// ten, and the summary that showed "Class 1: 0 subjects" vanished the moment
/// the last class was done (QA S-03, 2026-10-01). It now says so before and
/// after, and the summary stays until the principal presses Continue.
class SchoolSetupCard extends StatefulWidget {
  final CurriculumApi api;

  /// The school's year, when one exists without classes: its label and dates
  /// are reused so the seed adds classes to it rather than a second year.
  final AcademicYearSummary? year;

  /// Pressed Continue after every class was set up.
  final VoidCallback onDone;

  /// Today, for the default year; a test passes a fixed date.
  final DateTime? today;

  const SchoolSetupCard({super.key, required this.api, required this.onDone, this.year, this.today});

  /// The CBSE session containing [today]: 1 April to 31 March, labelled
  /// "2026-27".
  static (String, String, String) sessionFor(DateTime today) {
    final first = today.month >= 4 ? today.year : today.year - 1;
    final label = '$first-${((first + 1) % 100).toString().padLeft(2, '0')}';
    return (label, '$first-04-01', '${first + 1}-03-31');
  }

  static const maxSectionsPerClass = 10;

  /// The first class with a CBSE syllabus file: below it, a class's subjects
  /// come from its NCERT books, which a server may not hold.
  static const firstSyllabusClass = 6;

  /// "Class 3", "Classes 1 to 5", "Classes 1, 3 and 4".
  static String classesLabel(List<int> grades) {
    final g = [...grades]..sort();
    if (g.isEmpty) return '';
    if (g.length == 1) return trf('Class {single}', {'single': g.single});
    final run = g.last - g.first == g.length - 1;
    if (run && g.length > 2) return trf('Classes {first} to {last}', {'first': g.first, 'last': g.last});
    return trf('Classes {join} and {last}', {'join': g.take(g.length - 1).join(', '), 'last': g.last});
  }

  /// The sections a class set up with [count] sections has: A, B, C, ...
  static List<String> sectionNames(int count) =>
      [for (var i = 0; i < count; i++) String.fromCharCode('A'.codeUnitAt(0) + i)];

  @override
  State<SchoolSetupCard> createState() => _SchoolSetupCardState();
}

class _SchoolSetupCardState extends State<SchoolSetupCard> {
  late final TextEditingController _label;
  late final TextEditingController _start;
  late final TextEditingController _end;
  final _sections = TextEditingController(text: '1');
  // The name printed at the top of every paper (EX-5, audit D41).
  final _schoolName = TextEditingController();
  // The name School profile already saved: shown here rather than asking for
  // it again blank (QA S-09), and not sent again unless it is changed.
  String? _savedName;
  String? _nameNote;
  bool _busy = false;
  bool _finished = false;
  String? _progress;
  String? _error;
  final List<String> _done = [];
  // Classes the server set up with no subjects (no NCERT books for them here).
  final List<int> _empty = [];

  @override
  void initState() {
    super.initState();
    final y = widget.year;
    final (label, start, end) = SchoolSetupCard.sessionFor(widget.today ?? DateTime.now());
    _label = TextEditingController(text: y?.label.isNotEmpty == true ? y!.label : label);
    _start = TextEditingController(text: y?.startDate ?? start);
    _end = TextEditingController(text: y?.endDate ?? end);
    _loadName();
  }

  Future<void> _loadName() async {
    try {
      final name = await widget.api.schoolName();
      if (!mounted || name == null) return;
      setState(() {
        _savedName = name;
        if (_schoolName.text.trim().isEmpty) _schoolName.text = name;
      });
    } catch (e) {
      if (mounted) setState(() => _nameNote = trf('The saved name could not be read: {e}', {'e': serverErrorMessage(e)}));
    }
  }

  @override
  void dispose() {
    _label.dispose();
    _start.dispose();
    _end.dispose();
    _sections.dispose();
    _schoolName.dispose();
    super.dispose();
  }

  Future<void> _run() async {
    final label = _label.text.trim(), start = _start.text.trim(), end = _end.text.trim();
    final s = DateTime.tryParse(start), e = DateTime.tryParse(end);
    if (label.isEmpty || s == null || e == null || start.length != 10 || end.length != 10) {
      setState(() => _error = tr('Give the year a name and its first and last day as YYYY-MM-DD.'));
      return;
    }
    if (!e.isAfter(s)) {
      setState(() => _error = tr('The year ends before it starts.'));
      return;
    }
    final perClass = int.tryParse(_sections.text.trim());
    if (perClass == null || perClass < 1 || perClass > SchoolSetupCard.maxSectionsPerClass) {
      setState(() => _error = trf('Sections per class is a whole number from 1 to {maxSectionsPerClass}.', {'maxSectionsPerClass': SchoolSetupCard.maxSectionsPerClass}));
      return;
    }
    final wanted = SchoolSetupCard.sectionNames(perClass);
    final schoolName = _schoolName.text.trim();
    setState(() {
      _busy = true;
      _error = null;
      _done.clear();
      _empty.clear();
    });
    if (schoolName.isNotEmpty && schoolName != _savedName) {
      try {
        await widget.api.setSchoolName(schoolName);
      } catch (err) {
        if (!mounted) return;
        setState(() {
          _busy = false;
          _error = trf("The school's name was not saved: {err} Nothing else was set up yet.", {'err': serverErrorMessage(err)});
        });
        return;
      }
    }
    for (final (i, grade) in releaseGrades.indexed) {
      setState(() => _progress = trf('Setting up Class {grade} ({i} of {n})...', {'grade': grade, 'i': i + 1, 'n': releaseGrades.length}));
      try {
        final r = await widget.api.seedCbseClass(grade: grade, yearLabel: label, startDate: start, endDate: end);
        if (perClass > 1) {
          // A class is seeded with section A. The rest are added unless the
          // class has them already, so pressing again after a failure adds
          // only what is missing. Read after this class's seed, which is what
          // made its A.
          final existing = await widget.api.sections(r.academicYearId);
          final have = {
            for (final sec in existing.where((sec) => sec.gradeId == r.gradeId)) sec.name.toUpperCase()
          };
          for (final name in wanted.where((n) => !have.contains(n))) {
            await widget.api.createSection(r.gradeId, name: name);
          }
        }
        final sections = perClass > 1 ? trf('sections {first} to {last}', {'first': wanted.first, 'last': wanted.last}) : tr('section A');
        if (r.subjectsSeeded == 0) _empty.add(grade);
        setState(() => _done.add(r.subjectsSeeded == 0
            ? trf('Class {grade}: {sections}, no subjects', {'grade': grade, 'sections': sections})
            : trf('Class {grade}: {subjectsSeeded} {subjectsSeeded2}, {chaptersSeeded} {chaptersSeeded2}, {sections}', {'grade': grade, 'subjectsSeeded': r.subjectsSeeded, 'subjectsSeeded2': tr(r.subjectsSeeded == 1 ? 'subject' : 'subjects'), 'chaptersSeeded': r.chaptersSeeded, 'chaptersSeeded2': tr(r.chaptersSeeded == 1 ? 'chapter' : 'chapters'), 'sections': sections})));
      } catch (err) {
        if (!mounted) return;
        setState(() {
          _busy = false;
          _progress = null;
          _error = trf('Class {grade} was not set up: {err} {n}Press the button again to continue.', {'grade': grade, 'err': serverErrorMessage(err), 'n': _done.isEmpty ? '' : tr('The classes before it are set up; ')});
        });
        return;
      }
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _progress = null;
      _finished = true;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    final classes = trf('{first} to {last}', {'first': releaseGrades.first, 'last': releaseGrades.last});
    final withSyllabus = [for (final g in releaseGrades) if (g >= SchoolSetupCard.firstSyllabusClass) g];
    final booksOnly = [for (final g in releaseGrades) if (g < SchoolSetupCard.firstSyllabusClass) g];
    if (_finished) return _summary(theme, muted, classes);
    return AppCard(
      key: const ValueKey('school-setup-card'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(tr('Set up your school year'), style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600)),
          const Gap(4),
          Text(
            [
              trf('Creates the academic year and classes {classes} with their sections.', {'classes': classes}),
              if (withSyllabus.isNotEmpty)
                trf('{withSyllabus} come with their CBSE subjects, books and chapters.', {'withSyllabus': SchoolSetupCard.classesLabel(withSyllabus)}),
              if (booksOnly.isNotEmpty)
                trf('{booksOnly} get subjects only if this server holds their NCERT books; otherwise they are set up with sections and no subjects. The summary at the end says which.', {'booksOnly': SchoolSetupCard.classesLabel(booksOnly)}),
              tr("Then add your calendar rules and terms on Calendar & Setup, and choose each subject's book edition and each section's class teacher on Roster."),
            ].join(' '),
            key: const ValueKey('setup-explainer'),
            style: muted,
          ),
          const Gap(12),
          TextField(
            key: const ValueKey('setup-school-name'),
            controller: _schoolName,
            enabled: !_busy,
            decoration: InputDecoration(
              labelText: tr('School name'),
              hintText: tr('Sunrise Public School'),
              helperText: _nameNote ??
                  tr('Printed at the top of every paper. You can change it later on School profile.'),
              helperMaxLines: 3,
            ),
          ),
          const Gap(12),
          TextField(
            key: const ValueKey('setup-label'),
            controller: _label,
            enabled: !_busy,
            decoration: InputDecoration(labelText: tr('Academic year'), hintText: '2026-27'),
          ),
          const Gap(12),
          TextField(
            key: const ValueKey('setup-start'),
            controller: _start,
            enabled: !_busy,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(labelText: tr('First day'), hintText: tr('YYYY-MM-DD')),
          ),
          const Gap(12),
          TextField(
            key: const ValueKey('setup-end'),
            controller: _end,
            enabled: !_busy,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(labelText: tr('Last day'), hintText: tr('YYYY-MM-DD')),
          ),
          if (_start.text.isNotEmpty && _end.text.isNotEmpty) ...[
            const Gap(4),
            Text(trf('{trim} to {trim2}', {'trim': TermsCard.readable(_start.text.trim()), 'trim2': TermsCard.readable(_end.text.trim())}), style: muted),
          ],
          const Gap(12),
          TextField(
            key: const ValueKey('setup-sections'),
            controller: _sections,
            enabled: !_busy,
            keyboardType: TextInputType.number,
            decoration: InputDecoration(
              labelText: tr('Sections per class'),
              helperText: tr('1 gives each class section A; 3 gives A, B and C. You can add more later.'),
            ),
          ),
          if (_progress != null) ...[
            const Gap(12),
            Text(_progress!, key: const ValueKey('setup-progress')),
            const Gap(4),
            const LinearProgressIndicator(),
          ],
          for (final (i, line) in _done.indexed) Text(line, key: ValueKey('setup-done-$i'), style: muted),
          if (_error != null) ...[
            const Gap(8),
            Text(_error!, key: const ValueKey('setup-error'), style: TextStyle(color: theme.colorScheme.error)),
          ],
          const Gap(12),
          FilledButton.icon(
            key: const ValueKey('setup-run'),
            onPressed: _busy ? null : _run,
            style: phoneTapTarget(context),
            icon: const Icon(Icons.school_outlined),
            label: Text(trf('Set up classes {classes}', {'classes': classes})),
          ),
        ],
      ),
    );
  }

  /// What every class got, kept on screen until the principal moves on.
  Widget _summary(ThemeData theme, TextStyle? muted, String classes) {
    final empty = SchoolSetupCard.classesLabel(_empty);
    return AppCard(
      key: const ValueKey('school-setup-card'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(trf('Classes {classes} are set up', {'classes': classes}), key: const ValueKey('setup-finished'),
              style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600)),
          const Gap(8),
          for (final (i, line) in _done.indexed) Text(line, key: ValueKey('setup-done-$i'), style: muted),
          if (_empty.isNotEmpty) ...[
            const Gap(12),
            Notice(
              key: const ValueKey('setup-empty-classes'),
              kind: NoticeKind.warning,
              title: trf('{empty} {n} no subjects: this server holds no NCERT books for {n2}.', {'empty': empty, 'n': _empty.length == 1 ? 'has' : 'have', 'n2': _empty.length == 1 ? 'it' : 'them'}),
              lines: [
                tr('Their sections are ready, so students can join them.'),
                tr('Timetables and lesson plans need subjects, so these classes cannot have them until their books are added. Ask AcademicOS to add them.'),
              ],
            ),
          ],
          const Gap(12),
          Text(tr('Next: add your calendar rules and terms on Calendar & Setup, then invite your teachers.'),
              style: muted),
          const Gap(12),
          FilledButton.icon(
            key: const ValueKey('setup-continue'),
            onPressed: widget.onDone,
            style: phoneTapTarget(context),
            icon: const Icon(Icons.arrow_forward),
            label: Text(tr('Continue')),
          ),
        ],
      ),
    );
  }
}
