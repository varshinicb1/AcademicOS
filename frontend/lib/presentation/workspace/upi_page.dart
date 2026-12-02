import 'package:flutter/material.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'fees_page.dart' show formatRupees;
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

String upiStatusLabel(String s) => switch (s) {
      'created' => tr('Waiting for the parent'),
      'claimed' => tr('Parent says paid'),
      'confirmed' => tr('Confirmed'),
      'rejected' => tr('Not received'),
      'cancelled' => tr('Cancelled'),
      _ => s,
    };

/// Fees paid by UPI (UPI-1): the school's UPI address, and the payments parents say they made, for the
/// office to check against the bank statement. A payment is recorded only when the office confirms it;
/// AcademicOS does not see the bank.
class UpiPage extends StatelessWidget {
  const UpiPage({super.key});

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 2,
        child: Scaffold(
          appBar: destinationAppBar(
            context,
            title: Text(tr('UPI fees')),
            bottom: TabBar(tabs: [Tab(text: tr('Payments to check')), Tab(text: tr('UPI address'))]),
          ),
          body: const TabBarView(children: [UpiIntentsTab(), UpiSettingsTab()]),
        ),
      );
}

class UpiIntentsTab extends StatefulWidget {
  const UpiIntentsTab({super.key});

  @override
  State<UpiIntentsTab> createState() => _UpiIntentsTabState();
}

class _UpiIntentsTabState extends State<UpiIntentsTab> {
  List<Map<String, dynamic>>? _rows;
  String? _error, _note;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Ops.list('/fees/upi-intents');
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

  Future<void> _confirm(Map<String, dynamic> r) async {
    setState(() => _note = null);
    try {
      await Ops.post('/fees/upi-intents/${r['id']}/confirm', body: const {});
      await _load();
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  Future<void> _reject(Map<String, dynamic> r) async {
    final reason = TextEditingController();
    final go = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(tr('Payment not received')),
        content: TextField(
          key: const ValueKey('reject-reason'),
          controller: reason,
          decoration: InputDecoration(labelText: tr('What the parent should be told')),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(
              key: const ValueKey('reject-save'), onPressed: () => Navigator.pop(context, true), child: Text(tr('Save'))),
        ],
      ),
    );
    final text = reason.text.trim();
    if (go != true) return;
    setState(() => _note = null);
    try {
      await Ops.post('/fees/upi-intents/${r['id']}/reject', body: {'reason': text});
      await _load();
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final rows = _rows;
    if (rows == null) return const LoadingIndicator();
    final theme = Theme.of(context);
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text(
          tr('Check each payment against the bank statement by its UTR and the amount. Confirm only money you can see; '
              'confirming records the fee as paid.'),
          style: theme.textTheme.bodySmall),
      if (_note != null)
        Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_note!, key: const ValueKey('upi-note'))),
      const SizedBox(height: 16),
      if (rows.isEmpty)
        EmptyState(
            icon: Icons.qr_code_2_outlined,
            title: tr('No UPI payments yet'),
            message: tr('When a parent pays by UPI and tells the school, it appears here.')),
      for (final r in rows)
        Card(
          key: ValueKey('intent-${r['id']}'),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(child: Text('${r['studentName']}', style: theme.textTheme.titleMedium)),
                ChipTag(label: upiStatusLabel('${r['status']}')),
              ]),
              const SizedBox(height: 4),
              Text('${r['feeHeadName']} · ${formatRupees(r['amountPaise'] as int)}'),
              Text(
                [
                  '${tr('Reference')} ${r['reference']}',
                  if ('${r['utr']}'.isNotEmpty) trf('UTR {n}', {'n': r['utr']}),
                  friendlyDate('${r['createdAt']}'.substring(0, 10)),
                ].join(' · '),
                style: theme.textTheme.bodySmall,
              ),
              if ('${r['decisionNote']}'.isNotEmpty) Text('${r['decisionNote']}', style: theme.textTheme.bodySmall),
              if (r['status'] == 'claimed')
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Wrap(spacing: 12, runSpacing: 8, children: [
                    FilledButton(
                        key: ValueKey('confirm-${r['id']}'),
                        onPressed: () => _confirm(r),
                        child: Text(tr('I see it in the bank'))),
                    OutlinedButton(
                        key: ValueKey('reject-${r['id']}'),
                        onPressed: () => _reject(r),
                        child: Text(tr('Not received'))),
                  ]),
                ),
            ]),
          ),
        ),
    ]);
  }
}

class UpiSettingsTab extends StatefulWidget {
  const UpiSettingsTab({super.key});

  @override
  State<UpiSettingsTab> createState() => _UpiSettingsTabState();
}

class _UpiSettingsTabState extends State<UpiSettingsTab> {
  final _vpa = TextEditingController(), _payee = TextEditingController();
  Map<String, dynamic>? _data;
  String? _error, _note;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _vpa.dispose();
    _payee.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final d = await Ops.map('/fees/upi-settings');
      if (!mounted) return;
      setState(() {
        _data = d;
        _vpa.text = '${d['vpa']}';
        _payee.text = '${d['payeeName']}';
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _save({bool off = false}) async {
    setState(() {
      _busy = true;
      _note = null;
    });
    try {
      final d = await Ops.put('/fees/upi-settings',
          body: {'vpa': off ? '' : _vpa.text.trim(), 'payeeName': off ? '' : _payee.text.trim()});
      if (!mounted) return;
      setState(() {
        _data = Map<String, dynamic>.from(d as Map);
        if (off) {
          _vpa.clear();
          _payee.clear();
        }
        _note = off ? tr('UPI is off for this school.') : tr('Saved.');
      });
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) return ErrorDisplay(message: _error!, onRetry: _load);
    final d = _data;
    if (d == null) return const LoadingIndicator();
    final theme = Theme.of(context);
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text('${d['howItWorks']}', key: const ValueKey('how-it-works'), style: theme.textTheme.bodySmall),
      const SizedBox(height: 16),
      Text(d['enabled'] == true ? tr('UPI is on') : tr('UPI is off'), style: theme.textTheme.titleMedium),
      const SizedBox(height: 12),
      TextField(
        key: const ValueKey('upi-vpa'),
        controller: _vpa,
        decoration: InputDecoration(labelText: tr('School UPI address')),
      ),
      const SizedBox(height: 12),
      TextField(
        key: const ValueKey('upi-payee'),
        controller: _payee,
        decoration: InputDecoration(
            labelText: tr('Name the bank shows'), helperText: tr("The school's account name, as parents will see it")),
      ),
      const SizedBox(height: 16),
      Wrap(spacing: 12, runSpacing: 8, children: [
        FilledButton(key: const ValueKey('upi-save'), onPressed: _busy ? null : _save, child: Text(tr('Save'))),
        if (d['enabled'] == true)
          OutlinedButton(
              key: const ValueKey('upi-off'), onPressed: _busy ? null : () => _save(off: true), child: Text(tr('Switch UPI off'))),
      ]),
      if (_note != null) Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_note!, key: const ValueKey('upi-settings-note'))),
    ]);
  }
}
