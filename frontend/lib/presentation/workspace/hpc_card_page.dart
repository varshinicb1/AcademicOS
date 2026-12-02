import 'package:flutter/material.dart';

import '../../core/session/current_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'hpc_page.dart' show hpcLevelLabel;
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

String _viewLabel(String v) => switch (v) {
      'teacher' => tr('Teacher'),
      'peer' => tr('Friends'),
      'self' => tr('The student'),
      'parent' => tr('Family'),
      _ => v,
    };

/// A student's or parent's view of the Holistic Progress Card (HPC-1): the term's competencies, what the
/// teacher and classmates recorded, and the family's own view, which the student or a linked parent can write.
/// The page shows nothing until the school has loaded the competency list.
class HpcCardPage extends StatefulWidget {
  final String studentId;
  final String name;
  const HpcCardPage({super.key, required this.studentId, required this.name});

  @override
  State<HpcCardPage> createState() => _HpcCardPageState();
}

class _HpcCardPageState extends State<HpcCardPage> {
  Map<String, dynamic>? _card;
  String? _error, _note;
  bool _noteIsError = false;
  final Map<String, String> _levels = {};
  final _reflection = TextEditingController();
  bool _busy = false;

  String get _mine => CurrentSession.role == 'parent' ? 'parent' : 'self';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _reflection.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final d = await Ops.map('/hpc/students/${widget.studentId}');
      if (!mounted) return;
      setState(() {
        _card = d;
        _error = null;
        _levels.clear();
        _reflection.text = '${(d['reflections'] as Map)[_mine] ?? ''}';
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  String _levelOf(Map row) {
    final id = '${row['competencyId']}';
    if (_levels.containsKey(id)) return _levels[id]!;
    final v = (row['views'] as Map)[_mine] as Map?;
    return v == null ? '' : '${v['level']}';
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _note = null;
      _noteIsError = false;
    });
    try {
      final d = await Ops.put('/hpc/students/${widget.studentId}/mine', body: {
        'entries': [
          for (final e in _levels.entries)
            {
              'studentId': widget.studentId,
              'competencyId': e.key,
              'level': e.value
            },
        ],
        'reflection': _reflection.text.trim(),
      });
      if (!mounted) return;
      setState(() {
        _card = Map<String, dynamic>.from(d as Map);
        _levels.clear();
        _note = tr('Saved.');
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _note = serverErrorMessage(e);
          _noteIsError = true;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: destinationAppBar(context,
            title: Text(tr('Holistic Progress Card'))),
        body: _body(context),
      );

  Widget _body(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final c = _card;
    if (c == null) return const LoadingIndicator();
    final theme = Theme.of(context);
    final rows = (c['rows'] as List).cast<Map<String, dynamic>>();
    final refl = (c['reflections'] as Map).cast<String, dynamic>();
    return Center(
        child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 720),
      child: ListView(padding: const EdgeInsets.all(16), children: [
        Text('${c['studentName']}', style: theme.textTheme.titleLarge),
        Text('${c['termName']} · ${c['yearLabel']}',
            style: theme.textTheme.bodySmall),
        const SizedBox(height: 16),
        if (c['frameworkLoaded'] == false)
          EmptyState(
              icon: Icons.emoji_objects_outlined,
              title: tr('Not ready yet'),
              message: tr(
                  "The school has not set up this stage's progress card yet.")),
        for (final r in rows)
          Padding(
            key: ValueKey('row-${r['competencyId']}'),
            padding: const EdgeInsets.only(bottom: 16),
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${r['area']}', style: theme.textTheme.labelMedium),
              Text('${r['competency']}'),
              const SizedBox(height: 4),
              for (final e in (r['views'] as Map).entries)
                if (e.key != _mine)
                  Text(
                      '${_viewLabel('${e.key}')}: ${hpcLevelLabel('${(e.value as Map)['level']}')}',
                      style: theme.textTheme.bodySmall),
              const SizedBox(height: 8),
              Text(
                  _mine == 'parent'
                      ? tr('Your view as a family')
                      : tr('Your own view'),
                  style: theme.textTheme.bodySmall),
              Semantics(
                  label: '${r['competency']}',
                  container: true,
                  child: Wrap(spacing: 8, runSpacing: 8, children: [
                    for (final l in ['beginner', 'progressing', 'proficient'])
                      ChoiceChip(
                        key: ValueKey('mine-${r['competencyId']}-$l'),
                        label: Text(hpcLevelLabel(l)),
                        selected: _levelOf(r) == l,
                        onSelected: (on) => setState(() =>
                            _levels['${r['competencyId']}'] = on ? l : ''),
                      ),
                  ])),
            ]),
          ),
        if (rows.isNotEmpty) ...[
          if ('${refl['teacher'] ?? ''}'.isNotEmpty) ...[
            Text(tr("Teacher's reflection"), style: theme.textTheme.titleSmall),
            Text('${refl['teacher']}',
                key: const ValueKey('teacher-reflection')),
            const SizedBox(height: 16),
          ],
          TextField(
            key: const ValueKey('own-reflection'),
            controller: _reflection,
            maxLines: 3,
            decoration: InputDecoration(labelText: tr('Your reflection')),
          ),
          const SizedBox(height: 12),
          FilledButton(
              key: const ValueKey('hpc-own-save'),
              onPressed: _busy ? null : _save,
              child: Text(tr('Save'))),
          if (_note != null)
            Padding(
                padding: const EdgeInsets.only(top: 12),
                child: InlineMessage(_note!,
                    isError: _noteIsError,
                    key: const ValueKey('hpc-own-note'))),
        ],
      ]),
    ));
  }
}
