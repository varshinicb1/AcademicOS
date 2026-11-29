import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/readable.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'macro_shared.dart';
import 'notice.dart';
import 'ops_api.dart';
import 'strings.dart';
import 'syllabus_shared.dart';

/// The exam syllabus (MS-9, MS-10): for the principal or the exams admin.
/// A draft scope proposes the chapters each class completed (or planned) by
/// a cutoff; every chapter shows how much was done and planned, the partly
/// taught ones are listed as a warning and never put in on their own, and
/// the draft's chapters can be changed before it is locked. Locking tells
/// the class's students and parents; reopening needs a reason and keeps the
/// locked version.
class ExamSyllabusPage extends StatefulWidget {
  const ExamSyllabusPage({super.key});

  @override
  State<ExamSyllabusPage> createState() => _ExamSyllabusPageState();
}

class _ExamSyllabusPageState extends State<ExamSyllabusPage> {
  late Future<MacroSchool> _school = MacroSchool.load();
  int? _grade;
  late Future<List<Map<String, dynamic>>> _locks = _loadLocks();
  String? _open;

  Future<List<Map<String, dynamic>>> _loadLocks() =>
      Ops.list('$syllabusBase/locks', query: {if (_grade != null) 'grade': _grade});

  void _reload({String? open}) => setState(() {
        _locks = _loadLocks();
        if (open != null) _open = open;
      });

  Future<void> _create(MacroSchool school) async {
    final made = await showDialog<Map<String, dynamic>>(
        context: context, builder: (_) => _NewScopeDialog(school: school));
    if (made != null && mounted) _reload(open: made['id'] as String);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Exam syllabus'))),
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
            Text(tr('Which chapters each exam covers. Lock a scope to publish it to the class; papers made from it '
                'use only its chapters.'), style: theme.textTheme.bodySmall),
            const Gap(12),
            Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
              SizedBox(
                width: 220,
                child: DropdownButtonFormField<int?>(
                  key: const ValueKey('xs-grade-filter'),
                  initialValue: _grade,
                  isExpanded: true,
                  decoration: InputDecoration(labelText: tr('Class')),
                  items: [
                    DropdownMenuItem<int?>(value: null, child: Text(tr('All classes'))),
                    for (final g in school.grades)
                      DropdownMenuItem<int?>(value: g, child: Text(trf('Class {n}', {'n': g}))),
                  ],
                  onChanged: (g) => setState(() {
                    _grade = g;
                    _locks = _loadLocks();
                  }),
                ),
              ),
              FilledButton.icon(
                key: const ValueKey('xs-new'),
                style: phoneTapTarget(context),
                onPressed: school.sections.isEmpty ? null : () => _create(school),
                icon: const Icon(Icons.add),
                label: Text(tr('New exam syllabus')),
              ),
            ]),
            if (school.sections.isEmpty) ...[
              const Gap(8),
              Text(tr('Set up the classes and their sections first.')),
            ],
            const Gap(16),
            FutureBuilder<List<Map<String, dynamic>>>(
              future: _locks,
              builder: (context, s) {
                if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                if (s.hasError) {
                  return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!),
                      action: OutlinedButton(onPressed: _reload, child: Text(tr('Try again'))));
                }
                final all = s.data!;
                final current = all.where((l) => l['status'] != 'superseded').toList();
                final earlier = all.where((l) => l['status'] == 'superseded').toList();
                if (all.isEmpty) {
                  return Text(tr('No exam syllabus yet. Start one with New exam syllabus.'),
                      key: const ValueKey('xs-empty'));
                }
                return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  for (final l in current) _tile(school, l),
                  if (earlier.isNotEmpty) ...[
                    const Gap(8),
                    Text(tr('Earlier locked versions'), style: theme.textTheme.titleSmall),
                    const Gap(8),
                    for (final l in earlier) _tile(school, l),
                  ],
                ]);
              },
            ),
          ]);
        },
      ),
    );
  }

  Widget _tile(MacroSchool school, Map<String, dynamic> l) {
    final theme = Theme.of(context);
    final id = l['id'] as String;
    final open = _open == id;
    final section = l['sectionId'] == null
        ? tr('every section')
        : school.sections.any((s) => s['id'] == l['sectionId'])
            ? school.sectionLabel(l['sectionId'] as String)
            : tr('one section');
    return AppCard(
      key: ValueKey('xs-scope-$id'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${l['label']} · ${l['subject']}', style: theme.textTheme.titleSmall),
              const Gap(4),
              Text(
                trf('Class {g}, {section} · chapters up to {date} · {basis}', {
                  'g': l['grade'],
                  'section': section,
                  'date': readableDate('${l['cutoffDate']}'),
                  'basis': l['basis'] == 'planned' ? tr('planned') : tr('completed'),
                }),
                style: theme.textTheme.bodySmall,
              ),
              Text(trf('{n} chapters in scope', {'n': (l['chapterIds'] as List? ?? const []).length}),
                  style: theme.textTheme.bodySmall),
            ]),
          ),
          const Gap(8),
          _StatusChip(status: '${l['status']}'),
        ]),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            key: ValueKey('xs-open-$id'),
            style: phoneTapTarget(context),
            onPressed: () => setState(() => _open = open ? null : id),
            icon: Icon(open ? Icons.expand_less : Icons.expand_more),
            label: Text(open ? tr('Close') : tr('Open')),
          ),
        ),
        if (open)
          _ScopeDetail(key: ValueKey('xs-detail-$id'), lockId: id, onChanged: (next) => _reload(open: next)),
      ]),
    );
  }
}

class _StatusChip extends StatelessWidget {
  final String status;
  const _StatusChip({required this.status});

  @override
  Widget build(BuildContext context) => ChipTag(
        icon: status == 'locked' ? Icons.lock_outline : null,
        label: switch (status) {
          'draft' => tr('Draft'),
          'locked' => tr('Locked'),
          _ => tr('Reopened'),
        },
      );
}

/// One scope in full: its chapters with what was done and planned by the
/// cutoff, the partly taught ones, and what can be done with it now.
class _ScopeDetail extends StatefulWidget {
  final String lockId;
  final void Function(String open) onChanged;
  const _ScopeDetail({super.key, required this.lockId, required this.onChanged});

  @override
  State<_ScopeDetail> createState() => _ScopeDetailState();
}

class _ScopeDetailState extends State<_ScopeDetail> {
  late Future<Map<String, dynamic>> _lock = _load();
  Set<String>? _chosen;
  bool _busy = false;
  String? _error;

  Future<Map<String, dynamic>> _load() async {
    final l = await Ops.map('$syllabusBase/locks/${widget.lockId}');
    _chosen = {for (final c in (l['chapterIds'] as List? ?? const [])) '$c'};
    return l;
  }

  Future<void> _act(Future<dynamic> Function() call, {required String done, bool reopen = false}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = Map<String, dynamic>.from(await call() as Map);
      if (!mounted) return;
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(content: Text(done)));
      if (reopen) {
        widget.onChanged(r['id'] as String);
      } else {
        setState(() { _lock = _load(); });
        widget.onChanged(widget.lockId);
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save(List<String> ordered) => _act(
      () => Ops.put('$syllabusBase/locks/${widget.lockId}', body: {'chapterIds': ordered}),
      done: tr('The draft\'s chapters are saved.'));

  Future<void> _lockIt(Map<String, dynamic> l) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        key: const ValueKey('xs-lock-confirm'),
        title: Text(trf('Lock {label}?', {'label': l['label']})),
        content: Text(tr('The class\'s students and parents are told its chapters, and papers made from it use '
            'only them. To change it later you reopen it, with a reason.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('xs-lock-yes'), onPressed: () => Navigator.pop(dialog, true),
              child: Text(tr('Lock'))),
        ],
      ),
    );
    if (ok == true && mounted) {
      await _act(() => Ops.post('$syllabusBase/locks/${widget.lockId}/lock'),
          done: tr('Locked. The class is told its exam syllabus.'));
    }
  }

  Future<void> _reopen(Map<String, dynamic> l) async {
    final reason = await showDialog<String>(context: context, builder: (_) => const _ReopenDialog());
    if (reason != null && mounted) {
      await _act(() => Ops.post('$syllabusBase/locks/${widget.lockId}/unlock', body: {'reason': reason}),
          done: tr('Reopened as a new draft. The locked version is kept.'), reopen: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>>(
      future: _lock,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) return const LinearProgressIndicator();
        if (snap.hasError) {
          return Notice(kind: NoticeKind.danger, title: serverErrorMessage(snap.error!),
              action: OutlinedButton(onPressed: () => setState(() { _lock = _load(); }), child: Text(tr('Try again'))));
        }
        final l = snap.data!;
        final theme = Theme.of(context);
        final draft = l['status'] == 'draft';
        final chapters = [for (final c in (l['chapters'] as List? ?? const [])) Map<String, dynamic>.from(c as Map)];
        final names = {for (final c in chapters) '${c['chapterId']}': '${c['name']}'};
        final partial = [for (final p in (l['partialChapters'] as List? ?? const [])) names['$p'] ?? ''];
        final chosen = _chosen ?? {};
        final saved = {for (final c in (l['chapterIds'] as List? ?? const [])) '$c'};
        final changed = chosen.length != saved.length || !chosen.containsAll(saved);
        final ordered = [for (final c in chapters) if (chosen.contains(c['chapterId'])) '${c['chapterId']}'];
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (partial.where((p) => p.isNotEmpty).isNotEmpty) ...[
            Notice(
              key: const ValueKey('xs-partial'),
              kind: NoticeKind.warning,
              title: tr('Partly taught by the cutoff. They are not in the scope unless you tick them:'),
              lines: [for (final p in partial) if (p.isNotEmpty) p],
            ),
            const Gap(8),
          ],
          if (l['status'] == 'superseded' && l['unlockReason'] != null) ...[
            Notice(kind: NoticeKind.info, title: trf('Reopened: {reason}', {'reason': l['unlockReason']})),
            const Gap(8),
          ],
          if (l['status'] == 'locked' && l['lockedAt'] != null) ...[
            Text(trf('Locked on {date}', {'date': readableDate('${l['lockedAt']}')}), style: theme.textTheme.bodySmall),
            const Gap(8),
          ],
          if (chapters.isEmpty) Text(tr('This book has no chapters yet.')),
          for (final c in chapters)
            CheckboxListTile(
              key: ValueKey('xs-ch-${c['chapterId']}'),
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              dense: true,
              value: chosen.contains(c['chapterId']),
              onChanged: !draft || _busy
                  ? null
                  : (on) => setState(() {
                        on == true ? chosen.add('${c['chapterId']}') : chosen.remove('${c['chapterId']}');
                        _chosen = chosen;
                      }),
              title: Text('${c['name']}'),
              subtitle: Text(trf('{done} of {total} done, {planned} planned by the cutoff',
                  {'done': c['completed'], 'total': c['subtopics'], 'planned': c['plannedByCutoff']})),
            ),
          if (_error != null) ...[
            const Gap(8),
            Notice(key: const ValueKey('xs-error'), kind: NoticeKind.danger, title: _error!),
          ],
          const Gap(8),
          Wrap(spacing: 12, runSpacing: 8, children: [
            if (draft) ...[
              OutlinedButton(
                key: const ValueKey('xs-save'),
                style: phoneTapTarget(context),
                onPressed: _busy || !changed ? null : () => _save(ordered),
                child: Text(tr('Save chapters')),
              ),
              FilledButton.icon(
                key: const ValueKey('xs-lock'),
                style: phoneTapTarget(context),
                onPressed: _busy || changed ? null : () => _lockIt(l),
                icon: const Icon(Icons.lock_outline),
                label: Text(tr('Lock')),
              ),
            ],
            if (l['status'] == 'locked')
              OutlinedButton.icon(
                key: const ValueKey('xs-reopen'),
                style: phoneTapTarget(context),
                onPressed: _busy ? null : () => _reopen(l),
                icon: const Icon(Icons.lock_open_outlined),
                label: Text(tr('Reopen')),
              ),
          ]),
          if (draft && changed) ...[
            const Gap(4),
            Text(tr('Save the chapters before you lock.'), style: theme.textTheme.bodySmall),
          ],
        ]);
      },
    );
  }
}

/// Asks why a locked scope is reopened; pops the reason, or null on Cancel.
class _ReopenDialog extends StatefulWidget {
  const _ReopenDialog();

  @override
  State<_ReopenDialog> createState() => _ReopenDialogState();
}

class _ReopenDialogState extends State<_ReopenDialog> {
  final _reason = TextEditingController();
  bool _short = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      key: const ValueKey('xs-reopen-dialog'),
      title: Text(tr('Reopen this exam syllabus?')),
      content: SizedBox(
        width: 400,
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tr('The locked version is kept. A new draft opens for you to change and lock again.')),
          const Gap(8),
          TextField(
            key: const ValueKey('xs-reopen-reason'),
            controller: _reason,
            maxLength: 300,
            autofocus: true,
            decoration: InputDecoration(
              labelText: tr('Why is it reopened?'),
              errorText: _short ? tr('Say why in a few words; it is kept with the locked version.') : null,
            ),
            onChanged: (_) { if (_short) setState(() => _short = false); },
          ),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
        FilledButton(
          key: const ValueKey('xs-reopen-yes'),
          onPressed: () {
            final r = _reason.text.trim();
            if (r.length < 3) {
              setState(() => _short = true);
              return;
            }
            Navigator.pop(context, r);
          },
          child: Text(tr('Reopen')),
        ),
      ],
    );
  }
}

/// A new draft scope: its name, the class and subject (whose chosen book it
/// is drawn from), one section or all, the cutoff and its basis. Pops the
/// draft the server made.
class _NewScopeDialog extends StatefulWidget {
  final MacroSchool school;
  const _NewScopeDialog({required this.school});

  @override
  State<_NewScopeDialog> createState() => _NewScopeDialogState();
}

class _NewScopeDialogState extends State<_NewScopeDialog> {
  final _label = TextEditingController();
  int? _grade;
  Future<List<Map<String, dynamic>>>? _subjects;
  String? _subjectId;
  String? _sectionId;
  DateTime? _cutoff;
  String _basis = 'completed';
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _label.dispose();
    super.dispose();
  }

  List<Map<String, dynamic>> _sectionsOf(int grade) =>
      widget.school.sections.where((s) => (s['gradeNumber'] as num).toInt() == grade).toList();

  void _pickGrade(int? g) => setState(() {
        _grade = g;
        _subjectId = null;
        _sectionId = null;
        _subjects = g == null ? null : Ops.list('/curriculum/grades/${_sectionsOf(g).first['gradeId']}/subjects');
      });

  String? _missing() {
    if (_label.text.trim().isEmpty) return tr('Give the exam a name, such as "Half-yearly".');
    if (_grade == null || _subjectId == null) return tr('Choose the class and the subject.');
    if (_cutoff == null) return tr('Choose the cutoff date.');
    return null;
  }

  Future<void> _create() async {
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
      final Map<String, dynamic> book;
      try {
        book = await Ops.map('/curriculum/subjects/$_subjectId/selected-book');
      } on OpsError catch (e) {
        if (e.status != 404) rethrow;
        throw OpsError(404, tr('This subject has no chosen book yet. Choose its edition under Book editions on the '
            'admin console\'s Roster tab, then come back.'));
      }
      final made = Map<String, dynamic>.from(await Ops.post('$syllabusBase/locks', body: {
        'label': _label.text.trim(),
        'bookId': book['id'],
        if (_sectionId != null) 'sectionId': _sectionId,
        'cutoffDate': isoDate(_cutoff!),
        'basis': _basis,
      }) as Map);
      if (mounted) Navigator.pop(context, made);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickCutoff() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _cutoff ?? now,
      firstDate: DateTime(now.year - 1),
      lastDate: DateTime(now.year + 2),
    );
    if (picked != null && mounted) setState(() => _cutoff = picked);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final grade = _grade;
    return AlertDialog(
      key: const ValueKey('xs-new-dialog'),
      title: Text(tr('New exam syllabus')),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('A draft proposes the chapters done (or planned) by the cutoff in every section it covers. You can '
                'change its chapters before you lock it.'), style: theme.textTheme.bodySmall),
            const Gap(12),
            TextField(key: const ValueKey('xs-label'), controller: _label, maxLength: 80,
                decoration: InputDecoration(labelText: tr('Exam name'), hintText: tr('Half-yearly'), counterText: '')),
            const Gap(8),
            DropdownButtonFormField<int>(
              key: const ValueKey('xs-grade'),
              initialValue: _grade,
              isExpanded: true,
              decoration: InputDecoration(labelText: tr('Class')),
              items: [
                for (final g in widget.school.grades)
                  DropdownMenuItem(value: g, child: Text(trf('Class {n}', {'n': g}))),
              ],
              onChanged: _busy ? null : _pickGrade,
            ),
            if (_subjects != null && grade != null) ...[
              const Gap(8),
              FutureBuilder<List<Map<String, dynamic>>>(
                key: ValueKey('xs-subjects-$grade'),
                future: _subjects,
                builder: (context, s) {
                  if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                  if (s.hasError) return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!));
                  if (s.data!.isEmpty) return Text(tr('This class has no subjects yet.'));
                  return DropdownButtonFormField<String>(
                    key: ValueKey('xs-subject-$grade'),
                    initialValue: _subjectId,
                    isExpanded: true,
                    decoration: InputDecoration(labelText: tr('Subject')),
                    items: [
                      for (final subj in s.data!)
                        DropdownMenuItem(value: subj['id'] as String, child: Text('${subj['name']}')),
                    ],
                    onChanged: _busy ? null : (id) => setState(() => _subjectId = id),
                  );
                },
              ),
              const Gap(8),
              DropdownButtonFormField<String?>(
                key: ValueKey('xs-section-$grade'),
                initialValue: _sectionId,
                isExpanded: true,
                decoration: InputDecoration(labelText: tr('Section')),
                items: [
                  DropdownMenuItem<String?>(value: null, child: Text(tr('Every section of the class'))),
                  for (final s in _sectionsOf(grade))
                    DropdownMenuItem<String?>(value: s['id'] as String,
                        child: Text(widget.school.sectionLabel(s['id'] as String))),
                ],
                onChanged: _busy ? null : (id) => setState(() => _sectionId = id),
              ),
            ],
            const Gap(8),
            OutlinedButton.icon(
              key: const ValueKey('xs-cutoff'),
              style: phoneTapTarget(context),
              onPressed: _busy ? null : _pickCutoff,
              icon: const Icon(Icons.event_outlined),
              label: Text(_cutoff == null
                  ? tr('Choose the cutoff date')
                  : trf('Cutoff: {d}', {'d': readableDate(isoDate(_cutoff!))})),
            ),
            const Gap(12),
            Text(tr('Put in the chapters'), style: theme.textTheme.titleSmall),
            const Gap(4),
            Wrap(spacing: 8, runSpacing: 4, children: [
              ChoiceChip(
                key: const ValueKey('xs-basis-completed'),
                label: Text(tr('completed by the cutoff')),
                selected: _basis == 'completed',
                onSelected: _busy ? null : (_) => setState(() => _basis = 'completed'),
              ),
              ChoiceChip(
                key: const ValueKey('xs-basis-planned'),
                label: Text(tr('planned by the cutoff')),
                selected: _basis == 'planned',
                onSelected: _busy ? null : (_) => setState(() => _basis = 'planned'),
              ),
            ]),
            if (_error != null) ...[
              const Gap(12),
              Notice(key: const ValueKey('xs-new-error'), kind: NoticeKind.danger, title: _error!),
            ],
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => Navigator.pop(context), child: Text(tr('Cancel'))),
        FilledButton(key: const ValueKey('xs-create'), onPressed: _busy ? null : _create, child: Text(tr('Make the draft'))),
      ],
    );
  }
}
