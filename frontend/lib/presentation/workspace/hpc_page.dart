import 'package:flutter/material.dart';

import '../../core/session/current_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'grade_label.dart';
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

String hpcLevelLabel(String l) => switch (l) {
      'beginner' => tr('Beginner'),
      'progressing' => tr('Progressing'),
      'proficient' => tr('Proficient'),
      _ => l,
    };

String hpcStageLabel(String s) => switch (s) {
      'foundational' => tr('Foundational (pre-primary to class 2)'),
      'preparatory' => tr('Preparatory (classes 3 to 5)'),
      'middle' => tr('Middle (classes 6 to 8)'),
      'secondary' => tr('Secondary (classes 9 to 12)'),
      _ => s,
    };

/// The Holistic Progress Card (HPC-1): a teacher records, for each student, a level against each
/// competency the school has loaded. AcademicOS ships no competency list of its own; the principal
/// copies it from the official document, and until then the page says so.
class HpcPage extends StatefulWidget {
  const HpcPage({super.key});

  @override
  State<HpcPage> createState() => _HpcPageState();
}

class _HpcPageState extends State<HpcPage> {
  Map<String, String> _sections = const {};
  String? _section, _student, _error, _note;
  Map<String, dynamic>? _sheet;
  // The edits not yet saved, by competency id: the level a teacher chose.
  final Map<String, String> _levels = {};
  final _reflection = TextEditingController();
  bool _busy = false;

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
      final years = await Ops.list('/curriculum/academic-years', query: {'school_id': CurrentSession.schoolId});
      if (years.isEmpty) throw OpsError(409, 'Your school has no academic year set up yet.');
      years.sort((a, b) => '${a['startDate']}'.compareTo('${b['startDate']}'));
      final sections = await Ops.list('/curriculum/academic-years/${years.last['id']}/sections');
      final labels = {for (final s in sections) '${s['id']}': sectionLabel(s['gradeNumber'] as int, '${s['name']}')};
      final ids = labels.keys.toList()..sort((a, b) => labels[a]!.compareTo(labels[b]!));
      if (!mounted) return;
      setState(() {
        _sections = {for (final id in ids) id: labels[id]!};
        _error = null;
      });
      if (ids.isNotEmpty) _open(ids.first);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _open(String id) async {
    setState(() {
      _section = id;
      _sheet = null;
      _student = null;
      _note = null;
      _levels.clear();
    });
    try {
      final d = await Ops.map('/hpc/sections/$id');
      if (!mounted || _section != id) return;
      setState(() => _sheet = d);
      final students = (d['students'] as List).cast<Map<String, dynamic>>();
      if (students.isNotEmpty) _pick('${students.first['studentId']}');
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Map<String, dynamic>? get _current {
    final students = (_sheet?['students'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    for (final s in students) {
      if ('${s['studentId']}' == _student) return s;
    }
    return null;
  }

  void _pick(String id) {
    setState(() {
      _student = id;
      _levels.clear();
      _note = null;
    });
    _reflection.text = '${_current?['teacherReflection'] ?? ''}';
  }

  String _levelOf(String competencyId) {
    if (_levels.containsKey(competencyId)) return _levels[competencyId]!;
    final e = (_current?['entries'] as Map?)?[competencyId] as Map?;
    return e == null ? '' : '${e['level']}';
  }

  Future<void> _save() async {
    final s = _current;
    if (s == null || _section == null) return;
    setState(() {
      _busy = true;
      _note = null;
    });
    try {
      final d = await Ops.put('/hpc/sections/$_section/entries', body: {
        'perspective': 'teacher',
        'entries': [
          for (final e in _levels.entries)
            {'studentId': _student, 'competencyId': e.key, 'level': e.value},
        ],
        'teacherReflections': [
          {'studentId': _student, 'text': _reflection.text.trim()},
        ],
      });
      if (!mounted) return;
      setState(() {
        _sheet = Map<String, dynamic>.from(d as Map);
        _levels.clear();
        _note = tr('Saved.');
      });
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _loadFramework(String stage) async {
    final done = await showDialog<bool>(context: context, builder: (_) => _FrameworkDialog(stage: stage));
    if (done == true && _section != null) _open(_section!);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: destinationAppBar(context, title: Text(tr('Holistic Progress Card'))),
        body: _body(context),
      );

  Widget _body(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final theme = Theme.of(context);
    final sheet = _sheet;
    if (_sections.isEmpty && sheet == null) return const LoadingIndicator();
    final students = (sheet?['students'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    final comps = (sheet?['competencies'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    return ListView(padding: const EdgeInsets.all(16), children: [
      DropdownButtonFormField<String>(
        isExpanded: true,
        key: const ValueKey('hpc-section'),
        initialValue: _section,
        decoration: InputDecoration(labelText: tr('Class')),
        items: [for (final e in _sections.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
        onChanged: (v) => v == null ? null : _open(v),
      ),
      if (sheet == null) const Padding(padding: EdgeInsets.all(24), child: LoadingIndicator()),
      if (sheet != null) ...[
        const SizedBox(height: 12),
        Text('${tr('Stage')}: ${hpcStageLabel('${sheet['stage']}')}', style: theme.textTheme.bodySmall),
        if (sheet['frameworkLoaded'] == false)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Text('${sheet['note']}', key: const ValueKey('hpc-no-framework')),
          ),
        if (CurrentSession.role == 'principal')
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Align(
              alignment: Alignment.centerLeft,
              child: OutlinedButton.icon(
                key: const ValueKey('load-competencies'),
                onPressed: () => _loadFramework('${sheet['stage']}'),
                icon: const Icon(Icons.playlist_add_outlined),
                label: Text(tr('Load the competencies for this stage')),
              ),
            ),
          ),
        if (comps.isNotEmpty) ...[
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            isExpanded: true,
            key: ValueKey('hpc-student-$_section'),
            initialValue: _student,
            decoration: InputDecoration(labelText: tr('Student')),
            items: [for (final s in students) DropdownMenuItem(value: '${s['studentId']}', child: Text('${s['name']}'))],
            onChanged: (v) => v == null ? null : _pick(v),
          ),
          const SizedBox(height: 16),
          for (final c in comps)
            Padding(
              key: ValueKey('comp-${c['id']}'),
              padding: const EdgeInsets.only(bottom: 16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('${c['area']}', style: theme.textTheme.labelMedium),
                Text('${c['competency']}'),
                const SizedBox(height: 8),
                Wrap(spacing: 8, runSpacing: 8, children: [
                  for (final l in ['beginner', 'progressing', 'proficient'])
                    ChoiceChip(
                      key: ValueKey('level-${c['id']}-$l'),
                      label: Text(hpcLevelLabel(l)),
                      selected: _levelOf('${c['id']}') == l,
                      onSelected: (on) => setState(() => _levels['${c['id']}'] = on ? l : ''),
                    ),
                ]),
              ]),
            ),
          TextField(
            key: const ValueKey('hpc-reflection'),
            controller: _reflection,
            maxLines: 3,
            decoration: InputDecoration(labelText: tr("Teacher's reflection")),
          ),
          const SizedBox(height: 12),
          FilledButton(key: const ValueKey('hpc-save'), onPressed: _busy ? null : _save, child: Text(tr('Save'))),
          if (_note != null) Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_note!, key: const ValueKey('hpc-note'))),
        ],
      ],
    ]);
  }
}

/// The principal pastes the stage's competencies from the official document, one per line as
/// "area | competency". Saving replaces the stage's list; entries on a removed competency go with it.
class _FrameworkDialog extends StatefulWidget {
  final String stage;
  const _FrameworkDialog({required this.stage});

  @override
  State<_FrameworkDialog> createState() => _FrameworkDialogState();
}

class _FrameworkDialogState extends State<_FrameworkDialog> {
  final _text = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _prefill();
  }

  Future<void> _prefill() async {
    try {
      final d = await Ops.map('/hpc/framework');
      final rows = ((d['stages'] as Map)[widget.stage] as List? ?? const []).cast<Map>();
      if (mounted && _text.text.isEmpty) _text.text = [for (final r in rows) '${r['area']} | ${r['competency']}'].join('\n');
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _save() async {
    final items = <Map<String, String>>[];
    for (final line in _text.text.split('\n')) {
      final t = line.trim();
      if (t.isEmpty) continue;
      final i = t.indexOf('|');
      if (i < 1) {
        setState(() => _error = trf('Write each line as area | competency. This line has no bar: {n}', {'n': t}));
        return;
      }
      items.add({'area': t.substring(0, i).trim(), 'competency': t.substring(i + 1).trim()});
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.put('/hpc/framework/${widget.stage}', body: {'competencies': items});
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(hpcStageLabel(widget.stage)),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('Copy the competencies from the official Holistic Progress Card document, one per line: area | competency. Saving replaces this stage\'s list.')),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('framework-text'),
              controller: _text,
              minLines: 6,
              maxLines: 12,
              decoration: InputDecoration(labelText: tr('Competencies')),
            ),
            if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_error!, isError: true, key: const ValueKey('framework-error'))),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('framework-save'), onPressed: _busy ? null : _save, child: Text(tr('Save'))),
        ],
      );
}
