import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';
import 'package:go_router/go_router.dart';

import '../../core/download/pdf_saver.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

/// How ready each class's records are for the census (UDISE+) and for APAAR IDs: what is missing,
/// student by student, and a sheet to hand to whoever fills the forms (UDISE-1). AcademicOS does not
/// send anything to either system; the page says so.
class ReadinessPage extends StatefulWidget {
  const ReadinessPage({super.key});

  @override
  State<ReadinessPage> createState() => _ReadinessPageState();
}

class _ReadinessPageState extends State<ReadinessPage> {
  Map<String, dynamic>? _data;
  String? _error, _note;
  bool _onlyGaps = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await Ops.map('/readiness');
      if (mounted) {
        setState(() {
          _data = d;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _export() async {
    setState(() => _note = null);
    try {
      final bytes = await Ops.bytes('/readiness/export', query: {'format': 'csv'});
      await GetIt.I<PdfSaver>().save(bytes, 'udise-apaar-prep.csv');
      if (mounted) setState(() => _note = tr('The sheet was saved.'));
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: destinationAppBar(context, title: Text(tr('Census and APAAR readiness'))),
        body: _body(context),
      );

  Widget _body(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final d = _data;
    if (d == null) return const LoadingIndicator();
    final theme = Theme.of(context);
    final students = (d['students'] as List).cast<Map<String, dynamic>>();
    final classes = (d['classes'] as List).cast<Map<String, dynamic>>();
    final shown = [for (final s in students) if (!_onlyGaps || s['ready'] != true) s];
    return ListView(padding: const EdgeInsets.all(16), children: [
      Wrap(spacing: 12, runSpacing: 12, children: [
        _figure(theme, tr('Students'), '${d['total']}'),
        _figure(theme, tr('Records complete'), '${d['ready']}'),
        _figure(theme, tr('APAAR ID done'), '${d['apaarDone']}'),
      ]),
      const SizedBox(height: 16),
      Text('${d['whatThisIsNot']}', key: const ValueKey('not-note'), style: theme.textTheme.bodySmall),
      const SizedBox(height: 12),
      Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
        FilledButton.tonalIcon(
          key: const ValueKey('export-sheet'),
          onPressed: _export,
          icon: const Icon(Icons.download_outlined),
          label: Text(tr('Download the sheet')),
        ),
        OutlinedButton.icon(
          key: const ValueKey('open-records'),
          onPressed: () => context.go('/school/students'),
          icon: const Icon(Icons.edit_note_outlined),
          label: Text(tr('Fix student records')),
        ),
      ]),
      if (_note != null)
        Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_note!, key: const ValueKey('readiness-note'))),
      const SizedBox(height: 24),
      Text(tr('By class'), style: theme.textTheme.titleMedium),
      const SizedBox(height: 8),
      for (final c in classes)
        ListTile(
          key: ValueKey('class-${c['section']}'),
          contentPadding: EdgeInsets.zero,
          title: Text('${c['section']}'),
          subtitle: Text(trf('{a} of {b} records complete · {c} APAAR IDs done',
              {'a': c['ready'], 'b': c['students'], 'c': c['apaarDone']})),
          trailing: SizedBox(
            width: 96,
            child: LinearProgressIndicator(value: (c['students'] as int) == 0 ? 0 : (c['ready'] as int) / (c['students'] as int)),
          ),
        ),
      const SizedBox(height: 24),
      Row(children: [
        Expanded(child: Text(tr('Students'), style: theme.textTheme.titleMedium)),
        FilterChip(
          key: const ValueKey('only-gaps'),
          label: Text(tr('Only those with gaps')),
          selected: _onlyGaps,
          onSelected: (v) => setState(() => _onlyGaps = v),
        ),
      ]),
      const SizedBox(height: 8),
      if (shown.isEmpty)
        EmptyState(
            icon: Icons.task_alt_outlined,
            title: tr('Nothing to fix'),
            message: tr('Every student record is complete.')),
      for (final s in shown)
        ExpansionTile(
          key: ValueKey('student-${s['studentId']}'),
          tilePadding: EdgeInsets.zero,
          title: Text('${s['name']}'),
          subtitle: Text('${s['section']}'),
          trailing: ChipTag(label: s['ready'] == true ? tr('Complete') : trf('{n} to fix', {'n': (s['issues'] as List).length})),
          children: [
            for (final i in (s['issues'] as List).cast<Map<String, dynamic>>())
              ListTile(
                dense: true,
                leading: Icon(i['severity'] == 'error' ? Icons.error_outline : Icons.info_outline),
                title: Text('${i['text']}'),
              ),
          ],
        ),
    ]);
  }

  Widget _figure(ThemeData theme, String label, String value) => SizedBox(
        width: 160,
        child: Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(value, style: theme.textTheme.headlineSmall),
              const SizedBox(height: 4),
              Text(label, style: theme.textTheme.bodySmall),
            ]),
          ),
        ),
      );
}
