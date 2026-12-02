import 'package:flutter/material.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

String privacyKindLabel(String k) => switch (k) {
      'access' => tr('See their data'),
      'correction' => tr('Correct their data'),
      'erasure' => tr('Erase their data'),
      'grievance' => tr('Complaint'),
      'nomination' => tr('Nominate someone to act'),
      _ => k,
    };

String privacyStatusLabel(String s) => switch (s) {
      'open' => tr('Open'),
      'overdue' => tr('Overdue'),
      'closed' => tr('Closed'),
      _ => s,
    };

String _roleLabel(String r) => switch (r) {
      'parent' => tr('Parent'),
      'guardian' => tr('Guardian'),
      'student' => tr('Student'),
      _ => tr('School'),
    };

String _stepLabel(String s) => switch (s) {
      'cert_in_reported' => tr('Reported to CERT-In'),
      'board_intimated' => tr('Data Protection Board told'),
      'board_report_filed' => tr('Board report filed'),
      'school_informed' => tr('School management told'),
      'guardians_informed' => tr('Parents told'),
      _ => s,
    };

String _breachKindLabel(String k) => switch (k) {
      'data_breach' => tr('Data breach'),
      'data_leak' => tr('Data leak'),
      'unauthorised_access' => tr('Unauthorised access'),
      'identity_theft' => tr('Identity theft'),
      'phishing' => tr('Phishing'),
      _ => tr('Other'),
    };

/// Parents' and students' data requests with their deadlines, and data-breach incidents with the
/// notices due (PRIV-1). It records what the school did and when; it sends nothing to a regulator.
class PrivacyPage extends StatelessWidget {
  const PrivacyPage({super.key});

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 2,
        child: Scaffold(
          appBar: destinationAppBar(
            context,
            title: Text(tr('Privacy')),
            bottom: TabBar(tabs: [Tab(text: tr('Requests')), Tab(text: tr('Incidents'))]),
          ),
          body: const TabBarView(children: [PrivacyRequestsTab(), PrivacyIncidentsTab()]),
        ),
      );
}

class PrivacyRequestsTab extends StatefulWidget {
  const PrivacyRequestsTab({super.key});

  @override
  State<PrivacyRequestsTab> createState() => _PrivacyRequestsTabState();
}

class _PrivacyRequestsTabState extends State<PrivacyRequestsTab> {
  Map<String, dynamic>? _data;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await Ops.map('/privacy/requests');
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

  Future<void> _new() async {
    final done = await showDialog<bool>(context: context, builder: (_) => const _NewRequestDialog());
    if (done == true) _load();
  }

  Future<void> _resolve(Map<String, dynamic> r) async {
    final done = await showDialog<bool>(context: context, builder: (_) => _ResolveDialog(request: r));
    if (done == true) _load();
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final d = _data;
    if (d == null) return const LoadingIndicator();
    final rows = (d['requests'] as List).cast<Map<String, dynamic>>();
    final theme = Theme.of(context);
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text(trf('{n} open, {m} overdue.', {'n': d['open'], 'm': d['overdue']}), style: theme.textTheme.titleMedium),
      const SizedBox(height: 8),
      Text(
          tr('A parent, guardian or student can ask to see, correct or erase their data, or make a complaint. '
              'Log each one the day it arrives; the due date is counted for you.'),
          style: theme.textTheme.bodySmall),
      const SizedBox(height: 12),
      FilledButton.icon(
        key: const ValueKey('new-request'),
        onPressed: _new,
        icon: const Icon(Icons.add),
        label: Text(tr('Log a request')),
      ),
      const SizedBox(height: 16),
      if (rows.isEmpty)
        EmptyState(
            icon: Icons.privacy_tip_outlined,
            title: tr('No requests yet'),
            message: tr('When a parent or student asks about their data, log it here.')),
      for (final r in rows)
        Card(
          key: ValueKey('request-${r['id']}'),
          child: ListTile(
            title: Text(privacyKindLabel('${r['kind']}')),
            subtitle: Text([
              _roleLabel('${r['requesterRole']}'),
              '${tr('Received')} ${friendlyDate('${r['receivedOn']}')}',
              '${tr('Due')} ${friendlyDate('${r['dueOn']}')}',
              if (r['status'] != 'closed' && r['daysLeft'] != null)
                (r['daysLeft'] as int) < 0
                    ? trf('{n} days late', {'n': -(r['daysLeft'] as int)})
                    : trf('{n} days left', {'n': r['daysLeft']}),
              if (r['outcomeNote'] != null) '${r['outcomeNote']}',
            ].join(' · ')),
            trailing: r['status'] == 'closed'
                ? ChipTag(label: privacyStatusLabel('closed'))
                : TextButton(
                    key: ValueKey('resolve-${r['id']}'),
                    onPressed: () => _resolve(r),
                    child: Text(tr('Close')),
                  ),
          ),
        ),
    ]);
  }
}

class _NewRequestDialog extends StatefulWidget {
  const _NewRequestDialog();

  @override
  State<_NewRequestDialog> createState() => _NewRequestDialogState();
}

class _NewRequestDialogState extends State<_NewRequestDialog> {
  String _kind = 'access', _role = 'parent';
  final _note = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.post('/privacy/requests', body: {'kind': _kind, 'requesterRole': _role, 'note': _note.text.trim()});
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(tr('Log a request')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            DropdownButtonFormField<String>(
              isExpanded: true,
              key: const ValueKey('request-kind'),
              initialValue: _kind,
              decoration: InputDecoration(labelText: tr('What they ask')),
              items: [
                for (final k in ['access', 'correction', 'erasure', 'grievance', 'nomination'])
                  DropdownMenuItem(value: k, child: Text(privacyKindLabel(k))),
              ],
              onChanged: (v) => setState(() => _kind = v ?? _kind),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              isExpanded: true,
              key: const ValueKey('request-role'),
              initialValue: _role,
              decoration: InputDecoration(labelText: tr('Who is asking')),
              items: [
                for (final k in ['parent', 'guardian', 'student', 'school'])
                  DropdownMenuItem(value: k, child: Text(_roleLabel(k))),
              ],
              onChanged: (v) => setState(() => _role = v ?? _role),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('request-note'),
              controller: _note,
              maxLines: 3,
              decoration: InputDecoration(labelText: tr('Note')),
            ),
            if (_error != null)
              Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: InlineMessage(_error!, isError: true, key: const ValueKey('request-error'))),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
          FilledButton(
              key: const ValueKey('request-save'), onPressed: _busy ? null : _save, child: Text(tr('Save'))),
        ],
      );
}

class _ResolveDialog extends StatefulWidget {
  final Map<String, dynamic> request;
  const _ResolveDialog({required this.request});

  @override
  State<_ResolveDialog> createState() => _ResolveDialogState();
}

class _ResolveDialogState extends State<_ResolveDialog> {
  String _outcome = 'done';
  final _note = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.post('/privacy/requests/${widget.request['id']}/resolve',
          body: {'outcome': _outcome, 'outcomeNote': _note.text.trim()});
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(tr('Close this request')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            DropdownButtonFormField<String>(
              isExpanded: true,
              key: const ValueKey('resolve-outcome'),
              initialValue: _outcome,
              decoration: InputDecoration(labelText: tr('What was done')),
              items: [
                DropdownMenuItem(value: 'done', child: Text(tr('Done in full'))),
                DropdownMenuItem(value: 'partly_done', child: Text(tr('Done in part'))),
                DropdownMenuItem(value: 'refused', child: Text(tr('Not done'))),
              ],
              onChanged: (v) => setState(() => _outcome = v ?? _outcome),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('resolve-note'),
              controller: _note,
              maxLines: 3,
              decoration: InputDecoration(labelText: tr('What you told them'), helperText: tr('At least 3 letters')),
            ),
            if (_error != null)
              Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: InlineMessage(_error!, isError: true, key: const ValueKey('resolve-error'))),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
          FilledButton(
              key: const ValueKey('resolve-save'), onPressed: _busy ? null : _save, child: Text(tr('Close request'))),
        ],
      );
}

class PrivacyIncidentsTab extends StatefulWidget {
  const PrivacyIncidentsTab({super.key});

  @override
  State<PrivacyIncidentsTab> createState() => _PrivacyIncidentsTabState();
}

class _PrivacyIncidentsTabState extends State<PrivacyIncidentsTab> {
  List<Map<String, dynamic>>? _rows;
  String? _error, _note;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Ops.list('/privacy/breaches');
      if (mounted) {
        setState(() {
          _rows = r;
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _act(Future<dynamic> Function() call) async {
    setState(() => _note = null);
    try {
      await call();
      await _load();
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  Future<void> _new() async {
    final done = await showDialog<bool>(context: context, builder: (_) => const _NewIncidentDialog());
    if (done == true) _load();
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final rows = _rows;
    if (rows == null) return const LoadingIndicator();
    final theme = Theme.of(context);
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text(
          tr('If student data is lost, leaked or reached by someone who should not have it, log it the moment you '
              'know. The deadlines to tell CERT-In and the Data Protection Board start then.'),
          style: theme.textTheme.bodySmall),
      const SizedBox(height: 12),
      FilledButton.icon(
        key: const ValueKey('new-incident'),
        onPressed: _new,
        icon: const Icon(Icons.add),
        label: Text(tr('Log an incident')),
      ),
      if (_note != null)
        Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_note!, key: const ValueKey('incident-note'))),
      const SizedBox(height: 16),
      if (rows.isEmpty)
        EmptyState(
            icon: Icons.shield_outlined,
            title: tr('No incidents logged'),
            message: tr('Nothing has been recorded for this school.')),
      for (final b in rows) _incident(context, b),
    ]);
  }

  Widget _incident(BuildContext context, Map<String, dynamic> b) {
    final theme = Theme.of(context);
    final steps = (b['steps'] as List).cast<Map<String, dynamic>>();
    final closed = b['status'] == 'closed';
    return Card(
      key: ValueKey('incident-${b['id']}'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text(_breachKindLabel('${b['kind']}'), style: theme.textTheme.titleMedium)),
            ChipTag(label: privacyStatusLabel('${b['status']}')),
          ]),
          const SizedBox(height: 4),
          Text('${tr('Known since')} ${friendlyDate('${b['awareAt']}'.substring(0, 10))}',
              style: theme.textTheme.bodySmall),
          Text('${tr('CERT-In due')} ${friendlyDate('${b['certInDueAt']}'.substring(0, 10))} · '
              '${tr('Board due')} ${friendlyDate('${b['boardReportDueAt']}'.substring(0, 10))}',
              style: theme.textTheme.bodySmall),
          if ('${b['summary']}'.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 8), child: Text('${b['summary']}')),
          const SizedBox(height: 8),
          for (final s in steps)
            ListTile(
              key: ValueKey('step-${b['id']}-${s['step']}'),
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: Icon(s['doneAt'] != null || s['notNeeded'] == true
                  ? Icons.check_circle_outline
                  : Icons.radio_button_unchecked),
              title: Text(_stepLabel('${s['step']}')),
              subtitle: Text(s['notNeeded'] == true
                  ? '${tr('Not needed')}: ${s['reason']}'
                  : s['doneAt'] != null
                      ? '${tr('Done')} ${friendlyDate('${s['doneAt']}'.substring(0, 10))}'
                      : '${tr('Due')} ${friendlyDate('${s['dueAt'] ?? b['certInDueAt']}'.substring(0, 10))}'),
              trailing: closed || s['doneAt'] != null || s['notNeeded'] == true
                  ? null
                  : TextButton(
                      key: ValueKey('mark-${b['id']}-${s['step']}'),
                      onPressed: () => _act(() => Ops.post('/privacy/breaches/${b['id']}/steps',
                          body: {'step': s['step']})),
                      child: Text(tr('Mark done')),
                    ),
            ),
          if (!closed)
            Align(
              alignment: Alignment.centerRight,
              child: OutlinedButton(
                key: ValueKey('close-${b['id']}'),
                onPressed: () => _act(() => Ops.post('/privacy/breaches/${b['id']}/close')),
                child: Text(tr('Close incident')),
              ),
            ),
        ]),
      ),
    );
  }
}

class _NewIncidentDialog extends StatefulWidget {
  const _NewIncidentDialog();

  @override
  State<_NewIncidentDialog> createState() => _NewIncidentDialogState();
}

class _NewIncidentDialogState extends State<_NewIncidentDialog> {
  String _kind = 'data_breach';
  final _summary = TextEditingController(), _count = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _summary.dispose();
    _count.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final n = int.tryParse(_count.text.trim());
      await Ops.post('/privacy/breaches', body: {
        'kind': _kind,
        'summary': _summary.text.trim(),
        if (n != null) 'studentsAffected': n,
      });
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(tr('Log an incident')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            DropdownButtonFormField<String>(
              isExpanded: true,
              key: const ValueKey('incident-kind'),
              initialValue: _kind,
              decoration: InputDecoration(labelText: tr('What happened')),
              items: [
                for (final k in ['data_breach', 'data_leak', 'unauthorised_access', 'identity_theft', 'phishing', 'other'])
                  DropdownMenuItem(value: k, child: Text(_breachKindLabel(k))),
              ],
              onChanged: (v) => setState(() => _kind = v ?? _kind),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('incident-count'),
              controller: _count,
              keyboardType: TextInputType.number,
              decoration: InputDecoration(labelText: tr('Students affected, if known')),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('incident-summary'),
              controller: _summary,
              maxLines: 3,
              decoration: InputDecoration(labelText: tr('What you know so far')),
            ),
            if (_error != null)
              Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: InlineMessage(_error!, isError: true, key: const ValueKey('incident-error'))),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
          FilledButton(
              key: const ValueKey('incident-save'), onPressed: _busy ? null : _save, child: Text(tr('Save'))),
        ],
      );
}
