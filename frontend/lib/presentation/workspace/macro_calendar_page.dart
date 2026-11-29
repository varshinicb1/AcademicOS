import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../core/session/current_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/readable.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'macro_shared.dart';
import 'notice.dart';
import 'ops_api.dart';
import 'strings.dart';

/// Macro calendar (MS-7 .. MS-9, MS-14): the year month by month -- how many
/// days are working and teaching days once offs, holidays and exams are
/// taken out -- and, for one section's subject, the year plan laid on it:
/// each month's teaching, buffer and assessment periods, the lessons in it
/// and where each carries over, what does not fit, and the pace against
/// the plan with what to do about it. The principal sets a summative's
/// revision and exam days from here.
class MacroCalendarPage extends StatefulWidget {
  const MacroCalendarPage({super.key});

  @override
  State<MacroCalendarPage> createState() => _MacroCalendarPageState();
}

class _MacroCalendarPageState extends State<MacroCalendarPage> {
  late Future<MacroSchool> _school = MacroSchool.load();
  int? _grade;
  late Future<Map<String, dynamic>> _summary = _loadSummary();
  String? _sectionId;
  String? _subjectId;
  Future<List<Map<String, dynamic>>>? _subjects;

  Future<Map<String, dynamic>> _loadSummary() =>
      Ops.map('$macroBase/calendar-summary', query: {if (_grade != null) 'grade': _grade});

  void _pickGrade(int? g) => setState(() {
        _grade = g;
        _summary = _loadSummary();
      });

  void _pickSection(MacroSchool school, String? id) => setState(() {
        _sectionId = id;
        _subjectId = null;
        _subjects = id == null ? null : Ops.list('/curriculum/grades/${school.section(id)['gradeId']}/subjects');
      });

  Future<void> _openSummative(MacroSchool school) async {
    final applied = await showDialog<bool>(
      context: context,
      builder: (_) => SummativeDaysDialog(grades: school.grades),
    );
    if (applied == true && mounted) setState(() { _summary = _loadSummary(); });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Macro calendar'))),
      body: FutureBuilder<MacroSchool>(
        future: _school,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) return const LoadingIndicator();
          if (snap.hasError) {
            return ErrorDisplay(message: serverErrorMessage(snap.error!),
                onRetry: () => setState(() { _school = MacroSchool.load(); }));
          }
          final school = snap.data!;
          final theme = Theme.of(context);
          return ListView(padding: const EdgeInsets.all(16), children: [
            Text(tr('The year month by month, and the plan of one section\'s subject laid on it.'),
                style: theme.textTheme.bodySmall),
            const Gap(12),
            Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
              SizedBox(
                width: 240,
                child: DropdownButtonFormField<int?>(
                  key: const ValueKey('macro-cal-grade'),
                  initialValue: _grade,
                  isExpanded: true,
                  decoration: InputDecoration(labelText: tr('Days for')),
                  items: [
                    DropdownMenuItem<int?>(value: null, child: Text(tr('Every class'))),
                    for (final g in school.grades)
                      DropdownMenuItem<int?>(value: g, child: Text(tr('Class {n}').replaceAll('{n}', '$g'))),
                  ],
                  onChanged: _pickGrade,
                ),
              ),
              if (CurrentSession.role == 'principal')
                OutlinedButton.icon(
                  key: const ValueKey('macro-summative-open'),
                  style: phoneTapTarget(context),
                  onPressed: () => _openSummative(school),
                  icon: const Icon(Icons.event_busy_outlined),
                  label: Text(tr('Summative exam days')),
                ),
            ]),
            const Gap(12),
            FutureBuilder<Map<String, dynamic>>(
              key: ValueKey('macro-summary-$_grade'),
              future: _summary,
              builder: (context, s) {
                if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                if (s.hasError) {
                  return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!),
                      action: OutlinedButton(onPressed: () => setState(() { _summary = _loadSummary(); }),
                          child: Text(tr('Try again'))));
                }
                return _MonthDays(summary: s.data!);
              },
            ),
            const Gap(24),
            Text(tr('A section\'s year plan'), style: theme.textTheme.titleMedium),
            const Gap(8),
            if (school.sections.isEmpty)
              Text(tr('Set up the classes and their sections first.'))
            else ...[
              DropdownButtonFormField<String>(
                key: const ValueKey('macro-section'),
                initialValue: _sectionId,
                isExpanded: true,
                decoration: InputDecoration(labelText: tr('Section')),
                items: [
                  for (final s in school.sections)
                    DropdownMenuItem(value: s['id'] as String, child: Text(school.sectionLabel(s['id'] as String))),
                ],
                onChanged: (id) => _pickSection(school, id),
              ),
              const Gap(12),
              if (_subjects != null)
                FutureBuilder<List<Map<String, dynamic>>>(
                  key: ValueKey('macro-subjects-$_sectionId'),
                  future: _subjects,
                  builder: (context, s) {
                    if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                    if (s.hasError) return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!));
                    final subjects = s.data!;
                    if (subjects.isEmpty) return Text(tr('This class has no subjects yet.'));
                    return DropdownButtonFormField<String>(
                      key: ValueKey('macro-subject-$_sectionId'),
                      initialValue: _subjectId,
                      isExpanded: true,
                      decoration: InputDecoration(labelText: tr('Subject')),
                      items: [
                        for (final subj in subjects)
                          DropdownMenuItem(value: subj['id'] as String, child: Text('${subj['name']}')),
                      ],
                      onChanged: (id) => setState(() => _subjectId = id),
                    );
                  },
                ),
              if (_sectionId != null && _subjectId != null) ...[
                const Gap(16),
                _PlanView(key: ValueKey('macro-plan-$_sectionId-$_subjectId'), sectionId: _sectionId!,
                    subjectId: _subjectId!),
              ],
            ],
          ]);
        },
      ),
    );
  }
}

/// The calendar-summary months as a table, scrolled sideways on a phone.
class _MonthDays extends StatelessWidget {
  final Map<String, dynamic> summary;
  const _MonthDays({required this.summary});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final months = [for (final m in (summary['months'] as List? ?? const [])) Map<String, dynamic>.from(m as Map)];
    if (months.isEmpty) {
      return Text(tr('The year has no months yet: set its start and end dates under Calendar and terms.'));
    }
    const cols = ['calendarDays', 'weeklyOffs', 'holidays', 'examDays', 'workingDays', 'teachingDays', 'halfDays',
      'compensatoryDays', 'events'];
    final heads = [tr('Days'), tr('Weekly offs'), tr('Holidays'), tr('Exam days'), tr('Working days'),
      tr('Teaching days'), tr('Half days'), tr('Make-up days'), tr('Events')];
    int total(String k) => months.fold(0, (n, m) => n + ((m[k] as num?)?.toInt() ?? 0));
    final weeks = summary['effectiveWeeks'];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: DataTable(
          key: const ValueKey('macro-months'),
          headingRowHeight: 40,
          dataRowMinHeight: 32,
          dataRowMaxHeight: 40,
          columnSpacing: 16,
          columns: [
            DataColumn(label: Text(tr('Month'))),
            for (final h in heads) DataColumn(label: Text(h), numeric: true),
          ],
          rows: [
            for (final m in months)
              DataRow(cells: [
                DataCell(Text(monthLabel('${m['month']}'))),
                for (final c in cols) DataCell(Text('${m[c] ?? 0}')),
              ]),
            DataRow(cells: [
              DataCell(Text(tr('Year'), style: const TextStyle(fontWeight: FontWeight.w600))),
              for (final c in cols)
                DataCell(Text('${total(c)}', style: const TextStyle(fontWeight: FontWeight.w600))),
            ]),
          ],
        ),
      ),
      const Gap(8),
      Text(
        weeks == null
            ? tr('{n} teaching days in the year. Save planning settings to see them as teaching weeks.')
                .replaceAll('{n}', '${summary['teachingDays'] ?? total('teachingDays')}')
            : tr('{n} teaching days in the year: {w} weeks of {d} working days.')
                .replaceAll('{n}', '${summary['teachingDays'] ?? total('teachingDays')}')
                .replaceAll('{w}', '$weeks')
                .replaceAll('{d}', '${summary['workingDaysPerWeek']}'),
        key: const ValueKey('macro-weeks'),
        style: theme.textTheme.bodySmall,
      ),
    ]);
  }
}

/// One section's subject: its chosen book, then the plan of it.
class _PlanView extends StatefulWidget {
  final String sectionId;
  final String subjectId;
  const _PlanView({super.key, required this.sectionId, required this.subjectId});

  @override
  State<_PlanView> createState() => _PlanViewState();
}

class _PlanViewState extends State<_PlanView> {
  late Future<Map<String, dynamic>?> _plan = _load();

  Future<Map<String, dynamic>?> _load() async {
    final Map<String, dynamic> book;
    try {
      book = await Ops.map('/curriculum/subjects/${widget.subjectId}/selected-book');
    } on OpsError catch (e) {
      // 404: no edition chosen yet -- said on the page, not as a failure.
      if (e.status == 404) return null;
      rethrow;
    }
    return Ops.map('$macroBase/plan', query: {'bookId': book['id'], 'sectionId': widget.sectionId});
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>?>(
      future: _plan,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) return const LinearProgressIndicator();
        if (snap.hasError) {
          return Notice(kind: NoticeKind.danger, title: serverErrorMessage(snap.error!),
              action: OutlinedButton(onPressed: () => setState(() { _plan = _load(); }), child: Text(tr('Try again'))));
        }
        final plan = snap.data;
        if (plan == null) {
          return Notice(key: const ValueKey('macro-plan-no-book'), kind: NoticeKind.warning,
              title: tr('This subject has no chosen book yet.'),
              lines: [tr('Choose its edition under Book editions on the admin console\'s Roster tab, then come back.')]);
        }
        return _PlanBody(plan: plan);
      },
    );
  }
}

class _PlanBody extends StatelessWidget {
  final Map<String, dynamic> plan;
  const _PlanBody({required this.plan});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final months = [for (final m in (plan['months'] as List? ?? const [])) Map<String, dynamic>.from(m as Map)];
    final shortfall = [for (final s in (plan['shortfall'] as List? ?? const [])) Map<String, dynamic>.from(s as Map)];
    final warnings = [for (final w in (plan['warnings'] as List? ?? const [])) '$w'];
    final provisional = [for (final p in (plan['provisional'] as List? ?? const [])) '$p'];
    final pace = Map<String, dynamic>.from(plan['pace'] as Map? ?? const {});
    final (paceKind, paceTitle) = switch (pace['status']) {
      'on_track' => (NoticeKind.success, tr('On track')),
      'using_buffer' => (NoticeKind.warning, tr('Using the buffer')),
      'behind' => (NoticeKind.danger, tr('Behind the plan')),
      _ => (NoticeKind.info, tr('Pace')),
    };
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(
        tr('{p} periods in the year: {t} teaching, {b} buffer, {a} for assessments. The book needs {n}.')
            .replaceAll('{p}', '${plan['periods']}')
            .replaceAll('{t}', '${plan['teachingPeriods']}')
            .replaceAll('{b}', '${plan['bufferPeriods']}')
            .replaceAll('{a}', '${plan['paPeriods']}')
            .replaceAll('{n}', '${plan['periodsNeeded']}'),
        key: const ValueKey('macro-plan-summary'),
        style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
      ),
      const Gap(8),
      if (pace.isNotEmpty)
        Notice(
          key: ValueKey('macro-pace-${pace['status']}'),
          kind: paceKind,
          title: paceTitle,
          lines: [
            if ('${pace['explanation'] ?? ''}'.isNotEmpty) '${pace['explanation']}',
            if (pace['action'] != null && '${pace['action']}'.isNotEmpty) '${pace['action']}',
          ],
        ),
      if (provisional.isNotEmpty) ...[
        const Gap(8),
        Notice(key: const ValueKey('macro-plan-provisional'), kind: NoticeKind.info,
            title: tr('This plan uses suggested values the school has not confirmed:'),
            lines: [for (final p in provisional) policyName(p)]),
      ],
      if (shortfall.isNotEmpty) ...[
        const Gap(8),
        Notice(
          key: const ValueKey('macro-shortfall'),
          kind: NoticeKind.danger,
          title: tr('Does not fit in the year: give the subject more periods or fewer subtopics.'),
          lines: firstFew([for (final s in shortfall) '${s['name']} (${plural((s['periods'] as num).toInt(), tr('period'))})']),
        ),
      ],
      if (warnings.isNotEmpty) ...[
        const Gap(8),
        Notice(key: const ValueKey('macro-plan-warnings'), kind: NoticeKind.warning,
            title: tr('Worth a look:'), lines: warnings),
      ],
      const Gap(12),
      if (months.isEmpty) Text(tr('No periods are planned in any month yet.')),
      LayoutBuilder(builder: (context, c) {
        final width = c.maxWidth >= 900 ? (c.maxWidth - 12) / 2 : c.maxWidth;
        return Wrap(spacing: 12, runSpacing: 12, children: [
          for (final m in months) SizedBox(width: width, child: _MonthCard(month: m)),
        ]);
      }),
    ]);
  }
}

class _MonthCard extends StatelessWidget {
  final Map<String, dynamic> month;
  const _MonthCard({required this.month});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final lessons = [for (final l in (month['lessons'] as List? ?? const [])) Map<String, dynamic>.from(l as Map)];
    int n(String k) => (month[k] as num?)?.toInt() ?? 0;
    final pa = n('paRevision') + n('paExam');
    return AppCard(
      key: ValueKey('macro-month-${month['month']}'),
      margin: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(monthLabel('${month['month']}'), style: theme.textTheme.titleSmall),
        const Gap(4),
        Text(
          [
            tr('{n} teaching').replaceAll('{n}', '${n('teaching')}'),
            tr('{n} buffer').replaceAll('{n}', '${n('buffer')}'),
            tr('{n} assessment').replaceAll('{n}', '$pa'),
            if (n('unusedTeaching') > 0) tr('{n} unused').replaceAll('{n}', '${n('unusedTeaching')}'),
          ].join(' · '),
          style: theme.textTheme.bodySmall,
        ),
        const Gap(8),
        if (lessons.isEmpty)
          Text(tr('No lessons this month.'), style: theme.textTheme.bodySmall)
        else
          for (final l in lessons)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(
                  tr('{name}: {p} of {t} periods')
                      .replaceAll('{name}', '${l['name']}')
                      .replaceAll('{p}', '${l['periods']}')
                      .replaceAll('{t}', '${l['totalPeriods']}'),
                  style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
                ),
                Text(
                  l['firstSubtopic'] == l['lastSubtopic']
                      ? '${l['firstSubtopic']}'
                      : tr('{a} to {b}').replaceAll('{a}', '${l['firstSubtopic']}').replaceAll('{b}', '${l['lastSubtopic']}'),
                  style: theme.textTheme.bodySmall,
                ),
                if (l['continuesFrom'] != null || l['continuesInto'] != null)
                  Text(
                    [
                      if (l['continuesFrom'] != null)
                        tr('continues from {m}').replaceAll('{m}', monthLabel('${l['continuesFrom']}')),
                      if (l['continuesInto'] != null)
                        tr('continues into {m}').replaceAll('{m}', monthLabel('${l['continuesInto']}')),
                    ].join('; '),
                    style: theme.textTheme.bodySmall?.copyWith(fontStyle: FontStyle.italic),
                  ),
              ]),
            ),
      ]),
    );
  }
}

/// A summative's revision and exam days (MS-8), counted on working days from
/// its first exam day. Preview shows the days; Apply, after a confirmation,
/// writes them to the calendar as exam windows, which stop teaching on them
/// and lay again the plans they touch. Pops true once applied.
class SummativeDaysDialog extends StatefulWidget {
  final List<int> grades;
  const SummativeDaysDialog({super.key, required this.grades});

  @override
  State<SummativeDaysDialog> createState() => _SummativeDaysDialogState();
}

class _SummativeDaysDialogState extends State<SummativeDaysDialog> {
  final _label = TextEditingController();
  DateTime? _start;
  final Set<int> _grades = {};
  bool _busy = false;
  String? _error;
  Map<String, dynamic>? _preview;

  @override
  void dispose() {
    _label.dispose();
    super.dispose();
  }

  Map<String, dynamic> _body(bool apply) => {
        'label': _label.text.trim(),
        'start': isoDate(_start!),
        if (_grades.isNotEmpty) 'grades': (_grades.toList()..sort()),
        'apply': apply,
      };

  String? _missing() {
    if (_label.text.trim().isEmpty) return tr('Give the exam a name, such as "Half-yearly".');
    if (_start == null) return tr('Choose the first exam day.');
    return null;
  }

  Future<void> _send(bool apply) async {
    final missing = _missing();
    if (missing != null) {
      setState(() => _error = missing);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = Map<String, dynamic>.from(await Ops.post('$macroBase/summative-blocks', body: _body(apply)) as Map);
      if (!mounted) return;
      if (apply) {
        ScaffoldMessenger.maybeOf(context)
            ?.showSnackBar(SnackBar(content: Text(tr('The exam days are on the calendar.'))));
        Navigator.of(context).pop(true);
        return;
      }
      setState(() => _preview = r);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _confirmApply() async {
    final p = _preview!;
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        key: const ValueKey('macro-summative-confirm'),
        title: Text(tr('Put these days on the calendar?')),
        content: Text([
          ..._blockLines(p),
          if (_grades.isEmpty)
            tr('No class is taught on these days, and every plan is laid again around them.')
          else
            tr('These days stop teaching for {who}, and their plans are laid again around them.')
                .replaceAll('{who}', classesLabel(_grades.toList()..sort())),
        ].join(' ')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('macro-summative-confirm-yes'), onPressed: () => Navigator.pop(context, true),
              child: Text(tr('Apply'))),
        ],
      ),
    );
    if (ok == true && mounted) await _send(true);
  }

  List<String> _blockLines(Map<String, dynamic> p) {
    String range(Map b) => b['start'] == b['end']
        ? readableDate('${b['start']}')
        : tr('{a} to {b}').replaceAll('{a}', readableDate('${b['start']}')).replaceAll('{b}', readableDate('${b['end']}'));
    final rev = p['revision'] as Map?;
    final exam = p['exam'] as Map;
    return [
      if (rev != null)
        tr('Revision: {r} ({n} working days).').replaceAll('{r}', range(rev)).replaceAll('{n}', '${p['revisionDays']}'),
      tr('Exam: {r} ({n} working days).').replaceAll('{r}', range(exam)).replaceAll('{n}', '${p['examDays']}'),
    ];
  }

  Future<void> _pickStart() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _start ?? now,
      firstDate: DateTime(now.year - 1),
      lastDate: DateTime(now.year + 2),
    );
    if (picked != null && mounted) setState(() { _start = picked; _preview = null; });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AlertDialog(
      key: const ValueKey('macro-summative'),
      title: Text(tr('Summative exam days')),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('Revision days come just before the first exam day; both are counted on working days, as the '
                'planning settings say.'), style: theme.textTheme.bodySmall),
            const Gap(12),
            TextField(key: const ValueKey('macro-summative-label'), controller: _label, maxLength: 60,
                decoration: InputDecoration(labelText: tr('Exam name'), hintText: tr('Half-yearly'), counterText: ''),
                onChanged: (_) => setState(() => _preview = null)),
            const Gap(8),
            OutlinedButton.icon(
              key: const ValueKey('macro-summative-start'),
              style: phoneTapTarget(context),
              onPressed: _busy ? null : _pickStart,
              icon: const Icon(Icons.event_outlined),
              label: Text(_start == null
                  ? tr('Choose the first exam day')
                  : tr('First exam day: {d}').replaceAll('{d}', readableDate(isoDate(_start!)))),
            ),
            const Gap(12),
            Text(tr('Classes (none ticked: every class)'), style: theme.textTheme.titleSmall),
            const Gap(4),
            Wrap(spacing: 8, runSpacing: 4, children: [
              for (final g in widget.grades)
                FilterChip(
                  key: ValueKey('macro-summative-grade-$g'),
                  label: Text(tr('Class {n}').replaceAll('{n}', '$g')),
                  selected: _grades.contains(g),
                  onSelected: _busy
                      ? null
                      : (on) => setState(() {
                            on ? _grades.add(g) : _grades.remove(g);
                            _preview = null;
                          }),
                ),
            ]),
            if (_preview != null) ...[
              const Gap(12),
              Notice(key: const ValueKey('macro-summative-preview'), kind: NoticeKind.info,
                  title: tr('Nothing is saved yet. These would be the days:'), lines: _blockLines(_preview!)),
            ],
            if (_error != null) ...[
              const Gap(12),
              Notice(key: const ValueKey('macro-summative-error'), kind: NoticeKind.danger, title: _error!),
            ],
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
        OutlinedButton(key: const ValueKey('macro-summative-preview-run'), onPressed: _busy ? null : () => _send(false),
            child: Text(tr('Preview'))),
        FilledButton(key: const ValueKey('macro-summative-apply'),
            onPressed: _busy || _preview == null ? null : _confirmApply, child: Text(tr('Apply'))),
      ],
    );
  }
}
