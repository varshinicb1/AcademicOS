import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../core/session/current_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'grade_label.dart';
import 'ops_api.dart';
import 'pin_slip.dart';
import 'strings.dart';
import 'syllabus_shared.dart' show newOpId;

const _statuses = ['new', 'contacted', 'visited', 'applied', 'admitted', 'declined', 'lost'];

String _statusLabel(String s) => switch (s) {
      'new' => tr('New'),
      'contacted' => tr('Contacted'),
      'visited' => tr('Visited'),
      'applied' => tr('Applied'),
      'admitted' => tr('Admitted'),
      'declined' => tr('Declined'),
      _ => tr('Lost'),
    };

/// Admission enquiries (ADM-1): the families who asked about a seat, their status, and who to call today.
/// The principal records an enquiry, moves it along and deletes it (the family's details, erased). Nothing is
/// sent to the family from here.
class AdmissionsPage extends StatefulWidget {
  const AdmissionsPage({super.key});

  @override
  State<AdmissionsPage> createState() => _AdmissionsPageState();
}

class _AdmissionsPageState extends State<AdmissionsPage> {
  Map<String, dynamic>? _data;
  String? _error, _actionError, _filter;
  List<Map<String, dynamic>> _sections = const [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final d = Map<String, dynamic>.from(await Ops.get('/admissions/enquiries') as Map);
      final years = await Ops.list('/curriculum/academic-years', query: {'school_id': CurrentSession.schoolId});
      years.sort((a, b) => (a['startDate'] as String).compareTo(b['startDate'] as String));
      final sections = years.isEmpty ? <Map<String, dynamic>>[] : await Ops.list('/curriculum/academic-years/${years.last['id']}/sections');
      if (mounted) setState(() { _data = d; _sections = sections; });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _run(Future<dynamic> Function() action) async {
    setState(() => _actionError = null);
    try {
      await action();
      await _load();
    } catch (e) {
      if (mounted) setState(() => _actionError = serverErrorMessage(e));
    }
  }

  Future<void> _add() async {
    final body = await showDialog<Map<String, dynamic>>(context: context, builder: (_) => const _EnquiryDialog());
    if (body == null) return;
    await _run(() => Ops.post('/admissions/enquiries', body: {'opId': newOpId(), ...body}));
  }

  /// Admit the child: a class and an admission number, then the sign-in slip, shown once.
  Future<void> _admit(Map e) async {
    final pick = await showDialog<Map<String, String>>(context: context, builder: (_) => _AdmitDialog(sections: _sections));
    if (pick == null) return;
    setState(() => _actionError = null);
    try {
      final r = Map<String, dynamic>.from(await Ops.post('/admissions/enquiries/${e['id']}/admit',
          body: {'sectionId': pick['sectionId'], 'admissionNo': pick['admissionNo']}) as Map);
      await _load();
      if (!mounted) return;
      await showPinSlips(context, [{'name': r['name'], 'email': r['login'], 'code': r['pin']}]);
    } catch (err) {
      if (mounted) setState(() => _actionError = serverErrorMessage(err));
    }
  }

  Future<void> _remove(Map e) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: Text(tr('Delete this enquiry?')),
        content: Text(tr('The family\'s details are erased now and cannot be brought back.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: Text(tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(d, true), child: Text(tr('Delete'))),
        ],
      ),
    );
    if (ok == true) await _run(() => Ops.delete('/admissions/enquiries/${e['id']}'));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final d = _data;
    final rows = d == null
        ? const <Map>[]
        : (d['enquiries'] as List).cast<Map>().where((e) => _filter == null || e['status'] == _filter).toList();
    return Scaffold(
      appBar: AppBar(title: Text(tr('Admission enquiries'))),
      floatingActionButton: d == null
          ? null
          : FloatingActionButton.extended(
              key: const ValueKey('enquiry-add'),
              onPressed: _add,
              icon: const Icon(Icons.person_add_alt_outlined),
              label: Text(tr('New enquiry')),
            ),
      body: _error != null
          ? ErrorDisplay(message: _error!, onRetry: _load)
          : d == null
              ? const LoadingIndicator()
              : ListView(padding: const EdgeInsets.fromLTRB(16, 16, 16, 96), children: [
                  if ((d['followUpsDue'] as int) > 0)
                    AppCard(
                      key: const ValueKey('follow-ups-due'),
                      child: Text(trf('{n} follow-ups are due today or overdue.', {'n': d['followUpsDue']}),
                          style: theme.textTheme.titleSmall),
                    ),
                  const Gap(8),
                  Wrap(spacing: 8, runSpacing: 8, children: [
                    ChoiceChip(label: Text(tr('All')), selected: _filter == null, onSelected: (_) => setState(() => _filter = null)),
                    for (final s in _statuses)
                      ChoiceChip(
                        key: ValueKey('filter-$s'),
                        label: Text('${_statusLabel(s)} ${(d['counts'] as Map)[s] ?? 0}'),
                        selected: _filter == s,
                        onSelected: (_) => setState(() => _filter = s),
                      ),
                  ]),
                  if (_actionError != null) ...[
                    const Gap(8),
                    Text(_actionError!, style: TextStyle(color: theme.colorScheme.error)),
                  ],
                  const Gap(12),
                  if (rows.isEmpty) EmptyNote(tr('No enquiries here yet.'), icon: Icons.how_to_reg_outlined),
                  for (final e in rows)
                    AppCard(
                      margin: const EdgeInsets.only(bottom: 10),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Expanded(child: Text('${e['childName']}, ${gradeLabel(e['gradeSought'] as int)}',
                              style: theme.textTheme.titleSmall)),
                          IconButton(
                            key: ValueKey('enquiry-delete-${e['id']}'),
                            tooltip: tr('Delete'),
                            onPressed: () => _remove(e),
                            icon: const Icon(Icons.delete_outline),
                          ),
                        ]),
                        if ((e['parentName'] as String).isNotEmpty || (e['parentPhone'] as String).isNotEmpty)
                          Text('${e['parentName']} ${e['parentPhone']}'.trim()),
                        if ((e['nextFollowUp'] as String).isNotEmpty)
                          Text(trf('Follow up {date}', {'date': friendlyDate(e['nextFollowUp'] as String)}),
                              style: theme.textTheme.bodySmall),
                        if ((e['note'] as String).isNotEmpty) Text(e['note'] as String, style: theme.textTheme.bodySmall),
                        const Gap(8),
                        if (e['status'] != 'admitted')
                          Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: OutlinedButton.icon(
                              key: ValueKey('enquiry-admit-${e['id']}'),
                              onPressed: () => _admit(e),
                              icon: const Icon(Icons.how_to_reg_outlined),
                              label: Text(tr('Admit as a student')),
                            ),
                          ),
                        DropdownButtonFormField<String>(
                          key: ValueKey('enquiry-status-${e['id']}'),
                          initialValue: e['status'] as String,
                          decoration: InputDecoration(labelText: tr('Status'), border: const OutlineInputBorder()),
                          items: [for (final s in _statuses) DropdownMenuItem(value: s, child: Text(_statusLabel(s)))],
                          onChanged: (v) {
                            if (v != null && v != e['status']) {
                              _run(() => Ops.patch('/admissions/enquiries/${e['id']}', body: {'status': v}));
                            }
                          },
                        ),
                      ]),
                    ),
                ]),
    );
  }
}

class _EnquiryDialog extends StatefulWidget {
  const _EnquiryDialog();

  @override
  State<_EnquiryDialog> createState() => _EnquiryDialogState();
}

class _EnquiryDialogState extends State<_EnquiryDialog> {
  final _child = TextEditingController();
  final _parent = TextEditingController();
  final _phone = TextEditingController();
  final _note = TextEditingController();
  final _follow = TextEditingController();
  int _grade = 1;
  String? _error;

  @override
  void dispose() {
    _child.dispose();
    _parent.dispose();
    _phone.dispose();
    _note.dispose();
    _follow.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('New enquiry')),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(key: const ValueKey('enq-child'), controller: _child, maxLength: 80,
              decoration: InputDecoration(labelText: tr('Child\'s name'))),
          DropdownButtonFormField<int>(
            key: const ValueKey('enq-grade'),
            initialValue: _grade,
            decoration: InputDecoration(labelText: tr('Class sought')),
            items: [for (var g = -2; g <= 12; g++) DropdownMenuItem(value: g, child: Text(gradeLabel(g)))],
            onChanged: (v) => setState(() => _grade = v ?? 1),
          ),
          TextField(controller: _parent, maxLength: 80, decoration: InputDecoration(labelText: tr('Parent\'s name'))),
          TextField(key: const ValueKey('enq-phone'), controller: _phone, keyboardType: TextInputType.phone, maxLength: 20,
              decoration: InputDecoration(labelText: tr('Parent\'s mobile'))),
          TextField(controller: _follow, maxLength: 10,
              decoration: InputDecoration(labelText: tr('Follow up on (2026-12-20)'))),
          TextField(controller: _note, maxLines: 2, maxLength: 500, decoration: InputDecoration(labelText: tr('Note'))),
          if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
        FilledButton(
          key: const ValueKey('enq-save'),
          onPressed: () {
            if (_child.text.trim().isEmpty) {
              setState(() => _error = tr('Write the child\'s name first.'));
              return;
            }
            Navigator.pop(context, {
              'childName': _child.text.trim(),
              'gradeSought': _grade,
              'parentName': _parent.text.trim(),
              'parentPhone': _phone.text.trim(),
              'nextFollowUp': _follow.text.trim(),
              'note': _note.text.trim(),
            });
          },
          child: Text(tr('Save')),
        ),
      ],
    );
  }
}

class _AdmitDialog extends StatefulWidget {
  final List<Map<String, dynamic>> sections;
  const _AdmitDialog({required this.sections});

  @override
  State<_AdmitDialog> createState() => _AdmitDialogState();
}

class _AdmitDialogState extends State<_AdmitDialog> {
  final _adm = TextEditingController();
  String? _section;
  String? _error;

  @override
  void dispose() {
    _adm.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('Admit as a student')),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          DropdownButtonFormField<String>(
            key: const ValueKey('admit-class'),
            initialValue: _section,
            decoration: InputDecoration(labelText: tr('Class')),
            items: [
              for (final s in widget.sections)
                DropdownMenuItem(value: s['id'] as String, child: Text(sectionLabel(s['gradeNumber'] as int, '${s['name']}'))),
            ],
            onChanged: (v) => setState(() => _section = v),
          ),
          TextField(key: const ValueKey('admit-number'), controller: _adm, maxLength: 40,
              decoration: InputDecoration(labelText: tr('Admission number'))),
          if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
        FilledButton(
          key: const ValueKey('admit-go'),
          onPressed: () {
            if (_section == null || _adm.text.trim().isEmpty) {
              setState(() => _error = tr('Choose a class and write the admission number.'));
              return;
            }
            Navigator.pop(context, {'sectionId': _section!, 'admissionNo': _adm.text.trim()});
          },
          child: Text(tr('Admit')),
        ),
      ],
    );
  }
}
