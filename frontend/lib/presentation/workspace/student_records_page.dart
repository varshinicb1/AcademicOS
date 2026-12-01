import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'ops_api.dart';
import 'pin_slip.dart';
import 'strings.dart';

/// Student records (ONB-4): the office record beside each student's account, which a roster upload fills
/// in and the school corrects here: admission number, gender, birth date, parents, parent mobile, status
/// and the school bus. A student who signs in with a PIN (no email) can be given a new PIN here (ONB-3).
class StudentRecordsPage extends StatefulWidget {
  const StudentRecordsPage({super.key});

  @override
  State<StudentRecordsPage> createState() => _StudentRecordsPageState();
}

class _StudentRecordsPageState extends State<StudentRecordsPage> {
  List<Map<String, dynamic>>? _rows;
  String? _error;
  String _q = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = (await Ops.get('/admin/students/profiles') as List).cast<Map>();
      if (mounted) {
        setState(() {
          _rows = [for (final x in r) Map<String, dynamic>.from(x)];
          _error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  List<Map<String, dynamic>> get _shown {
    final q = _q.trim().toLowerCase();
    return [
      for (final r in _rows!)
        if (q.isEmpty ||
            '${r['name']} ${r['admissionNo']} ${r['parentPhone']} ${r['fatherName']} ${r['section']}'.toLowerCase().contains(q))
          r
    ];
  }

  Future<void> _edit(Map<String, dynamic> row) async {
    final changed = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _EditSheet(row: row),
    );
    if (changed == true) await _load();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Student records'))),
      body: _error != null
          ? Center(child: Padding(padding: const EdgeInsets.all(16), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))))
          : _rows == null
              ? const Center(child: CircularProgressIndicator())
              : ListView(padding: const EdgeInsets.all(16), children: [
                  Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 760),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                        TextField(
                          key: const ValueKey('records-search'),
                          decoration: InputDecoration(prefixIcon: const Icon(Icons.search), labelText: tr('Search by name, admission number or mobile')),
                          onChanged: (v) => setState(() => _q = v),
                        ),
                        const SizedBox(height: 12),
                        if (_rows!.isEmpty)
                          AppCard(
                            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              Text(tr('No student records yet.'), style: theme.textTheme.titleMedium),
                              const SizedBox(height: 4),
                              Text(tr('Upload your students on the setup page; their admission numbers, parents and mobiles are read from the same file.')),
                              const SizedBox(height: 8),
                              OutlinedButton(style: phoneTapTarget(context), onPressed: () => context.push('/school/onboarding'), child: Text(tr('Go to setup'))),
                            ]),
                          ),
                        for (final r in _shown)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: AppCard(
                              child: ListTile(
                                key: ValueKey('record-${r['studentId']}'),
                                contentPadding: EdgeInsets.zero,
                                title: Text('${r['name']}'.isEmpty ? '${r['admissionNo']}' : '${r['name']}'),
                                subtitle: Text([
                                  if ('${r['section']}'.isNotEmpty) '${r['section']}',
                                  if ('${r['admissionNo']}'.isNotEmpty) '${tr('Adm')} ${r['admissionNo']}',
                                  if ('${r['parentPhone']}'.isNotEmpty) '${r['parentPhone']}',
                                  if (r['transport'] == true) tr('Bus'),
                                ].join('  ·  ')),
                                trailing: r['status'] == 'active' ? const Icon(Icons.chevron_right) : Chip(label: Text(tr(_statusLabel('${r['status']}')))),
                                onTap: () => _edit(r),
                              ),
                            ),
                          ),
                      ]),
                    ),
                  ),
                ]),
    );
  }
}

String _statusLabel(String s) => const {
      'active': 'Studying',
      'left': 'Left',
      'transferred': 'Transferred',
      'passed_out': 'Passed out',
    }[s] ??
    s;

class _EditSheet extends StatefulWidget {
  final Map<String, dynamic> row;
  const _EditSheet({required this.row});

  @override
  State<_EditSheet> createState() => _EditSheetState();
}

class _EditSheetState extends State<_EditSheet> {
  late final _adm = TextEditingController(text: '${widget.row['admissionNo']}');
  late final _dob = TextEditingController(text: '${widget.row['dob']}');
  late final _father = TextEditingController(text: '${widget.row['fatherName']}');
  late final _mother = TextEditingController(text: '${widget.row['motherName']}');
  late final _phone = TextEditingController(text: '${widget.row['parentPhone']}');
  late String _gender = '${widget.row['gender']}';
  late String _status = '${widget.row['status']}';
  late bool _bus = widget.row['transport'] == true;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_adm, _dob, _father, _mother, _phone]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.put('/admin/students/${widget.row['studentId']}/profile', body: {
        'admissionNo': _adm.text.trim(),
        'gender': _gender,
        'dob': _dob.text.trim(),
        'fatherName': _father.text.trim(),
        'motherName': _mother.text.trim(),
        'parentPhone': _phone.text.trim(),
        'status': _status,
        'transport': _bus,
      });
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _newPin() async {
    final sure = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(tr('Issue a new PIN?')),
        content: Text(tr('The old PIN stops working and the student is signed out everywhere. The new PIN is shown once.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('confirm-pin'), onPressed: () => Navigator.pop(ctx, true), child: Text(tr('Issue a new PIN'))),
        ],
      ),
    );
    if (sure != true) return;
    setState(() => _error = null);
    try {
      final r = Map<String, dynamic>.from(await Ops.post('/admin/students/${widget.row['studentId']}/reset-pin', body: {}) as Map);
      if (!mounted) return;
      await showPinSlips(context, [
        {'name': widget.row['name'], 'email': r['login'], 'code': r['pin']}
      ]);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final pad = MediaQuery.of(context).viewInsets.bottom;
    return SafeArea(
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(16, 0, 16, 16 + pad),
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text('${widget.row['name']}', style: theme.textTheme.titleLarge),
              const SizedBox(height: 12),
              TextField(key: const ValueKey('f-adm'), controller: _adm, decoration: InputDecoration(labelText: tr('Admission number'))),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                key: const ValueKey('f-gender'),
                initialValue: _gender,
                decoration: InputDecoration(labelText: tr('Gender')),
                items: [
                  DropdownMenuItem(value: '', child: Text(tr('Not given'))),
                  DropdownMenuItem(value: 'male', child: Text(tr('Male'))),
                  DropdownMenuItem(value: 'female', child: Text(tr('Female'))),
                  DropdownMenuItem(value: 'other', child: Text(tr('Other'))),
                ],
                onChanged: (v) => setState(() => _gender = v ?? ''),
              ),
              const SizedBox(height: 12),
              TextField(key: const ValueKey('f-dob'), controller: _dob, decoration: InputDecoration(labelText: tr('Date of birth'), helperText: '2015-06-30')),
              const SizedBox(height: 12),
              TextField(key: const ValueKey('f-father'), controller: _father, decoration: InputDecoration(labelText: tr("Father's name"))),
              const SizedBox(height: 12),
              TextField(key: const ValueKey('f-mother'), controller: _mother, decoration: InputDecoration(labelText: tr("Mother's name"))),
              const SizedBox(height: 12),
              TextField(
                  key: const ValueKey('f-phone'),
                  controller: _phone,
                  keyboardType: TextInputType.phone,
                  decoration: InputDecoration(labelText: tr('Parent mobile'), helperText: tr('Parents sign in with a code sent to this number.'))),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                key: const ValueKey('f-status'),
                initialValue: _status,
                decoration: InputDecoration(labelText: tr('Status')),
                items: [
                  for (final s in const ['active', 'left', 'transferred', 'passed_out']) DropdownMenuItem(value: s, child: Text(tr(_statusLabel(s)))),
                ],
                onChanged: (v) => setState(() => _status = v ?? 'active'),
              ),
              SwitchListTile(
                  key: const ValueKey('f-bus'),
                  contentPadding: EdgeInsets.zero,
                  title: Text(tr('Uses the school bus')),
                  value: _bus,
                  onChanged: (v) => setState(() => _bus = v)),
              if ('${widget.row['login']}'.isNotEmpty) ...[
                const Divider(),
                Text(tr('This student signs in with a PIN, not an email.'), style: theme.textTheme.bodySmall),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                    key: const ValueKey('new-pin'),
                    style: phoneTapTarget(context),
                    onPressed: _newPin,
                    icon: const Icon(Icons.password),
                    label: Text(tr('Issue a new PIN'))),
              ],
              if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: theme.colorScheme.error))),
              const SizedBox(height: 16),
              FilledButton(key: const ValueKey('save-record'), style: phoneTapTarget(context), onPressed: _busy ? null : _save, child: Text(_busy ? tr('Saving') : tr('Save'))),
            ]),
          ),
        ),
      ),
    );
  }
}
