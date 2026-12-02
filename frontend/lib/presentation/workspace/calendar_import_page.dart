import 'dart:convert';

import 'package:file_picker/file_picker.dart';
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

/// Read the school's calendar (MS-1): the principal pastes the calendar's text, the server proposes
/// an entry for each dated line, and nothing reaches the calendar until the principal has looked at
/// every entry, changed what is wrong and applied the ones ticked. An entry the reader is unsure of
/// says so; one that cannot be added says why. The server checks each entry again when it is applied.
class CalendarImportPage extends StatefulWidget {
  const CalendarImportPage({super.key});

  @override
  State<CalendarImportPage> createState() => _CalendarImportPageState();
}

/// Every kind a reviewer may choose, as the calendar's own routes name them.
const _kinds = ['public', 'school', 'holiday', 'emergency', 'event', 'half_day', 'exam_window', 'working_day'];

String _kindName(String kind) => switch (kind) {
      'public' => tr('Public holiday'),
      'school' => tr('School holiday'),
      'holiday' => tr('Holiday'),
      'emergency' => tr('Emergency closure'),
      'event' => tr('School event (a working day)'),
      'half_day' => tr('Half day'),
      'exam_window' => tr('Exam or revision days'),
      'working_day' => tr('Compensatory working day'),
      _ => kind,
    };

const _weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

class _Entry {
  final Map<String, dynamic> proposal;
  bool include;
  String label;
  String kind;
  int? lastPeriod;
  int? weekday;
  _Entry(this.proposal)
      : include = proposal['include'] == true,
        label = (proposal['label'] as String?) ?? '',
        kind = _kinds.contains(proposal['kind']) ? proposal['kind'] as String : 'holiday',
        lastPeriod = (proposal['lastPeriod'] as num?)?.toInt(),
        weekday = (proposal['timetableWeekday'] as num?)?.toInt();

  List<String> get issues => [for (final i in (proposal['issues'] as List? ?? const [])) i as String];
  List<String> get notes => [for (final i in (proposal['notes'] as List? ?? const [])) i as String];
  bool get canAdd => proposal['date'] != null && label.trim().isNotEmpty && kind != 'periodic_assessment';

  Map<String, dynamic> toBody() => {
        'date': proposal['date'],
        if (proposal['endDate'] != null) 'endDate': proposal['endDate'],
        'label': label.trim(),
        'kind': kind,
        if (kind == 'half_day' && lastPeriod != null) 'lastPeriod': lastPeriod,
        if (kind == 'working_day' && weekday != null) 'timetableWeekday': weekday,
      };
}

class _CalendarImportPageState extends State<CalendarImportPage> {
  final _text = TextEditingController();
  List<_Entry>? _entries;
  bool _busy = false;
  String? _error;
  // The calendar is read for one academic year. A school sent next year's calendar months before it
  // starts, so the principal chooses the year; the one running now is the default.
  List<Map<String, dynamic>> _years = const [];
  String? _yearId;

  @override
  void initState() {
    super.initState();
    _loadYears();
  }

  Future<void> _loadYears() async {
    try {
      final years = await Ops.list('/curriculum/academic-years', query: {'school_id': CurrentSession.schoolId});
      years.sort((a, b) => (a['startDate'] as String).compareTo(b['startDate'] as String));
      final today = DateTime.now().toIso8601String().substring(0, 10);
      final running = years.where((y) => (y['startDate'] as String).compareTo(today) <= 0 && (y['endDate'] as String).compareTo(today) >= 0);
      if (!mounted) return;
      setState(() {
        _years = years;
        _yearId = years.isEmpty ? null : (running.isNotEmpty ? running.first : years.last)['id'] as String;
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Map<String, dynamic>? get _yearQuery => _yearId == null ? null : {'academicYearId': _yearId};

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  /// The calendar as a file: a PDF (a month-grid calendar is read with its months) or an Excel sheet.
  Future<void> _chooseFile() async {
    try {
      final picked = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: ['pdf', 'xlsx']);
      if (picked == null || picked.files.isEmpty) return;
      final f = picked.files.single;
      final bytes = await f.readAsBytes();
      final isPdf = f.name.toLowerCase().endsWith('.pdf');
      if (bytes.length > (isPdf ? 6000000 : 2200000)) {
        setState(() => _error = tr('That file is too large. Send only the calendar pages, at most 6 MB for a PDF or 2 MB for an Excel file.'));
        return;
      }
      await _read(body: {isPdf ? 'pdf' : 'xlsx': base64Encode(bytes)});
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _read({Map<String, dynamic>? body}) async {
    if (body == null && _text.text.trim().isEmpty) {
      setState(() => _error = tr('Paste the calendar first, or choose a PDF or Excel file: one date or range of dates on each line.'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = Map<String, dynamic>.from(
          await Ops.post('$macroBase/calendar-import/read', body: body ?? {'text': _text.text}, query: _yearQuery) as Map);
      if (!mounted) return;
      final list = [for (final p in (r['proposals'] as List)) _Entry(Map<String, dynamic>.from(p as Map))];
      setState(() => _entries = list);
      if (list.isEmpty) setState(() => _error = tr('No line has a date in it. Put each date or range on its own line, such as "15 Aug 2026 Independence Day".'));
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  List<_Entry> get _chosen => [for (final e in _entries ?? const <_Entry>[]) if (e.include && e.canAdd) e];

  Future<void> _apply() async {
    final chosen = _chosen;
    final ok = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        key: const ValueKey('calimp-confirm'),
        title: Text(tr('Put these days on the calendar?')),
        content: Text(tr('{n} entries are added. Lessons on a closed day move, and the people affected are told.')
            .replaceAll('{n}', '${chosen.length}')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('calimp-confirm-yes'), onPressed: () => Navigator.pop(context, true),
              child: Text(tr('Apply'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = Map<String, dynamic>.from(await Ops.post('$macroBase/calendar-import/apply',
          body: {'entries': [for (final e in chosen) e.toBody()]}, query: _yearQuery) as Map);
      if (!mounted) return;
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(SnackBar(
          content: Text(tr('{n} days are on the calendar.').replaceAll('{n}', '${r['added']}'))));
      Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final entries = _entries;
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Read a calendar'))),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Text(tr('Paste the school\'s calendar, one date or range of dates on each line. You check every entry before anything is added.'),
            style: theme.textTheme.bodySmall),
        if (_years.length > 1) ...[
          const Gap(12),
          DropdownButtonFormField<String>(
            key: const ValueKey('calimp-year'),
            initialValue: _yearId,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Academic year')),
            items: [for (final y in _years) DropdownMenuItem(value: y['id'] as String, child: Text(y['label'] as String))],
            onChanged: (v) => setState(() {
              _yearId = v;
              _entries = null;          // entries read for another year are not shown against this one
            }),
          ),
        ],
        const Gap(12),
        TextField(
          key: const ValueKey('calimp-text'),
          controller: _text,
          minLines: 6,
          maxLines: 14,
          decoration: InputDecoration(
              labelText: tr('The calendar'), hintText: tr('15 Aug 2026 Independence Day'), alignLabelWithHint: true),
        ),
        const Gap(8),
        Align(
          alignment: Alignment.centerLeft,
          child: FilledButton.icon(
            key: const ValueKey('calimp-read'),
            style: phoneTapTarget(context),
            onPressed: _busy ? null : _read,
            icon: const Icon(Icons.fact_check_outlined),
            label: Text(tr('Read the calendar')),
          ),
        ),
        const Gap(8),
        Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton.icon(
            key: const ValueKey('calimp-file'),
            style: phoneTapTarget(context),
            onPressed: _busy ? null : _chooseFile,
            icon: const Icon(Icons.attach_file),
            label: Text(tr('Choose a PDF or Excel file')),
          ),
        ),
        if (_busy) const Padding(padding: EdgeInsets.only(top: 12), child: LinearProgressIndicator()),
        if (_error != null) ...[
          const Gap(12),
          Notice(key: const ValueKey('calimp-error'), kind: NoticeKind.danger, title: _error!),
        ],
        if (entries != null && entries.isNotEmpty) ...[
          const Gap(16),
          Text(tr('Check each entry'), style: theme.textTheme.titleMedium),
          const Gap(4),
          Text(tr('Tick the entries to add. Change a name or kind that is wrong. To change a date, fix the line and read it again.'),
              style: theme.textTheme.bodySmall),
          const Gap(8),
          for (var i = 0; i < entries.length; i++) _EntryCard(index: i, entry: entries[i], onChanged: () => setState(() {})),
          const Gap(8),
          FilledButton.icon(
            key: const ValueKey('calimp-apply'),
            style: phoneTapTarget(context),
            onPressed: _busy || _chosen.isEmpty ? null : _apply,
            icon: const Icon(Icons.event_available_outlined),
            label: Text(tr('Add {n} to the calendar').replaceAll('{n}', '${_chosen.length}')),
          ),
        ],
      ]),
    );
  }
}

class _EntryCard extends StatelessWidget {
  final int index;
  final _Entry entry;
  final VoidCallback onChanged;
  const _EntryCard({required this.index, required this.entry, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final e = entry;
    final p = e.proposal;
    final when = p['date'] == null
        ? ''
        : p['endDate'] == null
            ? readableDate(p['date'] as String)
            : tr('{a} to {b}').replaceAll('{a}', readableDate(p['date'] as String)).replaceAll('{b}', readableDate(p['endDate'] as String));
    final left = p['kind'] == 'periodic_assessment';
    return Card(
      key: ValueKey('calimp-entry-$index'),
      margin: const EdgeInsets.only(bottom: 8),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Checkbox(
              key: ValueKey('calimp-include-$index'),
              value: e.include && e.canAdd,
              onChanged: e.canAdd ? (v) { e.include = v ?? false; onChanged(); } : null,
            ),
            Expanded(child: Text(when.isEmpty ? (p['source'] as String? ?? '') : when, style: theme.textTheme.titleSmall)),
          ]),
          if (!left) ...[
            const Gap(4),
            TextFormField(
              key: ValueKey('calimp-label-$index'),
              initialValue: e.label,
              decoration: InputDecoration(labelText: tr('Name')),
              onChanged: (v) { e.label = v; onChanged(); },
            ),
            const Gap(8),
            DropdownButtonFormField<String>(
              key: ValueKey('calimp-kind-$index'),
              initialValue: e.kind,
              isExpanded: true,
              decoration: InputDecoration(labelText: tr('Kind of day')),
              items: [for (final k in _kinds) DropdownMenuItem(value: k, child: Text(_kindName(k)))],
              onChanged: (v) { e.kind = v ?? e.kind; onChanged(); },
            ),
            if (e.kind == 'half_day') ...[
              const Gap(8),
              DropdownButtonFormField<int>(
                key: ValueKey('calimp-lastperiod-$index'),
                initialValue: e.lastPeriod,
                decoration: InputDecoration(labelText: tr('Last period held')),
                items: [for (var n = 1; n <= 12; n++) DropdownMenuItem(value: n, child: Text('$n'))],
                onChanged: (v) { e.lastPeriod = v; onChanged(); },
              ),
            ],
            if (e.kind == 'working_day') ...[
              const Gap(8),
              DropdownButtonFormField<int>(
                key: ValueKey('calimp-weekday-$index'),
                initialValue: e.weekday,
                decoration: InputDecoration(labelText: tr('Runs the timetable of')),
                items: [for (var d = 0; d < _weekdays.length; d++) DropdownMenuItem(value: d, child: Text(tr(_weekdays[d])))],
                onChanged: (v) { e.weekday = v; onChanged(); },
              ),
            ],
          ] else
            Padding(padding: const EdgeInsets.only(left: 12), child: Text(p['source'] as String? ?? '', style: theme.textTheme.bodyMedium)),
          if (p['confidence'] == 'low' && !left)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(tr('Not sure what kind of day this is: check it.'), style: theme.textTheme.bodySmall),
            ),
          for (final n in e.notes)
            Padding(padding: const EdgeInsets.only(top: 6), child: Text(n, style: theme.textTheme.bodySmall)),
          if (e.issues.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Notice(key: ValueKey('calimp-issues-$index'), kind: NoticeKind.danger,
                  title: tr('Fix this before it can be added'), lines: e.issues),
            ),
        ]),
      ),
    );
  }
}
