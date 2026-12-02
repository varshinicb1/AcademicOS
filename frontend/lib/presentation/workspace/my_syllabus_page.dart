import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/readable.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'macro_month_card.dart';
import 'notice.dart';
import 'ops_api.dart';
import '../../core/theme/motion.dart';
import 'strings.dart';
import 'syllabus_shared.dart';
import 'teacher_homework.dart' show TeachingContext;

/// A teacher's syllabus for one of their classes and subjects (MS-13 ..
/// MS-15, MS-9): the pace against the year plan and a one-click
/// recalculation of the rest of the year, the plan month by month, each
/// subtopic's sign-off grouped by chapter, and the exam syllabus the school
/// has locked for the class (read-only here).
class MySyllabusPage extends StatefulWidget {
  const MySyllabusPage({super.key});

  @override
  State<MySyllabusPage> createState() => _MySyllabusPageState();
}

/// One class and subject the teacher teaches.
typedef _Pair = ({String sectionId, String subjectId, String label, int grade});

class _MySyllabusPageState extends State<MySyllabusPage> {
  late Future<List<_Pair>> _pairs = _loadPairs();
  String? _picked;

  Future<List<_Pair>> _loadPairs() async {
    final ctx = await TeachingContext.load();
    final seen = <String>{};
    final out = <_Pair>[];
    for (final a in ctx.allocations) {
      final section = a['sectionId'] as String;
      final subject = a['subjectId'] as String;
      if (!seen.add('$section|$subject')) continue;
      out.add((
        sectionId: section,
        subjectId: subject,
        label: '${ctx.sectionLabels[section] ?? ''} · ${ctx.subjectNames[subject] ?? ''}',
        grade: ctx.sectionGrades[section] ?? 0,
      ));
    }
    out.sort((a, b) => a.label.compareTo(b.label));
    return out;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('My syllabus'))),
      body: FutureBuilder<List<_Pair>>(
        future: _pairs,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) return const LoadingIndicator();
          if (snap.hasError) {
            return ErrorDisplay(message: serverErrorMessage(snap.error!),
                onRetry: () => setState(() { _pairs = _loadPairs(); }));
          }
          final pairs = snap.data!;
          if (pairs.isEmpty) {
            return EmptyState(icon: Icons.menu_book_outlined, title: tr('No classes to show'),
                message: tr('You have no teaching allocations this year. Ask the principal to allocate your subjects.'));
          }
          final key = _picked ?? '${pairs.first.sectionId}|${pairs.first.subjectId}';
          final pair = pairs.firstWhere((p) => '${p.sectionId}|${p.subjectId}' == key, orElse: () => pairs.first);
          return ListView(padding: const EdgeInsets.all(16), children: [
            Text(tr('Sign off what each class has been taught; the plan and the pace follow it.'),
                style: Theme.of(context).textTheme.bodySmall),
            const Gap(12),
            DropdownButtonFormField<String>(
              key: const ValueKey('syl-pair'),
              initialValue: key,
              isExpanded: true,
              decoration: InputDecoration(labelText: tr('Class and subject')),
              items: [
                for (final p in pairs)
                  DropdownMenuItem(value: '${p.sectionId}|${p.subjectId}', child: Text(p.label)),
              ],
              onChanged: (v) => setState(() => _picked = v),
            ),
            const Gap(16),
            _PairView(key: ValueKey('syl-view-$key'), sectionId: pair.sectionId, subjectId: pair.subjectId,
                grade: pair.grade),
          ]);
        },
      ),
    );
  }
}

class _PairView extends StatefulWidget {
  final String sectionId;
  final String subjectId;
  final int grade;
  const _PairView({super.key, required this.sectionId, required this.subjectId, required this.grade});

  @override
  State<_PairView> createState() => _PairViewState();
}

class _PairViewState extends State<_PairView> {
  late Future<String?> _book = _loadBook();
  Future<Map<String, dynamic>>? _plan;
  Future<List<Map<String, dynamic>>>? _locks;
  Map<String, dynamic>? _progress;
  String? _progressError;
  bool _conflict = false;
  bool _recalculating = false;
  Map<String, dynamic>? _recalcResult;
  String? _recalcError;

  /// Saves that failed for a reason other than a conflict, by subtopic: the
  /// very body that was sent, opId included, so Try again resends the same
  /// action and the server applies it at most once.
  final Map<String, ({Map<String, dynamic> body, String error})> _failed = {};
  final Set<String> _saving = {};

  /// Sign-offs made with no connection, by subtopic: kept on this phone and sent when it returns
  /// (MS-13). The row shows the status the teacher chose, marked as waiting.
  final Map<String, String> _waiting = {};
  int _epoch = 0;

  Future<String?> _loadBook() async {
    final Map<String, dynamic> book;
    try {
      book = await Ops.map('/curriculum/subjects/${widget.subjectId}/selected-book');
    } on OpsError catch (e) {
      // 404: no edition chosen yet -- said on the page, not as a failure.
      if (e.status == 404) return null;
      rethrow;
    }
    final id = book['id'] as String;
    _plan = _loadPlan(id);
    _locks = _loadLocks();
    await _loadProgress(id);
    return id;
  }

  Future<Map<String, dynamic>> _loadPlan(String bookId) =>
      Ops.map('/curriculum/macro/plan', query: {'bookId': bookId, 'sectionId': widget.sectionId});

  Future<List<Map<String, dynamic>>> _loadLocks() => Ops.list('$syllabusBase/locks',
      query: {if (widget.grade > 0) 'grade': widget.grade, 'subjectId': widget.subjectId});

  Future<void> _loadProgress(String bookId) async {
    try {
      final p = await Ops.map('$syllabusBase/progress', query: {'bookId': bookId, 'sectionId': widget.sectionId});
      if (!mounted) return;
      // A sign-off still waiting on this phone shows the status the teacher chose, not the saved one.
      for (final row in (p['subtopics'] as List? ?? const [])) {
        if (row is Map && _waiting.containsKey(row['subtopicId'])) row['status'] = _waiting[row['subtopicId']];
      }
      setState(() {
        _progress = p;
        _progressError = null;
        _conflict = false;
        _failed.clear();
      });
    } catch (e) {
      if (mounted) setState(() => _progressError = serverErrorMessage(e));
    }
  }

  Future<void> _reloadAll(String bookId) async {
    setState(() {
      _plan = _loadPlan(bookId);
      _locks = _loadLocks();
    });
    await _loadProgress(bookId);
  }

  /// A new status for a subtopic: one user action, so one fresh opId.
  Future<void> _change(String bookId, Map<String, dynamic> row, String status) async {
    if (status == row['status']) return;
    String? reason;
    if (status == 'deferred') {
      reason = await showDialog<String>(context: context, builder: (_) => _DeferDialog(name: '${row['name']}'));
      if (reason == null) {
        // Cancelled: the picker shows the saved status again.
        if (mounted) setState(() => _epoch++);
        return;
      }
    }
    await _send(bookId, {
      'sectionId': widget.sectionId,
      'subtopicId': row['subtopicId'],
      'status': status,
      'periodsUsed': (row['periodsUsed'] as num?)?.toInt() ?? 0,
      if (reason != null) 'reason': reason,
      'expectedVersion': (row['version'] as num?)?.toInt() ?? 0,
      'opId': newOpId(),
    });
  }

  Future<void> _send(String bookId, Map<String, dynamic> body) async {
    final id = body['subtopicId'] as String;
    setState(() {
      _saving.add(id);
      _failed.remove(id);
    });
    try {
      final r = Map<String, dynamic>.from(await Ops.send('PUT', '$syllabusBase/progress',
          body: body, label: tr('Sign-off'), dedupeKey: id) as Map);
      if (!mounted) return;
      _waiting.remove(id);
      final done = r['chapterCompleted'];
      if (done != null) {
        ScaffoldMessenger.maybeOf(context)?.showSnackBar(
            SnackBar(content: Text(tr('Chapter done. The class\'s students and parents are told.'))));
      }
      await _loadProgress(bookId);
      if (mounted) setState(() { _plan = _loadPlan(bookId); });
    } on OpsQueued catch (e) {
      if (!mounted) return;
      // No connection: the choice waits on this phone and the row shows it.
      setState(() {
        _waiting[id] = '${body['status']}';
        final rows = (_progress?['subtopics'] as List?) ?? const [];
        for (final row in rows) {
          if (row is Map && row['subtopicId'] == id) row['status'] = body['status'];
        }
      });
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
    } on OpsError catch (e) {
      if (!mounted) return;
      setState(() {
        if (e.status == 409) {
          _conflict = true;
        } else {
          _failed[id] = (body: body, error: serverErrorMessage(e));
        }
      });
    } catch (e) {
      if (mounted) setState(() => _failed[id] = (body: body, error: serverErrorMessage(e)));
    } finally {
      if (mounted) setState(() => _saving.remove(id));
    }
  }

  Future<void> _recalculate(String bookId) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        key: const ValueKey('syl-recalc-confirm'),
        title: Text(tr('Recalculate my plan?')),
        content: Text(tr('What is taught and signed off stays. The rest of the year is laid again from today on the '
            'periods left, skipping the buffer and assessment periods. Lessons dated from today move.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialog, false), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('syl-recalc-yes'), onPressed: () => Navigator.pop(dialog, true),
              child: Text(tr('Recalculate'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() {
      _recalculating = true;
      _recalcError = null;
      _recalcResult = null;
    });
    try {
      final r = Map<String, dynamic>.from(await Ops.post('$syllabusBase/recalculate',
          body: {'bookId': bookId, 'sectionId': widget.sectionId}) as Map);
      if (!mounted) return;
      setState(() {
        _recalcResult = r;
        _plan = _loadPlan(bookId);
      });
    } catch (e) {
      if (mounted) setState(() => _recalcError = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _recalculating = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<String?>(
      future: _book,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) return const LinearProgressIndicator();
        if (snap.hasError) {
          return Notice(kind: NoticeKind.danger, title: serverErrorMessage(snap.error!),
              action: OutlinedButton(onPressed: () => setState(() { _book = _loadBook(); }), child: Text(tr('Try again'))));
        }
        final bookId = snap.data;
        if (bookId == null) {
          return Notice(key: const ValueKey('syl-no-book'), kind: NoticeKind.warning,
              title: tr('This subject has no chosen book yet.'),
              lines: [tr('Ask the principal to choose its edition; then its syllabus appears here.')]);
        }
        final theme = Theme.of(context);
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tr('Pace'), style: theme.textTheme.titleMedium),
          const Gap(8),
          _planSection(bookId, (plan) {
            final pace = Map<String, dynamic>.from(plan['pace'] as Map? ?? const {});
            return pace.isEmpty ? const SizedBox.shrink() : MacroPaceNotice(pace: pace);
          }),
          const Gap(8),
          Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            FilledButton.icon(
              key: const ValueKey('syl-recalc'),
              style: phoneTapTarget(context),
              onPressed: _recalculating ? null : () => _recalculate(bookId),
              icon: const Icon(Icons.autorenew),
              label: Text(tr('Recalculate my plan')),
            ),
            if (_recalculating) const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2)),
          ]),
          if (_recalcError != null) ...[
            const Gap(8),
            Notice(key: const ValueKey('syl-recalc-error'), kind: NoticeKind.danger, title: _recalcError!),
          ],
          if (_recalcResult != null) ...[
            const Gap(8),
            _RecalcResult(result: _recalcResult!),
          ],
          const Gap(24),
          Text(tr('The year month by month'), style: theme.textTheme.titleMedium),
          const Gap(8),
          _planSection(bookId, (plan) => MacroMonthGrid(
              months: [for (final m in (plan['months'] as List? ?? const [])) Map<String, dynamic>.from(m as Map)])),
          const Gap(24),
          Text(tr('Sign-off by chapter'), style: theme.textTheme.titleMedium),
          const Gap(8),
          _signOff(bookId),
          const Gap(24),
          Text(tr('Exam syllabus'), style: theme.textTheme.titleMedium),
          const Gap(4),
          Text(tr('What the school has locked for this class\'s exams. Only the principal or the exams admin changes it.'),
              style: theme.textTheme.bodySmall),
          const Gap(8),
          _examScopes(),
        ]);
      },
    );
  }

  Widget _planSection(String bookId, Widget Function(Map<String, dynamic>) body) =>
      FutureBuilder<Map<String, dynamic>>(
        future: _plan,
        builder: (context, s) {
          if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
          if (s.hasError) {
            return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!),
                action: OutlinedButton(onPressed: () => setState(() { _plan = _loadPlan(bookId); }),
                    child: Text(tr('Try again'))));
          }
          return body(s.data!);
        },
      );

  Widget _signOff(String bookId) {
    if (_progressError != null) {
      return Notice(kind: NoticeKind.danger, title: _progressError!,
          action: OutlinedButton(onPressed: () => _loadProgress(bookId), child: Text(tr('Try again'))));
    }
    final p = _progress;
    if (p == null) return const LinearProgressIndicator();
    final rows = [for (final r in (p['subtopics'] as List? ?? const [])) Map<String, dynamic>.from(r as Map)];
    final chapters = [for (final c in (p['chapters'] as List? ?? const [])) Map<String, dynamic>.from(c as Map)];
    if (chapters.isEmpty) return Text(tr('This book has no chapters yet.'));
    final theme = Theme.of(context);
    final current = chapters.where((c) => c['status'] != 'completed').firstOrNull?['chapterId'];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (_conflict) ...[
        Notice(
          key: const ValueKey('syl-conflict'),
          kind: NoticeKind.danger,
          title: tr('Someone changed this class\'s sign-off after you opened it. Reload to see their change, then '
              'make yours again.'),
          action: OutlinedButton(key: const ValueKey('syl-reload'), onPressed: () => _reloadAll(bookId),
              child: Text(tr('Reload'))),
        ),
        const Gap(8),
      ],
      Text(trf('{done} of {total} subtopics done', {'done': p['completedSubtopics'], 'total': p['totalSubtopics']}),
          key: const ValueKey('syl-total'), style: theme.textTheme.bodyMedium),
      const Gap(8),
      for (final (i, c) in chapters.indexed)
        FadeSlideIn(index: i, child: AppCard(
          key: ValueKey('syl-chapter-${c['chapterId']}'),
          padding: EdgeInsets.zero,
          child: ExpansionTile(
            shape: const Border(),
            // The first chapter not yet done opens on its own: it is the one being signed off.
            initiallyExpanded: c['chapterId'] == current,
            title: Text('${c['name']}'),
            subtitle: Text(trf('{done} of {total} done', {'done': c['completed'], 'total': c['subtopics']})),
            trailing: ChapterStatusChip(status: '${c['status']}'),
            children: [
              for (final r in rows.where((r) => r['chapterId'] == c['chapterId'])) _row(bookId, r),
            ],
          ),
        )),
    ]);
  }

  Widget _row(String bookId, Map<String, dynamic> r) {
    final theme = Theme.of(context);
    final id = r['subtopicId'] as String;
    final failed = _failed[id];
    final status = progressStatuses.contains(r['status']) ? r['status'] as String : 'not_started';
    final est = r['periodsEstimated'];
    return Padding(
      key: ValueKey('syl-row-$id'),
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${r['name']}', style: theme.textTheme.bodyMedium),
              if (est != null)
                Text(trf('About {n} periods', {'n': est}), style: theme.textTheme.bodySmall),
            ]),
          ),
          const Gap(8),
          SizedBox(
            width: 150,
            // Keyed by what is saved: a refused or conflicting change shows the saved status again.
            child: KeyedSubtree(
              key: ValueKey('syl-pick-$id-${r['version']}-$status-${failed != null}-$_conflict-$_epoch'),
              child: DropdownButtonFormField<String>(
              key: ValueKey('syl-status-$id'),
              initialValue: status,
              isExpanded: true,
              isDense: true,
              decoration: const InputDecoration(),
              items: [
                for (final s in progressStatuses) DropdownMenuItem(value: s, child: Text(progressLabel(s))),
              ],
              onChanged: _saving.contains(id) || _conflict ? null : (v) => _change(bookId, r, v!),
            )),
          ),
        ]),
        if (_waiting.containsKey(id))
          Text(tr('Waiting to send: saved on this phone'),
              key: ValueKey('syl-waiting-$id'), style: theme.textTheme.bodySmall),
        if (status == 'deferred' && '${r['reason'] ?? ''}'.isNotEmpty)
          Text(trf('Deferred: {reason}', {'reason': r['reason']}),
              style: theme.textTheme.bodySmall?.copyWith(fontStyle: FontStyle.italic)),
        if (failed != null) ...[
          const Gap(4),
          Notice(
            key: ValueKey('syl-failed-$id'),
            kind: NoticeKind.danger,
            title: trf('Not saved: {why}', {'why': failed.error}),
            action: OutlinedButton(
              key: ValueKey('syl-retry-$id'),
              onPressed: _saving.contains(id) ? null : () => _send(bookId, failed.body),
              child: Text(tr('Try again')),
            ),
          ),
        ],
      ]),
    );
  }

  Widget _examScopes() {
    final names = {
      for (final c in (_progress?['chapters'] as List? ?? const []))
        '${(c as Map)['chapterId']}': '${c['name']}',
    };
    return FutureBuilder<List<Map<String, dynamic>>>(
      future: _locks,
      builder: (context, s) {
        if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
        if (s.hasError) {
          return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!),
              action: OutlinedButton(onPressed: () => setState(() { _locks = _loadLocks(); }),
                  child: Text(tr('Try again'))));
        }
        final locked = s.data!
            .where((l) => l['status'] == 'locked' && (l['sectionId'] == null || l['sectionId'] == widget.sectionId))
            .toList();
        if (locked.isEmpty) {
          return Text(tr('No exam syllabus is locked for this class yet.'), key: const ValueKey('syl-no-scopes'));
        }
        return Column(children: [for (final l in locked) ExamScopeCard(scope: l, chapterNames: names)]);
      },
    );
  }
}

class _RecalcResult extends StatelessWidget {
  final Map<String, dynamic> result;
  const _RecalcResult({required this.result});

  @override
  Widget build(BuildContext context) {
    final unscheduled = (result['subtopicsUnscheduled'] as List? ?? const []).length;
    final last = result['lastScheduledDate'];
    return Notice(
      key: const ValueKey('syl-recalc-result'),
      kind: unscheduled > 0 || result['warning'] != null ? NoticeKind.warning : NoticeKind.success,
      title: trf('Plan recalculated: {n} lessons laid from today, {k} kept.',
          {'n': result['lessonsCreated'], 'k': result['lessonsKept']}),
      lines: [
        if (last != null) trf('The last lesson is now on {date}.', {'date': readableDate('$last')}),
        if (unscheduled > 0)
          trf('{n} subtopics do not fit in the periods left. Ask the principal for more periods, or defer some.',
              {'n': unscheduled}),
        if (result['warning'] != null) '${result['warning']}',
      ],
    );
  }
}

/// Asks why a subtopic is deferred; pops the reason, or null on Cancel.
class _DeferDialog extends StatefulWidget {
  final String name;
  const _DeferDialog({required this.name});

  @override
  State<_DeferDialog> createState() => _DeferDialogState();
}

class _DeferDialogState extends State<_DeferDialog> {
  final _reason = TextEditingController();
  bool _missing = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  void _save() {
    final r = _reason.text.trim();
    if (r.isEmpty) {
      setState(() => _missing = true);
      return;
    }
    Navigator.pop(context, r);
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      key: const ValueKey('syl-defer'),
      title: Text(trf('Defer {name}?', {'name': widget.name})),
      content: SizedBox(
        width: 400,
        child: TextField(
          key: const ValueKey('syl-defer-reason'),
          controller: _reason,
          maxLength: 300,
          maxLines: 3,
          minLines: 1,
          autofocus: true,
          decoration: InputDecoration(
            labelText: tr('Why is it deferred?'),
            hintText: tr('Taught with the next chapter'),
            errorText: _missing ? tr('Say why, so the principal and the next teacher know.') : null,
          ),
          onChanged: (_) { if (_missing) setState(() => _missing = false); },
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
        FilledButton(key: const ValueKey('syl-defer-save'), onPressed: _save, child: Text(tr('Defer'))),
      ],
    );
  }
}
