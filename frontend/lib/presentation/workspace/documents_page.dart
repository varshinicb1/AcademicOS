import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';

import '../../core/download/pdf_saver.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

String documentKindLabel(String k) => switch (k) {
      'bonafide' => tr('Bonafide certificate'),
      'report_card' => tr('Report card'),
      _ => k,
    };

/// Certificates and report cards the school issues with a number and a verification code (DOC-1). Each is
/// a PDF whose QR opens a public page saying the school issued it. It is not a DigiLocker or APAAR
/// record: nothing is pushed anywhere, and the page says so.
class DocumentsPage extends StatefulWidget {
  const DocumentsPage({super.key});

  @override
  State<DocumentsPage> createState() => _DocumentsPageState();
}

class _DocumentsPageState extends State<DocumentsPage> {
  List<Map<String, dynamic>>? _docs;
  String? _error, _note;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Ops.list('/documents');
      if (mounted) {
        setState(() {
          _docs = r;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _issue() async {
    final done = await showDialog<bool>(context: context, builder: (_) => const _IssueDialog());
    if (done == true) _load();
  }

  Future<void> _pdf(Map<String, dynamic> d) async {
    setState(() => _note = null);
    try {
      final bytes = await Ops.bytes('/documents/${d['id']}/pdf');
      await GetIt.I<PdfSaver>().save(bytes, 'document-${d['number']}.pdf');
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  Future<void> _revoke(Map<String, dynamic> d) async {
    final reason = TextEditingController();
    final go = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(tr('Withdraw this document')),
        content: TextField(
          key: const ValueKey('revoke-reason'),
          controller: reason,
          decoration: InputDecoration(labelText: tr('Why it is withdrawn'), helperText: tr('At least 3 letters')),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(
              key: const ValueKey('revoke-save'), onPressed: () => Navigator.pop(context, true), child: Text(tr('Withdraw'))),
        ],
      ),
    );
    final text = reason.text.trim();
    if (go != true) return;
    setState(() => _note = null);
    try {
      await Ops.post('/documents/${d['id']}/revoke', body: {'reason': text});
      await _load();
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: destinationAppBar(context, title: Text(tr('Certificates'))),
        body: _body(context),
      );

  Widget _body(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final docs = _docs;
    if (docs == null) return const LoadingIndicator();
    final theme = Theme.of(context);
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text(
          tr('Each certificate carries a number and a QR code. Scanning it opens a page that says this school issued it. '
              'It is not sent to DigiLocker or APAAR.'),
          style: theme.textTheme.bodySmall),
      const SizedBox(height: 12),
      FilledButton.icon(
        key: const ValueKey('issue-document'),
        onPressed: _issue,
        icon: const Icon(Icons.add),
        label: Text(tr('Issue a certificate')),
      ),
      if (_note != null) Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_note!, key: const ValueKey('doc-note'))),
      const SizedBox(height: 16),
      if (docs.isEmpty)
        EmptyState(
            icon: Icons.workspace_premium_outlined,
            title: tr('Nothing issued yet'),
            message: tr('Issue a bonafide certificate or a report card for a student.')),
      for (final d in docs)
        Card(
          key: ValueKey('doc-${d['id']}'),
          child: ListTile(
            title: Text('${documentKindLabel('${d['kind']}')} · ${d['number']}'),
            subtitle: Text([
              '${d['title']}',
              friendlyDate('${d['issuedAt']}'.substring(0, 10)),
              '${tr('Code')} ${d['code']}',
              if (d['status'] == 'revoked') '${tr('Withdrawn')}: ${d['revokeReason']}',
            ].join(' · ')),
            isThreeLine: true,
            trailing: Wrap(spacing: 4, children: [
              IconButton(
                key: ValueKey('pdf-${d['id']}'),
                tooltip: tr('Download PDF'),
                onPressed: () => _pdf(d),
                icon: const Icon(Icons.download_outlined),
              ),
              if (d['status'] != 'revoked')
                IconButton(
                  key: ValueKey('revoke-${d['id']}'),
                  tooltip: tr('Withdraw'),
                  onPressed: () => _revoke(d),
                  icon: const Icon(Icons.block_outlined),
                ),
            ]),
          ),
        ),
    ]);
  }
}

class _IssueDialog extends StatefulWidget {
  const _IssueDialog();

  @override
  State<_IssueDialog> createState() => _IssueDialogState();
}

class _IssueDialogState extends State<_IssueDialog> {
  List<Map<String, dynamic>>? _students, _terms;
  String _kind = 'bonafide';
  String? _student, _term, _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final students = await Ops.list('/admin/students/profiles');
      final years = await Ops.list('/curriculum/academic-years');
      final terms = <Map<String, dynamic>>[];
      if (years.isNotEmpty) {
        years.sort((a, b) => '${a['startDate']}'.compareTo('${b['startDate']}'));
        terms.addAll(await Ops.list('/curriculum/academic-years/${years.last['id']}/terms'));
      }
      if (!mounted) return;
      setState(() {
        _students = students;
        _terms = terms;
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.post('/documents', body: {
        'kind': _kind,
        'studentId': _student,
        if (_kind == 'report_card' && _term != null) 'termId': _term,
      });
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final students = _students;
    return AlertDialog(
      title: Text(tr('Issue a certificate')),
      content: SingleChildScrollView(
        child: students == null && _error == null
            ? const LoadingIndicator()
            : Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
                DropdownButtonFormField<String>(
                  isExpanded: true,
                  key: const ValueKey('doc-kind'),
                  initialValue: _kind,
                  decoration: InputDecoration(labelText: tr('Kind')),
                  items: [
                    for (final k in ['bonafide', 'report_card'])
                      DropdownMenuItem(value: k, child: Text(documentKindLabel(k))),
                  ],
                  onChanged: (v) => setState(() => _kind = v ?? _kind),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  isExpanded: true,
                  key: const ValueKey('doc-student'),
                  initialValue: _student,
                  decoration: InputDecoration(labelText: tr('Student')),
                  items: [
                    for (final s in students ?? const <Map<String, dynamic>>[])
                      DropdownMenuItem(value: '${s['studentId']}', child: Text('${s['name']} · ${s['section']}')),
                  ],
                  onChanged: (v) => setState(() => _student = v),
                ),
                if (_kind == 'report_card') ...[
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    isExpanded: true,
                    key: const ValueKey('doc-term'),
                    initialValue: _term,
                    decoration: InputDecoration(labelText: tr('Term')),
                    items: [
                      for (final t in _terms ?? const <Map<String, dynamic>>[])
                        DropdownMenuItem(value: '${t['id']}', child: Text('${t['name']}')),
                    ],
                    onChanged: (v) => setState(() => _term = v),
                  ),
                ],
                if (_error != null)
                  Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_error!, isError: true, key: const ValueKey('doc-error'))),
              ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
        FilledButton(
            key: const ValueKey('doc-save'),
            onPressed: _busy || _student == null ? null : _save,
            child: Text(tr('Issue'))),
      ],
    );
  }
}
