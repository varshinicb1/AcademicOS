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

/// Planning settings (MS-1 .. MS-6): how a class's week runs and how many
/// periods each subject gets, which the macro plan lays the year out from.
/// The school default applies to every class without its own. The norms are
/// checked against the subjects as they are typed, "Check" asks the server
/// for every issue without saving, and Save writes a new version over the
/// one this edit started from -- refused, and said so, when someone else
/// saved in between. A policy the school has not confirmed stays on the
/// plan's provisional default and is labelled so. The principal's, or a
/// calendar admin's.
class PlanningSettingsPage extends StatefulWidget {
  const PlanningSettingsPage({super.key});

  @override
  State<PlanningSettingsPage> createState() => _PlanningSettingsPageState();
}

class _SubjectRow {
  final TextEditingController name;
  final TextEditingController perWeek;
  final TextEditingController group;
  int? dailyCap;
  final String kind;

  _SubjectRow({String name = '', String perWeek = '', String group = '', this.dailyCap, this.kind = 'subject'})
      : name = TextEditingController(text: name),
        perWeek = TextEditingController(text: perWeek),
        group = TextEditingController(text: group);

  void dispose() {
    name.dispose();
    perWeek.dispose();
    group.dispose();
  }
}

/// "3", "0.5", "1/2" as a number of periods a week; null when it is not one.
double? parseLoad(String raw) {
  final t = raw.trim();
  if (t.isEmpty) return null;
  final slash = t.indexOf('/');
  if (slash > 0) {
    final a = double.tryParse(t.substring(0, slash).trim());
    final b = double.tryParse(t.substring(slash + 1).trim());
    if (a == null || b == null || b == 0) return null;
    return a / b;
  }
  final v = double.tryParse(t);
  return v == null || v < 0 ? null : v;
}

String _fmtLoad(double v) {
  final s = v.toStringAsFixed(2);
  return s.replaceFirst(RegExp(r'\.?0+$'), '');
}

const _periodMinutes = [30, 35, 40, 45];

class _PlanningSettingsPageState extends State<PlanningSettingsPage> {
  late Future<MacroSchool> _school = MacroSchool.load();
  int _grade = 0;
  Future<void>? _settings;

  // what the server said about the loaded settings
  int _version = 0;
  int? _inheritedFrom;
  bool _hasConfig = false;
  List<String> _provisional = const [];
  Map<String, dynamic> _defaults = const {};
  List<Map<String, dynamic>> _versions = const [];

  // the form
  int? _days;
  int? _periods;
  int? _minutes;
  final List<_SubjectRow> _rows = [];
  final Map<String, TextEditingController> _hosts = {};
  bool _bufferOn = false, _paOn = false, _sumOn = false, _altOn = false;
  int _teach = 5, _buffer = 1, _paRevision = 1, _paExam = 1, _sumRevision = 6, _sumExam = 6;
  String _altRule = 'occurrence';
  String? _altAnchor;

  bool _busy = false;
  bool _conflict = false;
  String? _error;
  List<String> _errorLines = const [];
  String? _note;
  Map<String, dynamic>? _check;

  @override
  void initState() {
    super.initState();
    _settings = _load();
  }

  @override
  void dispose() {
    for (final r in _rows) {
      r.dispose();
    }
    for (final c in _hosts.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    final s = await Ops.map('$macroBase/settings', query: {'grade': _grade});
    if (!mounted) return;
    _fill(s);
  }

  void _fill(Map<String, dynamic> s) {
    _version = (s['version'] as num?)?.toInt() ?? 0;
    _inheritedFrom = (s['inheritedFrom'] as num?)?.toInt();
    _provisional = [for (final p in (s['provisional'] as List? ?? const [])) '$p'];
    _defaults = Map<String, dynamic>.from(s['provisionalDefaults'] as Map? ?? const {});
    _versions = [for (final v in (s['versions'] as List? ?? const [])) Map<String, dynamic>.from(v as Map)];
    final config = s['config'] is Map ? Map<String, dynamic>.from(s['config'] as Map) : null;
    _hasConfig = config != null;
    for (final r in _rows) {
      r.dispose();
    }
    _rows.clear();
    for (final c in _hosts.values) {
      c.dispose();
    }
    _hosts.clear();
    _check = null;
    final norms = config?['norms'] as Map?;
    _days = (norms?['workingDaysPerWeek'] as num?)?.toInt();
    _periods = (norms?['periodsPerDay'] as num?)?.toInt();
    _minutes = (norms?['periodMinutes'] as num?)?.toInt();
    for (final raw in (config?['subjects'] as List? ?? const [])) {
      final m = raw as Map;
      _rows.add(_SubjectRow(
        name: '${m['name'] ?? ''}',
        perWeek: '${m['periodsPerWeek'] ?? ''}',
        group: '${m['shareGroup'] ?? ''}',
        dailyCap: (m['dailyCap'] as num?)?.toInt(),
        kind: '${m['kind'] ?? 'subject'}',
      ));
    }
    (config?['shareHosts'] as Map? ?? const {}).forEach((k, v) => _hosts['$k'] = TextEditingController(text: '$v'));

    Map? block(String key) {
      final own = config?[key];
      return own is Map ? own : _defaults[key] as Map?;
    }
    // A policy is confirmed when the school's saved settings give it; with no
    // settings at all nothing is.
    bool confirmed(String key) => _hasConfig && !_provisional.contains(key) && config?[key] != null;
    _bufferOn = confirmed('buffer');
    _paOn = confirmed('paCushion');
    _sumOn = confirmed('summative');
    _altOn = confirmed('alternation');
    final b = block('buffer');
    _teach = (b?['teach'] as num?)?.toInt() ?? 5;
    _buffer = (b?['buffer'] as num?)?.toInt() ?? 1;
    final pa = block('paCushion');
    _paRevision = (pa?['revision'] as num?)?.toInt() ?? 1;
    _paExam = (pa?['exam'] as num?)?.toInt() ?? 1;
    final sa = block('summative');
    _sumRevision = (sa?['revisionDays'] as num?)?.toInt() ?? 6;
    _sumExam = (sa?['examDays'] as num?)?.toInt() ?? 6;
    final alt = block('alternation');
    _altRule = alt?['rule'] == 'calendar_week' ? 'calendar_week' : 'occurrence';
    _altAnchor = alt?['anchor'] as String?;
  }

  void _reload() => setState(() {
        _error = null;
        _errorLines = const [];
        _note = null;
        _conflict = false;
        _settings = _load();
      });

  void _pickGrade(int? g) {
    if (g == null || g == _grade) return;
    _grade = g;
    _reload();
  }

  int? get _capacity => _days != null && _periods != null ? _days! * _periods! : null;

  double get _allocated => _rows.fold(0.0, (n, r) => n + (parseLoad(r.perWeek.text) ?? 0));

  Set<String> get _groups => {
        for (final r in _rows)
          if (r.group.text.trim().isNotEmpty) r.group.text.trim(),
      };

  /// What the form cannot send, in the words the person needs to fix it.
  List<String> _formProblems() {
    return [
      if (_days == null || _periods == null || _minutes == null)
        tr('Choose the working days a week, the periods a day and how long a period is.'),
      for (var i = 0; i < _rows.length; i++)
        if (_rows[i].name.text.trim().isEmpty)
          tr('Row {n} has no subject name: give it one or remove the row.').replaceAll('{n}', '${i + 1}')
        else if (parseLoad(_rows[i].perWeek.text) == null)
          tr('{name}: periods a week must be a number such as 3, 0.5 or 1/2.')
              .replaceAll('{name}', _rows[i].name.text.trim()),
    ];
  }

  Map<String, dynamic> _config() {
    final groups = _groups;
    return {
      'norms': {'workingDaysPerWeek': _days, 'periodsPerDay': _periods, 'periodMinutes': _minutes},
      'subjects': [
        for (final r in _rows)
          {
            'name': r.name.text.trim(),
            'periodsPerWeek': r.perWeek.text.trim(),
            if (r.dailyCap != null) 'dailyCap': r.dailyCap,
            if (r.group.text.trim().isNotEmpty) 'shareGroup': r.group.text.trim(),
            'kind': r.kind,
          },
      ],
      'shareHosts': {
        for (final e in _hosts.entries)
          if (groups.contains(e.key) && e.value.text.trim().isNotEmpty) e.key: e.value.text.trim(),
      },
      if (_bufferOn) 'buffer': {'teach': _teach, 'buffer': _buffer},
      if (_paOn) 'paCushion': {'revision': _paRevision, 'exam': _paExam},
      if (_sumOn) 'summative': {'revisionDays': _sumRevision, 'examDays': _sumExam},
      if (_altOn) 'alternation': {'rule': _altRule, if (_altRule == 'calendar_week' && _altAnchor != null) 'anchor': _altAnchor},
    };
  }

  bool _refuseForm() {
    final problems = _formProblems();
    if (problems.isEmpty) return false;
    setState(() {
      _error = tr('Fix these first:');
      _errorLines = problems;
      _note = null;
    });
    return true;
  }

  Future<void> _runCheck() async {
    if (_refuseForm()) return;
    setState(() {
      _busy = true;
      _error = null;
      _errorLines = const [];
      _note = null;
    });
    try {
      final r = await Ops.post('$macroBase/settings/check', body: {'config': _config()});
      if (mounted) setState(() => _check = Map<String, dynamic>.from(r as Map));
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (_refuseForm()) return;
    setState(() {
      _busy = true;
      _error = null;
      _errorLines = const [];
      _note = null;
      _conflict = false;
    });
    try {
      final r = await Ops.put('$macroBase/settings',
          body: {'grade': _grade, 'expectedVersion': _version, 'config': _config()});
      if (!mounted) return;
      setState(() {
        _fill(Map<String, dynamic>.from(r as Map));
        _note = tr('Saved as version {n}. Plans made from now on use these settings.').replaceAll('{n}', '$_version');
      });
    } on OpsError catch (e) {
      if (!mounted) return;
      setState(() {
        if (e.status == 409) {
          _conflict = true;
          _error = tr('Not saved: someone saved these settings after you opened them. Reload to see their '
              'version, then make your change again.');
        } else if (e.status == 422) {
          _error = tr('Not saved. Fix these and save again:');
          _errorLines = [for (final part in serverErrorMessage(e).split('; ')) if (part.trim().isNotEmpty) part.trim()];
        } else {
          _error = serverErrorMessage(e);
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _blankWeek() => setState(() {
        _days = 5;
        _periods = 10;
        _minutes = 40;
        _check = null;
        _note = tr('Set to 5 days of 10 periods of 40 minutes. Add each subject and its periods yourself.');
      });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Planning settings'))),
      body: FutureBuilder<MacroSchool>(
        future: _school,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) return const LoadingIndicator();
          if (snap.hasError) {
            return ErrorDisplay(message: serverErrorMessage(snap.error!),
                onRetry: () => setState(() { _school = MacroSchool.load(); }));
          }
          final school = snap.data!;
          return ListView(padding: const EdgeInsets.all(16), children: [
            Text(tr('How each class\'s week runs and how many periods each subject gets. The year plan on the '
                'Macro calendar is laid out from these.'), style: Theme.of(context).textTheme.bodySmall),
            const Gap(12),
            DropdownButtonFormField<int>(
              key: const ValueKey('macro-grade'),
              initialValue: _grade,
              isExpanded: true,
              decoration: InputDecoration(labelText: tr('Settings for')),
              items: [
                DropdownMenuItem(value: 0, child: Text(tr('School default (every class without its own)'))),
                for (final g in school.grades)
                  DropdownMenuItem(value: g, child: Text(tr('Class {n}').replaceAll('{n}', '$g'))),
              ],
              onChanged: _busy ? null : _pickGrade,
            ),
            const Gap(12),
            FutureBuilder<void>(
              key: ValueKey('macro-settings-$_grade'),
              future: _settings,
              builder: (context, s) {
                if (s.connectionState != ConnectionState.done) return const LinearProgressIndicator();
                if (s.hasError) {
                  return Notice(kind: NoticeKind.danger, title: serverErrorMessage(s.error!),
                      action: OutlinedButton(onPressed: _reload, child: Text(tr('Try again'))));
                }
                return _form(context);
              },
            ),
          ]);
        },
      ),
    );
  }

  Widget _form(BuildContext context) {
    final theme = Theme.of(context);
    final capacity = _capacity;
    final allocated = _allocated;
    final over = capacity != null && allocated > capacity;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (!_hasConfig)
        Notice(key: const ValueKey('macro-no-settings'), kind: NoticeKind.info,
            title: _grade == 0
                ? tr('No planning settings yet. Set the week and the subjects, then save.')
                : tr('Neither this class nor the school has planning settings yet.'))
      else if (_grade != 0 && _version == 0 && _inheritedFrom == 0)
        Notice(key: const ValueKey('macro-inherited'), kind: NoticeKind.info,
            title: tr('This class uses the school default. Saving here gives it settings of its own.')),
      const Gap(12),
      Text(tr('The week'), style: theme.textTheme.titleMedium),
      const Gap(8),
      Wrap(spacing: 12, runSpacing: 12, crossAxisAlignment: WrapCrossAlignment.center, children: [
        SizedBox(width: 160, child: _intDrop('macro-days', tr('Working days a week'), _days, 1, 6,
            (v) => setState(() => _days = v))),
        SizedBox(width: 160, child: _intDrop('macro-periods', tr('Periods a day'), _periods, 1, 22,
            (v) => setState(() => _periods = v))),
        SizedBox(
          width: 160,
          child: DropdownButtonFormField<int>(
            key: const ValueKey('macro-minutes'),
            initialValue: _minutes,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Period length')),
            items: [
              for (final m in _periodMinutes)
                DropdownMenuItem(value: m, child: Text(tr('{n} minutes').replaceAll('{n}', '$m'))),
            ],
            onChanged: (v) => setState(() => _minutes = v),
          ),
        ),
        OutlinedButton.icon(
          key: const ValueKey('macro-blank-week'),
          style: phoneTapTarget(context),
          onPressed: _busy ? null : _blankWeek,
          icon: const Icon(Icons.view_week_outlined),
          label: Text(tr('Blank 50-period week')),
        ),
      ]),
      const Gap(20),
      Text(tr('Subjects'), style: theme.textTheme.titleMedium),
      const Gap(4),
      Text(tr('Periods a week may be a half (0.5 is one period every two weeks). Subjects in the same '
          'alternating group take turns in one timetable subject\'s periods.'), style: theme.textTheme.bodySmall),
      const Gap(8),
      if (_rows.isEmpty) EmptyNote(tr('No subjects yet.'), icon: Icons.menu_book_outlined),
      for (var i = 0; i < _rows.length; i++) _subjectRow(context, i),
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          key: const ValueKey('macro-add-subject'),
          style: phoneTapTarget(context),
          onPressed: _busy ? null : () => setState(() { _rows.add(_SubjectRow()); _check = null; }),
          icon: const Icon(Icons.add),
          label: Text(tr('Add a subject')),
        ),
      ),
      const Gap(4),
      Text(
        capacity == null
            ? tr('{a} periods a week allocated. Choose the week above to compare.').replaceAll('{a}', _fmtLoad(allocated))
            : tr('{a} of {c} periods a week allocated').replaceAll('{a}', _fmtLoad(allocated)).replaceAll('{c}', '$capacity'),
        key: const ValueKey('macro-total'),
        style: theme.textTheme.bodyMedium?.copyWith(
            fontWeight: FontWeight.w600, color: over ? theme.colorScheme.error : null),
      ),
      if (over)
        Text(tr('That is more than the week holds: take periods off a subject or add periods to the day.'),
            style: TextStyle(color: theme.colorScheme.error)),
      if (_groups.isNotEmpty) ...[
        const Gap(16),
        Text(tr('Alternating groups'), style: theme.textTheme.titleSmall),
        const Gap(8),
        for (final g in _groups)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: TextField(
              key: ValueKey('macro-host-$g'),
              controller: _hosts.putIfAbsent(g, TextEditingController.new),
              decoration: InputDecoration(
                  labelText: tr('"{g}" takes turns in the periods of (timetable subject)').replaceAll('{g}', g)),
            ),
          ),
      ],
      const Gap(20),
      Text(tr('Policies'), style: theme.textTheme.titleMedium),
      const Gap(4),
      Text(tr('A policy the school has not confirmed uses the plan\'s suggested value. Turn on "Confirmed" to '
          'set the school\'s own.'), style: theme.textTheme.bodySmall),
      const Gap(8),
      _policy(context, 'buffer', _bufferOn, (v) => setState(() => _bufferOn = v), [
        SizedBox(width: 180, child: _intDrop('macro-teach', tr('Teaching periods'), _teach, 1, 50,
            _bufferOn ? (v) => setState(() => _teach = v ?? _teach) : null)),
        SizedBox(width: 180, child: _intDrop('macro-buffer', tr('then buffer periods'), _buffer, 0, 10,
            _bufferOn ? (v) => setState(() => _buffer = v ?? _buffer) : null)),
      ], tr('After every {n} teaching periods, {m} spare for catching up.')
          .replaceAll('{n}', '$_teach').replaceAll('{m}', '$_buffer')),
      _policy(context, 'paCushion', _paOn, (v) => setState(() => _paOn = v), [
        SizedBox(width: 180, child: _intDrop('macro-pa-revision', tr('Revision periods'), _paRevision, 0, 10,
            _paOn ? (v) => setState(() => _paRevision = v ?? _paRevision) : null)),
        SizedBox(width: 180, child: _intDrop('macro-pa-exam', tr('Test periods'), _paExam, 0, 5,
            _paOn ? (v) => setState(() => _paExam = v ?? _paExam) : null)),
      ], tr('Periods of each subject kept for revision and the test before each periodic assessment.')),
      _policy(context, 'summative', _sumOn, (v) => setState(() => _sumOn = v), [
        SizedBox(width: 180, child: _intDrop('macro-sum-revision', tr('Revision days'), _sumRevision, 0, 30,
            _sumOn ? (v) => setState(() => _sumRevision = v ?? _sumRevision) : null)),
        SizedBox(width: 180, child: _intDrop('macro-sum-exam', tr('Exam days'), _sumExam, 1, 30,
            _sumOn ? (v) => setState(() => _sumExam = v ?? _sumExam) : null)),
      ], tr('Working days of revision before a summative exam, and the days the exam takes.')),
      _policy(context, 'alternation', _altOn, (v) => setState(() => _altOn = v), [
        SizedBox(
          width: 280,
          child: DropdownButtonFormField<String>(
            key: const ValueKey('macro-alt-rule'),
            initialValue: _altRule,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Subjects in a group take turns')),
            items: [
              DropdownMenuItem(value: 'occurrence', child: Text(tr('Each time the period comes round'))),
              DropdownMenuItem(value: 'calendar_week', child: Text(tr('Week by week'))),
            ],
            onChanged: _altOn ? (v) => setState(() => _altRule = v ?? _altRule) : null,
          ),
        ),
        if (_altRule == 'calendar_week')
          OutlinedButton.icon(
            key: const ValueKey('macro-alt-anchor'),
            style: phoneTapTarget(context),
            onPressed: _altOn ? _pickAnchor : null,
            icon: const Icon(Icons.event_outlined),
            label: Text(_altAnchor == null
                ? tr('First week: from the start of the year')
                : tr('First week starts {d}').replaceAll('{d}', readableDate(_altAnchor!))),
          ),
      ], tr('How subjects that share periods alternate.')),
      const Gap(12),
      if (_check != null) _checkResult(context, _check!),
      if (_error != null) ...[
        const Gap(8),
        Notice(
          key: ValueKey(_conflict ? 'macro-conflict' : 'macro-error'),
          kind: NoticeKind.danger,
          title: _error!,
          lines: _errorLines,
          action: _conflict
              ? OutlinedButton(key: const ValueKey('macro-reload'), onPressed: _reload, child: Text(tr('Reload')))
              : null,
        ),
      ],
      if (_note != null) ...[
        const Gap(8),
        Notice(key: const ValueKey('macro-note'), kind: NoticeKind.success, title: _note!),
      ],
      const Gap(12),
      Wrap(spacing: 12, runSpacing: 8, children: [
        OutlinedButton.icon(
          key: const ValueKey('macro-check'),
          style: phoneTapTarget(context),
          onPressed: _busy ? null : _runCheck,
          icon: const Icon(Icons.fact_check_outlined),
          label: Text(tr('Check')),
        ),
        FilledButton(
          key: const ValueKey('macro-save'),
          style: phoneTapTarget(context),
          onPressed: _busy ? null : _save,
          child: Text(tr('Save')),
        ),
      ]),
      const Gap(24),
      Text(tr('Saved versions'), style: theme.textTheme.titleMedium),
      const Gap(8),
      if (_versions.isEmpty)
        Text(_grade == 0 ? tr('Nothing saved yet.') : tr('Nothing saved for this class yet.'),
            style: theme.textTheme.bodySmall)
      else
        for (final v in _versions.reversed)
          ListTile(
            key: ValueKey('macro-version-${v['version']}'),
            dense: true,
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.history),
            title: Text(tr('Version {n}').replaceAll('{n}', '${v['version']}') +
                (v['version'] == _version ? ' (${tr('current')})' : '')),
            subtitle: Text(tr('Saved {when}').replaceAll('{when}', readableDateTime(v['createdAt'] as String?))),
          ),
    ]);
  }

  Future<void> _pickAnchor() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: DateTime.tryParse(_altAnchor ?? '') ?? now,
      firstDate: DateTime(now.year - 1),
      lastDate: DateTime(now.year + 2),
    );
    if (picked != null && mounted) setState(() => _altAnchor = isoDate(picked));
  }

  Widget _intDrop(String key, String label, int? value, int min, int max, ValueChanged<int?>? onChanged) {
    return DropdownButtonFormField<int>(
      key: ValueKey(key),
      initialValue: value != null && value >= min && value <= max ? value : null,
      isExpanded: true,
      decoration: InputDecoration(labelText: label),
      items: [for (var n = min; n <= max; n++) DropdownMenuItem(value: n, child: Text('$n'))],
      onChanged: onChanged,
    );
  }

  Widget _subjectRow(BuildContext context, int i) {
    final r = _rows[i];
    final maxCap = _periods ?? 22;
    return Padding(
      key: ValueKey('macro-row-$i'),
      padding: const EdgeInsets.only(bottom: 12),
      child: Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
        SizedBox(
          width: 200,
          child: TextField(key: ValueKey('macro-row-$i-name'), controller: r.name, maxLength: 60,
              decoration: InputDecoration(labelText: tr('Subject'), counterText: ''),
              onChanged: (_) => setState(() => _check = null)),
        ),
        SizedBox(
          width: 148,
          child: TextField(key: ValueKey('macro-row-$i-periods'), controller: r.perWeek, maxLength: 8,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: tr('Periods a week'), counterText: ''),
              onChanged: (_) => setState(() => _check = null)),
        ),
        SizedBox(
          width: 120,
          child: DropdownButtonFormField<int?>(
            key: ValueKey('macro-row-$i-cap'),
            initialValue: r.dailyCap != null && r.dailyCap! <= maxCap ? r.dailyCap : null,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Daily limit')),
            items: [
              DropdownMenuItem<int?>(value: null, child: Text(tr('None'))),
              for (var n = 1; n <= maxCap; n++) DropdownMenuItem<int?>(value: n, child: Text('$n')),
            ],
            onChanged: (v) => setState(() { r.dailyCap = v; _check = null; }),
          ),
        ),
        SizedBox(
          width: 180,
          child: TextField(key: ValueKey('macro-row-$i-group'), controller: r.group, maxLength: 30,
              decoration: InputDecoration(labelText: tr('Alternating group'), counterText: ''),
              onChanged: (_) => setState(() => _check = null)),
        ),
        IconButton(
          key: ValueKey('macro-row-$i-remove'),
          tooltip: tr('Remove this subject'),
          onPressed: _busy ? null : () => setState(() { _rows.removeAt(i).dispose(); _check = null; }),
          icon: const Icon(Icons.delete_outline),
        ),
      ]),
    );
  }

  Widget _policy(BuildContext context, String key, bool on, ValueChanged<bool> onToggle, List<Widget> fields,
      String help) {
    final theme = Theme.of(context);
    // Not confirmed: the plan uses the suggested default, which the server lists in `provisional`.
    final provisional = !on;
    return AppCard(
      key: ValueKey('macro-policy-$key'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(policyName(key), style: theme.textTheme.titleSmall)),
          Text(tr('Confirmed'), style: theme.textTheme.bodySmall),
          Switch(key: ValueKey('macro-confirm-$key'), value: on, onChanged: _busy ? null : onToggle),
        ]),
        Text(help, style: theme.textTheme.bodySmall),
        if (provisional) ...[
          const Gap(4),
          Row(key: ValueKey('macro-provisional-$key'), children: [
            Icon(Icons.info_outline, size: 16, color: theme.colorScheme.tertiary),
            const Gap(4),
            Expanded(child: Text(provisionalLabel,
                style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.tertiary))),
          ]),
        ],
        const Gap(8),
        Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: fields),
      ]),
    );
  }

  Widget _checkResult(BuildContext context, Map<String, dynamic> check) {
    final issues = [for (final i in (check['issues'] as List? ?? const [])) Map<String, dynamic>.from(i as Map)];
    final errors = [for (final i in issues) if (i['level'] == 'error') '${i['message']}'];
    final warnings = [for (final i in issues) if (i['level'] != 'error') '${i['message']}'];
    final summary = tr('{a} of {c} periods a week allocated')
        .replaceAll('{a}', '${check['allocatedPeriods']}')
        .replaceAll('{c}', '${check['weeklyPeriods']}');
    return Column(key: const ValueKey('macro-check-result'), children: [
      if (errors.isEmpty && warnings.isEmpty)
        Notice(kind: NoticeKind.success, title: tr('No problems found. {s}.').replaceAll('{s}', summary)),
      if (errors.isNotEmpty)
        Notice(key: const ValueKey('macro-check-errors'), kind: NoticeKind.danger,
            title: tr('These must be fixed before the settings can be saved:'), lines: errors),
      if (errors.isNotEmpty && warnings.isNotEmpty) const Gap(8),
      if (warnings.isNotEmpty)
        Notice(key: const ValueKey('macro-check-warnings'), kind: NoticeKind.warning,
            title: tr('Worth a look (saving is still allowed):'), lines: warnings),
    ]);
  }
}
