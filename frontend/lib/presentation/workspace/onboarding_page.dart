import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/theme/app_theme.dart';
import '../../core/theme/motion.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'onboarding_upload.dart';
import 'ops_api.dart';
import 'strings.dart';

/// "Set up your school" for any school (ONB-1): every question and every file a school gives us, one
/// step at a time, saved on the server so it can be finished on another device or by another day.
///
/// The steps, their questions, their choices and the checklist all come from `GET /admin/onboarding`, so a
/// school that follows another board, runs three terms or six days a week answers the same screens, and a
/// new question needs no new screen. Nothing is ticked by hand: the checklist is computed by the server
/// from what the school actually has.
class OnboardingPage extends StatefulWidget {
  const OnboardingPage({super.key});

  @override
  State<OnboardingPage> createState() => _OnboardingPageState();
}

class _OnboardingPageState extends State<OnboardingPage> {
  Map<String, dynamic>? _data;
  List<UploadKind> _kinds = const [];
  String? _error;
  String _step = 'school';
  bool _dirty = false;
  final _formKeys = <String, GlobalKey<_StepFormState>>{};

  GlobalKey<_StepFormState> get _formKey => _formKeys.putIfAbsent(_step, () => GlobalKey<_StepFormState>());

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load({bool keepStep = true}) async {
    try {
      final o = Map<String, dynamic>.from(await Ops.get(onboardingBase) as Map);
      final k = _kinds.isEmpty
          ? [for (final j in (await Ops.get('$onboardingBase/kinds') as List).cast<Map>()) UploadKind(Map<String, dynamic>.from(j))]
          : _kinds;
      if (!mounted) return;
      setState(() {
        _data = o;
        _kinds = k;
        _error = null;
        if (!keepStep || !_sections.any((s) => s['key'] == _step)) _step = _sections.first['key'] as String;
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  List<Map<String, dynamic>> get _sections =>
      [for (final s in (_data!['sections'] as List).cast<Map>()) Map<String, dynamic>.from(s)];

  Map<String, dynamic> get _current => _sections.firstWhere((s) => s['key'] == _step);

  /// Moves to another step, first keeping this step's answers; if they cannot be kept (a wrong answer), stays
  /// and shows what to fix.
  Future<void> _go(String key) async {
    if (key == _step) return;
    if (_dirty) {
      final ok = await _formKey.currentState?.save() ?? true;
      if (!ok) return;
    }
    if (mounted) setState(() => _step = key);
  }

  void _next(int by) {
    final keys = [for (final s in _sections) s['key'] as String];
    final i = keys.indexOf(_step) + by;
    if (i >= 0 && i < keys.length) _go(keys[i]);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Set up your school'))),
      body: _data == null
          ? Center(
              child: _error == null
                  ? const CircularProgressIndicator()
                  : Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(mainAxisSize: MainAxisSize.min, children: [
                        Text(_error!, key: const ValueKey('onboarding-error'), textAlign: TextAlign.center),
                        const SizedBox(height: 12),
                        FilledButton(onPressed: _load, child: Text(tr('Try again'))),
                      ])))
          : LayoutBuilder(builder: (context, c) => c.maxWidth >= 900 ? _wide() : _narrow()),
    );
  }

  Widget _wide() => Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(width: 300, child: ListView(padding: const EdgeInsets.all(16), children: [_progress(), const SizedBox(height: 8), ..._rail()])),
        const VerticalDivider(width: 1),
        Expanded(child: _content(const EdgeInsets.all(24))),
      ]);

  Widget _narrow() => Column(children: [
        Padding(padding: const EdgeInsets.fromLTRB(16, 12, 16, 0), child: _progress()),
        _stepPicker(),
        Expanded(child: _content(const EdgeInsets.all(16))),
        _bottomBar(),
      ]);

  Widget _progress() {
    final pct = (_data!['percent'] as num).toInt();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(trf('{n}% ready', {'n': pct}), key: const ValueKey('onboarding-percent'), style: Theme.of(context).textTheme.titleSmall),
      const SizedBox(height: 4),
      Semantics(
          label: '$pct percent ready',
          child: TweenAnimationBuilder<double>(
              tween: Tween(begin: 0, end: pct / 100),
              duration: Motion.reduced(context) ? Duration.zero : const Duration(milliseconds: 280),
              curve: Motion.easeOut,
              builder: (context, v, _) =>
                  LinearProgressIndicator(value: v, minHeight: 6, borderRadius: BorderRadius.circular(3)))),
    ]);
  }

  String _title(Map<String, dynamic> s) => uiHindi ? s['titleHi'] as String : s['title'] as String;

  IconData _icon(String status) =>
      status == 'done' ? Icons.check_circle : status == 'info' ? Icons.flag_outlined : Icons.radio_button_unchecked;

  List<Widget> _rail() => [
        for (final s in _sections)
          ListTile(
            key: ValueKey('step-${s['key']}'),
            selected: s['key'] == _step,
            leading: Icon(_icon(s['status'] as String), color: s['status'] == 'done' ? AppColors.success : null),
            title: Text(_title(s)),
            onTap: () => _go(s['key'] as String),
          ),
      ];

  Widget _stepPicker() {
    final i = _sections.indexWhere((s) => s['key'] == _step);
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 8, 0),
      child: TextButton.icon(
        key: const ValueKey('step-picker'),
        style: phoneTapTarget(context),
        icon: const Icon(Icons.list),
        label: Text(trf('Step {n} of {total}: {title}', {'n': i + 1, 'total': _sections.length, 'title': _title(_current)}),
            overflow: TextOverflow.ellipsis),
        onPressed: () => showModalBottomSheet<void>(
            context: context,
            showDragHandle: true,
            isScrollControlled: true,
            builder: (c) => SafeArea(
                child: ListView(shrinkWrap: true, children: [
              for (final s in _sections)
                ListTile(
                  key: ValueKey('pick-${s['key']}'),
                  selected: s['key'] == _step,
                  leading: Icon(_icon(s['status'] as String), color: s['status'] == 'done' ? AppColors.success : null),
                  title: Text(_title(s)),
                  onTap: () {
                    Navigator.pop(c);
                    _go(s['key'] as String);
                  },
                ),
            ]))),
      ),
    );
  }

  Widget _bottomBar() {
    final keys = [for (final s in _sections) s['key'] as String];
    final i = keys.indexOf(_step);
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(children: [
          if (i > 0) OutlinedButton(key: const ValueKey('step-back'), style: phoneTapTarget(context), onPressed: () => _next(-1), child: Text(tr('Back'))),
          const Spacer(),
          if (i < keys.length - 1)
            FilledButton(key: const ValueKey('step-next'), style: phoneTapTarget(context), onPressed: () => _next(1), child: Text(tr('Next'))),
        ]),
      ),
    );
  }

  Widget _content(EdgeInsets padding) {
    final s = _current;
    final items = [for (final i in (s['items'] as List).cast<Map>()) Map<String, dynamic>.from(i)];
    final theme = Theme.of(context);
    return FadeSlideIn(key: ValueKey('enter-${s['key']}'), child: ListView(key: ValueKey('content-${s['key']}'), padding: padding, children: [
      Text(_title(s), style: theme.textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w600)),
      const SizedBox(height: 4),
      Text(tr(s['intro'] as String), style: theme.textTheme.bodyMedium),
      const SizedBox(height: 16),
      if ((s['fields'] as List).isNotEmpty)
        _StepForm(
          key: _formKey,
          section: s,
          onDirty: (d) => _dirty = d,
          onSaved: () async {
            _dirty = false;
            await _load();
          },
        ),
      if (s['action'] == 'school_setup') _SetupAction(onDone: _load, saveFirst: () async => await _formKey.currentState?.save() ?? true),
      if (s['link'] != null)
        Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: OutlinedButton.icon(
              key: ValueKey('link-${s['key']}'),
              style: phoneTapTarget(context),
              onPressed: () => context.push(s['link'] as String).then((_) => _load()),
              icon: const Icon(Icons.open_in_new),
              label: Text(tr('Open this screen'))),
        ),
      if (s['key'] == 'calendar') _NationalHolidays(onDone: _load),
      if (s['key'] == 'people')
        Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: OutlinedButton.icon(
              key: const ValueKey('open-student-records'),
              style: phoneTapTarget(context),
              onPressed: () => context.push('/school/students'),
              icon: const Icon(Icons.badge_outlined),
              label: Text(tr('Student records'))),
        ),
      for (final k in (s['uploads'] as List).cast<String>())
        if (_kinds.any((x) => x.key == k))
          UploadPanel(
            key: ValueKey('panel-$k'),
            kind: _kinds.firstWhere((x) => x.key == k),
            latest: ((_data!['uploads'] as List).cast<Map>().where((u) => u['kind'] == k)).map((u) => Map<String, dynamic>.from(u)).firstOrNull,
            onChanged: _load,
          ),
      if (s['key'] == 'launch') _Launch(data: _data!, onGo: _go, onChanged: _load) else _Items(items: items, onGo: _go, onChanged: _load),
    ]));
  }
}

// ---------------------------------------------------------------------------------------------- the questions

class _StepForm extends StatefulWidget {
  final Map<String, dynamic> section;
  final void Function(bool dirty) onDirty;
  final Future<void> Function() onSaved;

  const _StepForm({super.key, required this.section, required this.onDirty, required this.onSaved});

  @override
  State<_StepForm> createState() => _StepFormState();
}

class _StepFormState extends State<_StepForm> {
  late final Map<String, dynamic> _v = _initial();
  final Map<String, TextEditingController> _text = {};
  Map<String, String> _errors = {};
  String? _problem;
  bool _saving = false;
  bool _saved = false;

  List<Map<String, dynamic>> get _fields =>
      [for (final f in (widget.section['fields'] as List).cast<Map>()) Map<String, dynamic>.from(f)];

  Map<String, dynamic> _initial() {
    final saved = Map<String, dynamic>.from(widget.section['answers'] as Map);
    final out = <String, dynamic>{};
    for (final f in _fields) {
      final k = f['key'] as String;
      out[k] = saved.containsKey(k) ? saved[k] : (saved.isEmpty ? f['default'] : null);
    }
    return out;
  }

  @override
  void dispose() {
    for (final c in _text.values) {
      c.dispose();
    }
    super.dispose();
  }

  void _set(String key, dynamic value) {
    setState(() {
      _v[key] = value;
      _errors.remove(key);
      _saved = false;
    });
    widget.onDirty(true);
  }

  bool _shown(Map<String, dynamic> f) {
    final cond = f['showIf'] as List?;
    if (cond == null) return true;
    final have = _v[cond[0]];
    if (have is List) return have.contains(cond[1]);
    if (cond[1] == 'true') return have == true;
    return '$have' == cond[1];
  }

  /// Sends the answers. False when the server wants another look at some of them (shown beside each).
  Future<bool> save() async {
    final answers = <String, dynamic>{};
    for (final f in _fields) {
      final k = f['key'] as String;
      if (!_shown(f)) continue;
      final v = _text[k] != null ? _text[k]!.text : _v[k];
      if (v == null || v == '' || (v is List && v.isEmpty)) continue;
      answers[k] = f['type'] == 'number' && v is String ? num.tryParse(v) ?? v : v;
    }
    setState(() {
      _saving = true;
      _problem = null;
      _errors = {};
    });
    try {
      await Ops.put('$onboardingBase/sections/${widget.section['key']}',
          body: {'answers': answers, 'baseVersion': widget.section['version']});
      widget.onDirty(false);
      if (mounted) setState(() => _saved = true);
      await widget.onSaved();
      return true;
    } catch (e) {
      if (mounted) {
        final fields = _fieldErrors(e);
        setState(() {
          _errors = fields;
          _problem = fields.isEmpty ? serverErrorMessage(e) : tr('Some answers need another look.');
        });
      }
      return false;
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Map<String, String> _fieldErrors(Object e) {
    final detail = e is OpsError ? e.detail : null;
    final f = detail is Map ? detail['fields'] : null;
    return f is Map ? {for (final en in f.entries) '${en.key}': '${en.value}'} : {};
  }

  @override
  Widget build(BuildContext context) {
    return Column(crossAxisAlignment: CrossAxisAlignment.start, key: ValueKey('form-${widget.section['key']}'), children: [
      for (final f in _fields)
        if (_shown(f)) Padding(padding: const EdgeInsets.only(bottom: 16), child: _field(context, f)),
      if (_problem != null)
        Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(_problem!, key: const ValueKey('form-problem'), style: TextStyle(color: Theme.of(context).colorScheme.error))),
      Row(children: [
        FilledButton(
            key: const ValueKey('save-answers'),
            style: phoneTapTarget(context),
            onPressed: _saving ? null : save,
            child: Text(_saving ? tr('Saving') : tr('Save'))),
        if (_saved) ...[
          const SizedBox(width: 12),
          Icon(Icons.check_circle, color: AppColors.success, size: 20, semanticLabel: tr('Saved')),
          const SizedBox(width: 4),
          Text(tr('Saved')),
        ],
      ]),
      const SizedBox(height: 24),
    ]);
  }

  Widget _field(BuildContext context, Map<String, dynamic> f) {
    final k = f['key'] as String, type = f['type'] as String;
    final label = tr(f['label'] as String) + (f['required'] == true ? ' *' : '');
    final help = (f['help'] as String).isEmpty ? null : tr(f['help'] as String);
    final error = _errors[k];
    final choices = [for (final c in (f['choices'] as List).cast<Map>()) (c['value'] as String, c['label'] as String)];
    switch (type) {
      case 'choice':
        final value = _v[k] as String?;
        return DropdownButtonFormField<String>(
          key: ValueKey('field-$k'),
          initialValue: choices.any((c) => c.$1 == value) ? value : null,
          isExpanded: true,
          decoration: InputDecoration(labelText: label, helperText: help, helperMaxLines: 4, errorText: error),
          items: [for (final c in choices) DropdownMenuItem(value: c.$1, child: Text(tr(c.$2), overflow: TextOverflow.ellipsis))],
          onChanged: (v) => _set(k, v),
        );
      case 'multi':
        final chosen = List<String>.from((_v[k] as List?) ?? const []);
        return Column(crossAxisAlignment: CrossAxisAlignment.start, key: ValueKey('field-$k'), children: [
          Text(label, style: Theme.of(context).textTheme.titleSmall),
          if (help != null) Text(help, style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: [
            for (final c in choices)
              FilterChip(
                label: Text(tr(c.$2)),
                selected: chosen.contains(c.$1),
                onSelected: (on) => _set(k, [for (final x in choices.map((e) => e.$1)) if ((x == c.$1) ? on : chosen.contains(x)) x]),
              ),
          ]),
          if (error != null) Padding(padding: const EdgeInsets.only(top: 4), child: Text(error, style: TextStyle(color: Theme.of(context).colorScheme.error))),
        ]);
      case 'bool':
        return SwitchListTile(
          key: ValueKey('field-$k'),
          contentPadding: EdgeInsets.zero,
          title: Text(label),
          subtitle: help == null ? null : Text(help),
          value: _v[k] == true,
          onChanged: (v) => _set(k, v),
        );
      case 'time':
        final c = _text.putIfAbsent(k, () => TextEditingController(text: _v[k] as String? ?? ''));
        return TextFormField(
          key: ValueKey('field-$k'),
          controller: c,
          readOnly: true,
          decoration: InputDecoration(labelText: label, helperText: help, errorText: error, suffixIcon: const Icon(Icons.schedule)),
          onTap: () async {
            final parts = c.text.split(':');
            final initial = TimeOfDay(hour: int.tryParse(parts.first) ?? 8, minute: parts.length > 1 ? int.tryParse(parts[1]) ?? 0 : 0);
            final t = await showTimePicker(context: context, initialTime: initial);
            if (t != null) {
              c.text = '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
              _set(k, c.text);
            }
          },
        );
      default:
        final c = _text.putIfAbsent(k, () => TextEditingController(text: _v[k] == null ? '' : '${_v[k]}'));
        return TextFormField(
          key: ValueKey('field-$k'),
          controller: c,
          maxLines: type == 'longtext' ? 3 : 1,
          maxLength: type == 'longtext' || type == 'text' ? (f['maxLength'] as num?)?.toInt() : null,
          keyboardType: switch (type) {
            'number' => TextInputType.number,
            'email' => TextInputType.emailAddress,
            'phone' => TextInputType.phone,
            'url' => TextInputType.url,
            _ => TextInputType.text,
          },
          decoration: InputDecoration(
              labelText: label,
              helperText: help ?? ((f['patternHint'] as String).isEmpty ? null : tr(f['patternHint'] as String)),
              helperMaxLines: 4,
              errorText: error,
              counterText: ''),
          onChanged: (v) => _set(k, v),
        );
    }
  }
}

// -------------------------------------------------------------------------------------- make the structure

class _SetupAction extends StatefulWidget {
  final Future<void> Function() onDone;
  final Future<bool> Function() saveFirst;
  const _SetupAction({required this.onDone, required this.saveFirst});

  @override
  State<_SetupAction> createState() => _SetupActionState();
}

class _SetupActionState extends State<_SetupAction> {
  Map<String, dynamic>? _result;
  String? _error;
  bool _busy = false;

  Future<void> _run() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (!await widget.saveFirst()) return;
      final r = Map<String, dynamic>.from(await Ops.post('$onboardingBase/setup', body: {}) as Map);
      if (!mounted) return;
      setState(() => _result = r);
      await widget.onDone();
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _result;
    return Padding(
      padding: const EdgeInsets.only(bottom: 24),
      child: AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tr('Make my school from these answers'), style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 4),
          Text(tr('Adds the year, terms, classes, sections, calendar and bell. Safe to press again: it adds only what is missing and changes nothing you already have.')),
          const SizedBox(height: 12),
          FilledButton.icon(
              key: const ValueKey('run-setup'),
              style: phoneTapTarget(context),
              onPressed: _busy ? null : _run,
              icon: const Icon(Icons.auto_fix_high_outlined),
              label: Text(_busy ? tr('Setting up') : tr('Set up my school'))),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))),
          if (r != null) ...[
            const SizedBox(height: 12),
            for (final c in (r['created'] as List)) _line(Icons.add_circle_outline, '$c', AppColors.success),
            for (final c in (r['alreadyExisted'] as List)) _line(Icons.check_circle_outline, '$c', Theme.of(context).disabledColor),
            for (final c in (r['skipped'] as List)) _line(Icons.info_outline, '$c', AppColors.warning),
          ],
        ]),
      ),
    );
  }

  Widget _line(IconData icon, String text, Color color) => Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 18, color: color),
        const SizedBox(width: 8),
        Expanded(child: Text(text)),
      ]));
}

/// One press adds the fixed-date national holidays in the school's year (ONB-6). Festivals that move every
/// year and a state's own list are not guessed; the answer says where those come from.
class _NationalHolidays extends StatefulWidget {
  final Future<void> Function() onDone;
  const _NationalHolidays({required this.onDone});

  @override
  State<_NationalHolidays> createState() => _NationalHolidaysState();
}

class _NationalHolidaysState extends State<_NationalHolidays> {
  Map<String, dynamic>? _result;
  String? _error;
  bool _busy = false;

  Future<void> _run() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = Map<String, dynamic>.from(await Ops.post('/admin/holidays/national', body: {}) as Map);
      if (!mounted) return;
      setState(() => _result = r);
      await widget.onDone();
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final r = _result;
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(tr('National holidays'), style: theme.textTheme.titleMedium),
          const SizedBox(height: 4),
          Text(tr('Adds Republic Day, Independence Day, Gandhi Jayanti and Christmas for your year. Safe to press again.')),
          const SizedBox(height: 12),
          FilledButton.icon(
              key: const ValueKey('add-national-holidays'),
              style: phoneTapTarget(context),
              onPressed: _busy ? null : _run,
              icon: const Icon(Icons.flag_outlined),
              label: Text(_busy ? tr('Adding') : tr('Add national holidays'))),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
          if (r != null) ...[
            const SizedBox(height: 12),
            for (final c in (r['added'] as List)) Text('+ $c'),
            for (final c in (r['alreadyThere'] as List)) Text('= $c', style: TextStyle(color: theme.disabledColor)),
            for (final c in (r['notDone'] as List)) Text('! $c', style: TextStyle(color: theme.colorScheme.error)),
            const SizedBox(height: 8),
            Text('${r['note']}', style: theme.textTheme.bodySmall),
          ],
        ]),
      ),
    );
  }
}

// ------------------------------------------------------------------------------------------- the checklist

class _Items extends StatelessWidget {
  final List<Map<String, dynamic>> items;
  final Future<void> Function(String key) onGo;
  final Future<void> Function() onChanged;
  const _Items({required this.items, required this.onGo, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    if (items.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Divider(height: 32),
      Text(tr('What this step needs'), style: Theme.of(context).textTheme.titleSmall),
      for (final i in items) ChecklistRow(item: i, onGo: onGo, onChanged: onChanged),
    ]);
  }
}

/// One checklist item: done or not, what is missing, and where to fix it.
class ChecklistRow extends StatelessWidget {
  final Map<String, dynamic> item;
  final Future<void> Function(String key) onGo;
  final Future<void> Function() onChanged;
  const ChecklistRow({super.key, required this.item, required this.onGo, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    final done = item['done'] == true, skipped = item['skipped'] == true, operator = item['owner'] == 'operator';
    final required = item['level'] == 'required';
    final theme = Theme.of(context);
    return ListTile(
      key: ValueKey('item-${item['key']}'),
      contentPadding: EdgeInsets.zero,
      leading: Icon(
          done ? Icons.check_circle : skipped ? Icons.remove_circle_outline : operator ? Icons.hourglass_empty : Icons.radio_button_unchecked,
          color: done ? AppColors.success : null,
          semanticLabel: done ? tr('Done') : skipped ? tr('Set aside') : operator ? tr('Waiting on our team') : tr('Not done yet')),
      title: Text(tr(item['title'] as String) + (required && !done ? ' *' : '')),
      subtitle: Text(serverLine(item['detail'] as String)),
      trailing: done || operator
          ? null
          : (!required
              ? TextButton(
                  key: ValueKey('skip-${item['key']}'),
                  onPressed: () async {
                    try {
                      await Ops.post('$onboardingBase/items/${item['key']}/skip', body: {'skipped': !skipped});
                      await onChanged();
                    } catch (e) {
                      if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
                    }
                  },
                  child: Text(skipped ? tr('Bring back') : tr('Set aside for now')))
              : Icon(Icons.chevron_right, color: theme.colorScheme.onSurfaceVariant)),
      onTap: done || operator
          ? null
          : () {
              final fix = item['fix'] as String;
              if (fix.startsWith('/')) {
                context.push(fix).then((_) => onChanged());
              } else {
                onGo(fix);
              }
            },
    );
  }
}

class _Launch extends StatefulWidget {
  final Map<String, dynamic> data;
  final Future<void> Function(String key) onGo;
  final Future<void> Function() onChanged;
  const _Launch({required this.data, required this.onGo, required this.onChanged});

  @override
  State<_Launch> createState() => _LaunchState();
}

class _LaunchState extends State<_Launch> {
  String? _error;
  bool _busy = false;

  Future<void> _launch() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.post('$onboardingBase/launch', body: {});
      await widget.onChanged();
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final items = [for (final i in (widget.data['items'] as List).cast<Map>()) Map<String, dynamic>.from(i)];
    final theme = Theme.of(context);
    final launched = widget.data['launchedAt'] as String?;
    final ready = widget.data['readyToLaunch'] == true;
    List<Map<String, dynamic>> of(String level, {bool operator = false}) =>
        [for (final i in items) if ((i['owner'] == 'operator') == operator && (operator || i['level'] == level)) i];
    Widget group(String title, List<Map<String, dynamic>> list) => list.isEmpty
        ? const SizedBox.shrink()
        : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Padding(padding: const EdgeInsets.only(top: 16), child: Text(title, style: theme.textTheme.titleSmall)),
            for (final i in list) ChecklistRow(item: i, onGo: widget.onGo, onChanged: widget.onChanged),
          ]);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (launched != null)
        AppCard(
            key: const ValueKey('launched'),
            child: Row(children: [
              const Icon(Icons.check_circle, color: AppColors.success),
              const SizedBox(width: 12),
              Expanded(child: Text(trf('Your school went live on {date}. You can keep finishing the items below.', {'date': launched.substring(0, 10)}))),
            ])),
      group(tr('Must be done'), of('required')),
      group(tr('Recommended'), of('recommended')),
      group(tr('Optional'), of('optional')),
      group(tr('Our team does these'), of('', operator: true)),
      const SizedBox(height: 24),
      if (launched == null)
        FilledButton.icon(
            key: const ValueKey('launch'),
            style: phoneTapTarget(context),
            onPressed: ready && !_busy ? _launch : null,
            icon: const Icon(Icons.rocket_launch_outlined),
            label: Text(tr('Go live'))),
      if (launched == null && !ready)
        Padding(padding: const EdgeInsets.only(top: 8), child: Text(tr('Finish the items marked * to go live.'), style: theme.textTheme.bodySmall)),
      if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
    ]);
  }
}

/// The wizard's checklist lines that the server builds around a number ("2 joined, 1 invited"), which no
/// fixed key can hold. Each pattern maps to a template translated in strings_hi_review.dart; a line that
/// matches none stays as the server wrote it.
String serverLine(String en) {
  final plain = tr(en);
  if (!uiHindi || plain != en) return plain;
  for (final (pattern, template) in _serverLinePatterns) {
    final m = pattern.firstMatch(en);
    if (m != null) return trf(template, {for (var i = 1; i <= m.groupCount; i++) 'a$i': m.group(i)});
  }
  return en;
}

final _serverLinePatterns = <(RegExp, String)>[
  (RegExp(r'^(\d+) joined, (\d+) invited$'), '{a1} joined, {a2} invited'),
  (RegExp(r'^(\d+) of (\d+) subject slots have a teacher$'), '{a1} of {a2} subject slots have a teacher'),
  (RegExp(r'^(\d+) joined$'), '{a1} joined'),
  (RegExp(r'^(\d+) holidays?$'), '{a1} holidays'),
  (RegExp(r'^(\d+) subjects?$'), '{a1} subjects'),
  (RegExp(r'^(\d+) fees?$'), '{a1} fees'),
  (RegExp(r'^(\d+) class(?:es)?, (\d+) sections?$'), '{a1} classes, {a2} sections'),
  (RegExp(r'^(.+): (\d+) terms?, (\d+) bell schedules?$'), '{a1}: {a2} terms, {a3} bell schedules'),
];
