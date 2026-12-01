import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';

import '../../core/download/pdf_saver.dart';
import '../../core/session/current_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'fees_page.dart' show formatRupees;
import 'grade_label.dart';
import 'ops_api.dart';
import '../../core/theme/motion.dart';
import 'strings.dart';

/// Whole rupees typed by a person to paise; null when it is not a number or is negative.
int? rupeesToPaise(String text) {
  final t = text.trim().replaceAll(',', '');
  if (t.isEmpty) return 0;
  final v = double.tryParse(t);
  if (v == null || v < 0) return null;
  return (v * 100).round();
}

Future<DateTime?> _pickDate(BuildContext context, DateTime? current) {
  final now = DateTime.now();
  return showDatePicker(
      context: context,
      initialDate: current ?? now,
      firstDate: DateTime(now.year - 2),
      lastDate: DateTime(now.year + 3));
}

/// The fee set-up tools of a school (FEE-1): the year's fee per class in one table, dues carried
/// from last year, and the detailed fee report. One page, three tabs, so a phone has one place
/// to look.
class FeeToolsPage extends StatefulWidget {
  const FeeToolsPage({super.key});

  @override
  State<FeeToolsPage> createState() => _FeeToolsPageState();
}

class _FeeToolsPageState extends State<FeeToolsPage> {
  List<Map<String, dynamic>>? _years;
  List<Map<String, dynamic>> _sections = const [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final years = await Ops.list('/curriculum/academic-years', query: {'school_id': CurrentSession.schoolId});
      if (years.isEmpty) throw OpsError(409, 'Your school has no academic year set up yet.');
      years.sort((a, b) => (a['startDate'] as String).compareTo(b['startDate'] as String));
      final sections = await Ops.list('/curriculum/academic-years/${years.last['id']}/sections');
      if (mounted) {
        setState(() {
          _years = years;
          _sections = sections;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final years = _years;
    return DefaultTabController(
      length: 3,
      child: Scaffold(
        appBar: destinationAppBar(
          context,
          title: Text(tr('Fee set-up and reports')),
          bottom: TabBar(isScrollable: true, tabs: [
            Tab(text: tr('Fee master')),
            Tab(text: tr('Carry dues over')),
            Tab(text: tr('Fee report')),
          ]),
        ),
        body: _error != null
            ? ErrorDisplay(message: _error!, onRetry: _load)
            : years == null
                ? const LoadingIndicator()
                : TabBarView(children: [
                    FeeMasterTab(yearId: '${years.last['id']}', sections: _sections),
                    RolloverTab(years: years),
                    FeeReportTab(sections: _sections),
                  ]),
      ),
    );
  }
}

/// Tuition, transport and other charges for every class in one table. Saving again updates the
/// amounts in place; a receipt is never touched.
class FeeMasterTab extends StatefulWidget {
  final String yearId;
  final List<Map<String, dynamic>> sections;
  const FeeMasterTab({super.key, required this.yearId, required this.sections});

  @override
  State<FeeMasterTab> createState() => _FeeMasterTabState();
}

class _FeeMasterTabState extends State<FeeMasterTab> {
  late final List<int> _grades =
      {for (final s in widget.sections) s['gradeNumber'] as int}.toList()..sort();
  final Map<int, List<TextEditingController>> _cells = {};
  DateTime? _due;
  bool _loaded = false, _saving = false;
  String? _error, _done;

  @override
  void initState() {
    super.initState();
    for (final g in _grades) {
      _cells[g] = [TextEditingController(), TextEditingController(), TextEditingController()];
    }
    _prefill();
  }

  @override
  void dispose() {
    for (final c in _cells.values) {
      for (final x in c) {
        x.dispose();
      }
    }
    super.dispose();
  }

  static const _names = ['Tuition', 'Transport', 'Other charges'];

  Future<void> _prefill() async {
    try {
      final heads = await Ops.list('/fees/heads', query: {'academicYearId': widget.yearId});
      for (final h in heads) {
        final i = _names.indexOf('${h['name']}');
        final g = h['grade'];
        if (i < 0 || g is! int || !_cells.containsKey(g)) continue;
        _cells[g]![i].text = '${(h['amountPaise'] as int) ~/ 100}';
        _due ??= DateTime.tryParse('${h['dueDate']}');
      }
      if (mounted) setState(() => _loaded = true);
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = serverErrorMessage(e);
          _loaded = true;
        });
      }
    }
  }

  Future<void> _save() async {
    if (_due == null) {
      setState(() => _error = tr('Choose the due date these fees fall due on.'));
      return;
    }
    final rows = <Map<String, dynamic>>[];
    for (final g in _grades) {
      final p = [for (final c in _cells[g]!) rupeesToPaise(c.text)];
      if (p.any((x) => x == null)) {
        setState(() => _error = '${gradeLabel(g)}: ${tr('enter rupees as a number, or leave it empty.')}');
        return;
      }
      if (p.every((x) => x == 0)) continue;
      rows.add({'grade': g, 'tuitionPaise': p[0], 'transportPaise': p[1], 'otherPaise': p[2]});
    }
    if (rows.isEmpty) {
      setState(() => _error = tr('Enter at least one fee for one class.'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
      _done = null;
    });
    try {
      await Ops.put('/fees/master', body: {'academicYearId': widget.yearId, 'dueDate': isoDate(_due!), 'rows': rows});
      if (mounted) setState(() => _done = trf('Saved the fees of {n} classes.', {'n': rows.length}));
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (!_loaded) return const LoadingIndicator();
    if (_grades.isEmpty) {
      return EmptyState(
          icon: Icons.table_rows_outlined,
          title: tr('No classes yet'),
          message: tr('Add the classes and sections first, then set their fees here.'));
    }
    Widget field(int g, int i, String label) => Expanded(
          child: Padding(
            padding: const EdgeInsets.only(right: 8),
            child: TextField(
              key: ValueKey('master-$g-$i'),
              controller: _cells[g]![i],
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: label, isDense: true, prefixText: 'Rs '),
            ),
          ),
        );
    return ListView(key: const ValueKey('fee-master'), padding: const EdgeInsets.all(16), children: [
      Text(tr('Each fee is charged to every student of the class. Transport is charged only to students who use it.'),
          style: theme.textTheme.bodyMedium),
      const SizedBox(height: 12),
      Align(
        alignment: Alignment.centerLeft,
        child: OutlinedButton.icon(
          key: const ValueKey('master-due'),
          onPressed: () async {
            final d = await _pickDate(context, _due);
            if (d != null) setState(() => _due = d);
          },
          icon: const Icon(Icons.event_outlined),
          label: Text(_due == null ? tr('Due date') : '${tr('Due')} ${friendlyDate(isoDate(_due!))}'),
        ),
      ),
      const SizedBox(height: 8),
      for (final g in _grades)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(gradeLabel(g), style: theme.textTheme.titleSmall),
            const SizedBox(height: 4),
            // Three fields do not fit a phone in one row, so they wrap.
            LayoutBuilder(
              builder: (context, box) => box.maxWidth < 520
                  ? Column(children: [
                      Row(children: [field(g, 0, tr('Tuition'))]),
                      const SizedBox(height: 8),
                      Row(children: [field(g, 1, tr('Transport')), field(g, 2, tr('Other'))]),
                    ])
                  : Row(children: [field(g, 0, tr('Tuition')), field(g, 1, tr('Transport')), field(g, 2, tr('Other'))]),
            ),
          ]),
        ),
      if (_error != null) Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
      if (_done != null) Text(_done!, key: const ValueKey('master-done')),
      const SizedBox(height: 12),
      Align(
        alignment: Alignment.centerLeft,
        child: FilledButton(
          key: const ValueKey('master-save'),
          onPressed: _saving ? null : _save,
          child: Text(tr('Save fees')),
        ),
      ),
    ]);
  }
}

/// What students still owe from last year, added to this year's fees once. Always shown as a
/// preview first; running it twice carries nothing twice.
class RolloverTab extends StatefulWidget {
  final List<Map<String, dynamic>> years;
  const RolloverTab({super.key, required this.years});

  @override
  State<RolloverTab> createState() => _RolloverTabState();
}

class _RolloverTabState extends State<RolloverTab> {
  late String? _from = widget.years.length > 1 ? '${widget.years[widget.years.length - 2]['id']}' : null;
  late final String _to = '${widget.years.last['id']}';
  DateTime? _due;
  Map<String, dynamic>? _preview;
  bool _busy = false;
  String? _error, _done;

  String _yearName(Map y) => '${y['label'] ?? y['startDate']}';

  Future<void> _run({required bool dry}) async {
    final from = _from;
    if (from == null || _due == null) {
      setState(() => _error = tr('Choose last year and the date the carried dues fall due.'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _done = null;
    });
    try {
      final r = await Ops.post('/fees/rollover',
          body: {'fromYearId': from, 'toYearId': _to, 'dueDate': isoDate(_due!), 'dryRun': dry});
      if (!mounted) return;
      final m = Map<String, dynamic>.from(r as Map);
      setState(() {
        if (dry) {
          _preview = m;
        } else {
          _preview = null;
          _done = trf('Carried {amount} for {n} students.', {'amount': formatRupees(m['carriedPaise'] as int), 'n': m['carried']});
        }
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (widget.years.length < 2) {
      return EmptyState(
          icon: Icons.event_repeat_outlined,
          title: tr('Only one year so far'),
          message: tr('Add the new academic year first. Dues are carried from the old year into it.'));
    }
    final p = _preview;
    return ListView(key: const ValueKey('rollover'), padding: const EdgeInsets.all(16), children: [
      AppCard(
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(Icons.warning_amber_outlined, color: theme.colorScheme.error),
          const SizedBox(width: 12),
          Expanded(
              child: Text(tr('Run this before you promote students. Promotion moves each student into the new class, and their old class is then no longer known.'))),
        ]),
      ),
      const SizedBox(height: 16),
      DropdownButtonFormField<String>(
        key: const ValueKey('rollover-from'),
        initialValue: _from,
        decoration: InputDecoration(labelText: tr('Carry dues from')),
        items: [
          for (final y in widget.years.where((y) => '${y['id']}' != _to))
            DropdownMenuItem(value: '${y['id']}', child: Text(_yearName(y))),
        ],
        onChanged: (v) => setState(() {
          _from = v;
          _preview = null;
        }),
      ),
      const SizedBox(height: 8),
      Text('${tr('Into')}: ${_yearName(widget.years.last)}', style: theme.textTheme.bodyMedium),
      const SizedBox(height: 8),
      Align(
        alignment: Alignment.centerLeft,
        child: OutlinedButton.icon(
          key: const ValueKey('rollover-due'),
          onPressed: () async {
            final d = await _pickDate(context, _due);
            if (d != null) {
              setState(() {
                _due = d;
                _preview = null;
              });
            }
          },
          icon: const Icon(Icons.event_outlined),
          label: Text(_due == null ? tr('Due date') : '${tr('Due')} ${friendlyDate(isoDate(_due!))}'),
        ),
      ),
      const SizedBox(height: 12),
      Align(
        alignment: Alignment.centerLeft,
        child: FilledButton.tonal(
          key: const ValueKey('rollover-preview'),
          onPressed: _busy ? null : () => _run(dry: true),
          child: Text(tr('Preview')),
        ),
      ),
      if (_error != null)
        Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
      if (_done != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_done!, key: const ValueKey('rollover-done'))),
      if (p != null) ...[
        const SizedBox(height: 16),
        AppCard(
          key: const ValueKey('rollover-result'),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(trf('{n} students owe {amount} from last year, to be carried now.', {'n': p['carried'], 'amount': formatRupees(p['carriedPaise'] as int)}),
                style: theme.textTheme.titleSmall?.merge(Motion.figures)),
            if ((p['alreadyCarried'] as int) > 0)
              Text(trf('{n} were carried before and are left as they are.', {'n': p['alreadyCarried']}),
                  style: theme.textTheme.bodySmall),
            const SizedBox(height: 12),
            FilledButton(
              key: const ValueKey('rollover-apply'),
              onPressed: _busy || (p['carried'] as int) == 0 ? null : () => _run(dry: false),
              child: Text(tr('Carry these dues over')),
            ),
          ]),
        ),
      ],
    ]);
  }
}

/// Every student's fee position, with class and status filters and a CSV or Excel download.
class FeeReportTab extends StatefulWidget {
  final List<Map<String, dynamic>> sections;
  const FeeReportTab({super.key, required this.sections});

  @override
  State<FeeReportTab> createState() => _FeeReportTabState();
}

class _FeeReportTabState extends State<FeeReportTab> {
  String? _section, _status;
  String? _message;
  bool _busy = false;

  Future<void> _download(String format) async {
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final bytes = await Ops.bytes('/fees/report/export', query: {
        'format': format,
        if (_section != null) 'sectionId': _section,
        if (_status != null) 'status': _status,
      });
      await GetIt.I<PdfSaver>().save(bytes, 'fee-report.$format');
      if (mounted) setState(() => _message = tr('The report is downloaded.'));
    } catch (e) {
      if (mounted) setState(() => _message = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final sections = [...widget.sections]..sort((a, b) {
        final c = (a['gradeNumber'] as int).compareTo(b['gradeNumber'] as int);
        return c != 0 ? c : '${a['name']}'.compareTo('${b['name']}');
      });
    return ListView(key: const ValueKey('fee-report'), padding: const EdgeInsets.all(16), children: [
      Text(tr('One row for each student: last year\'s due, this year\'s fees, concession, paid, still due and the last payment.'),
          style: theme.textTheme.bodyMedium),
      const SizedBox(height: 12),
      DropdownButtonFormField<String?>(
        key: const ValueKey('report-class'),
        initialValue: _section,
        decoration: InputDecoration(labelText: tr('Class')),
        items: [
          DropdownMenuItem<String?>(value: null, child: Text(tr('Every class'))),
          for (final s in sections)
            DropdownMenuItem<String?>(value: '${s['id']}', child: Text(sectionLabel(s['gradeNumber'] as int, '${s['name']}'))),
        ],
        onChanged: (v) => setState(() => _section = v),
      ),
      const SizedBox(height: 12),
      DropdownButtonFormField<String?>(
        key: const ValueKey('report-status'),
        initialValue: _status,
        decoration: InputDecoration(labelText: tr('Show')),
        items: [
          DropdownMenuItem<String?>(value: null, child: Text(tr('Everyone'))),
          DropdownMenuItem<String?>(value: 'pending', child: Text(tr('Nothing paid yet'))),
          DropdownMenuItem<String?>(value: 'partial', child: Text(tr('Part paid'))),
          DropdownMenuItem<String?>(value: 'paid', child: Text(tr('Paid in full'))),
        ],
        onChanged: (v) => setState(() => _status = v),
      ),
      const SizedBox(height: 16),
      Wrap(spacing: 12, runSpacing: 8, children: [
        FilledButton.icon(
          key: const ValueKey('report-xlsx'),
          onPressed: _busy ? null : () => _download('xlsx'),
          icon: const Icon(Icons.download_outlined),
          label: Text(tr('Excel')),
        ),
        OutlinedButton.icon(
          key: const ValueKey('report-csv'),
          onPressed: _busy ? null : () => _download('csv'),
          icon: const Icon(Icons.download_outlined),
          label: const Text('CSV'),
        ),
      ]),
      if (_message != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_message!)),
    ]);
  }
}
