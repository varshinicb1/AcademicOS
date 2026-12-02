import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'fee_tools_page.dart' show rupeesToPaise;
import 'fees_page.dart' show formatRupees;
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';
import 'upi_page.dart' show upiStatusLabel;

/// A parent pays a fee by UPI (UPI-1, FAM-1): the card appears only where the school has switched UPI on.
/// The parent pays from their own UPI app, then reports the bank's UTR; the school's office confirms it
/// against the bank statement. Nothing here moves money or knows it arrived.
class UpiPayCard extends StatefulWidget {
  final String studentId;
  /// The statement's fee rows (each with `head` and `balancePaise`), to choose what to pay.
  final List<Map> rows;
  /// Called when a payment starts or is reported, so the statement can reload.
  final VoidCallback onChanged;
  const UpiPayCard({super.key, required this.studentId, required this.rows, required this.onChanged});

  @override
  State<UpiPayCard> createState() => _UpiPayCardState();
}

class _UpiPayCardState extends State<UpiPayCard> {
  Map<String, dynamic>? _data;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await Ops.map('/children/${widget.studentId}/fees/upi');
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

  Future<void> _pay({Map<String, dynamic>? resume}) async {
    final done = await showDialog<bool>(
      context: context,
      builder: (_) => _UpiPayDialog(studentId: widget.studentId, rows: widget.rows, resume: resume),
    );
    if (done == true) {
      await _load();
      widget.onChanged();
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) return Padding(padding: const EdgeInsets.only(top: 8), child: InlineMessage(_error!, isError: true));
    final d = _data;
    if (d == null || d['enabled'] != true) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final owing = [for (final r in widget.rows) if ((r['balancePaise'] as int) > 0) r];
    final intents = (d['intents'] as List).cast<Map<String, dynamic>>();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SizedBox(height: 12),
      Align(
        alignment: Alignment.centerLeft,
        child: FilledButton.icon(
          key: const ValueKey('pay-upi'),
          onPressed: owing.isEmpty ? null : () => _pay(),
          icon: const Icon(Icons.qr_code_2_outlined),
          label: Text(tr('Pay by UPI')),
        ),
      ),
      if (intents.isNotEmpty) ...[
        SectionHeader(title: tr('UPI payments')),
        for (final i in intents)
          ListTile(
            key: ValueKey('upi-${i['id']}'),
            contentPadding: EdgeInsets.zero,
            title: Text('${i['feeHeadName']} · ${formatRupees(i['amountPaise'] as int)}'),
            subtitle: Text([
              '${tr('Reference')} ${i['reference']}',
              if ('${i['decisionNote']}'.isNotEmpty) '${i['decisionNote']}',
            ].join(' · '), style: theme.textTheme.bodySmall),
            trailing: i['upiLink'] != null
                ? TextButton(
                    key: ValueKey('resume-${i['id']}'), onPressed: () => _pay(resume: i), child: Text(tr('Continue')))
                : ChipTag(label: upiStatusLabel('${i['status']}')),
          ),
      ],
    ]);
  }
}

class _UpiPayDialog extends StatefulWidget {
  final String studentId;
  final List<Map> rows;
  final Map<String, dynamic>? resume;
  const _UpiPayDialog({required this.studentId, required this.rows, this.resume});

  @override
  State<_UpiPayDialog> createState() => _UpiPayDialogState();
}

class _UpiPayDialogState extends State<_UpiPayDialog> {
  final _amount = TextEditingController(), _utr = TextEditingController();
  String? _head, _error;
  Map<String, dynamic>? _intent;
  bool _busy = false;
  bool _started = false;

  @override
  void initState() {
    super.initState();
    _intent = widget.resume;
    _started = widget.resume != null;
    final owing = [for (final r in widget.rows) if ((r['balancePaise'] as int) > 0) r];
    if (owing.isNotEmpty) {
      _head = '${(owing.first['head'] as Map)['id']}';
      _amount.text = _rupees(owing.first['balancePaise'] as int);
    }
  }

  static String _rupees(int paise) => paise % 100 == 0 ? '${paise ~/ 100}' : (paise / 100).toStringAsFixed(2);

  Future<void> _start() async {
    final paise = rupeesToPaise(_amount.text);
    if (_head == null || paise == null || paise <= 0) {
      setState(() => _error = tr('Enter the amount to pay, in rupees.'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final d = await Ops.post('/children/${widget.studentId}/fees/upi-intents',
          body: {'feeHeadId': _head, 'amountPaise': paise});
      if (mounted) {
        setState(() {
          _intent = Map<String, dynamic>.from(d as Map);
          _started = true;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _openApp() async {
    final link = _intent?['upiLink'] as String?;
    if (link == null) return;
    try {
      final ok = await launchUrl(Uri.parse(link), mode: LaunchMode.externalApplication);
      if (!ok && mounted) {
        setState(() => _error = tr('No UPI app opened. Copy the address and pay from your UPI app instead.'));
      }
    } catch (e) {
      if (mounted) setState(() => _error = '${tr('No UPI app opened. Copy the address and pay from your UPI app instead.')} ${serverErrorMessage(e)}');
    }
  }

  Future<void> _paid() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Ops.post('/children/${widget.studentId}/fees/upi-intents/${_intent!['id']}/paid',
          body: {'utr': _utr.text.trim()});
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final owing = [for (final r in widget.rows) if ((r['balancePaise'] as int) > 0) r];
    final intent = _intent;
    return AlertDialog(
      title: Text(tr('Pay by UPI')),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          if (!_started) ...[
            DropdownButtonFormField<String>(
              isExpanded: true,
              key: const ValueKey('upi-fee'),
              initialValue: _head,
              decoration: InputDecoration(labelText: tr('Which fee')),
              items: [
                for (final r in owing)
                  DropdownMenuItem(
                      value: '${(r['head'] as Map)['id']}',
                      child: Text('${(r['head'] as Map)['name']} · ${formatRupees(r['balancePaise'] as int)}')),
              ],
              onChanged: (v) {
                setState(() => _head = v);
                final row = owing.where((r) => '${(r['head'] as Map)['id']}' == v);
                if (row.isNotEmpty) _amount.text = _rupees(row.first['balancePaise'] as int);
              },
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('upi-amount'),
              controller: _amount,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(labelText: tr('Amount in rupees'), prefixText: '${tr('Rs')} '),
            ),
          ] else if (intent != null) ...[
            Text('${formatRupees(intent['amountPaise'] as int)} · ${intent['feeHeadName']}', style: theme.textTheme.titleMedium),
            const SizedBox(height: 8),
            Text('${tr('Pay to')}: ${intent['payeeName'] ?? ''}', key: const ValueKey('upi-payee-name')),
            Text('${tr('UPI address')}: ${intent['vpa'] ?? ''}', key: const ValueKey('upi-vpa-shown')),
            Text('${tr('Reference')}: ${intent['reference']}'),
            const SizedBox(height: 12),
            Wrap(spacing: 12, runSpacing: 8, children: [
              FilledButton(key: const ValueKey('open-upi-app'), onPressed: _openApp, child: Text(tr('Open my UPI app'))),
              OutlinedButton(
                key: const ValueKey('copy-upi'),
                onPressed: () async {
                  final messenger = ScaffoldMessenger.of(context);
                  await Clipboard.setData(ClipboardData(text: '${intent['vpa'] ?? ''}'));
                  messenger.showSnackBar(SnackBar(content: Text(tr('Address copied.'))));
                },
                child: Text(tr('Copy the address')),
              ),
            ]),
            const SizedBox(height: 16),
            Text(tr('After you pay, type the bank\'s UPI reference (UTR) from your payment app. The school checks it before the fee shows as paid.'),
                style: theme.textTheme.bodySmall),
            const SizedBox(height: 8),
            TextField(
              key: const ValueKey('upi-utr'),
              controller: _utr,
              keyboardType: TextInputType.number,
              decoration: InputDecoration(labelText: tr('UPI reference (UTR)')),
            ),
          ],
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_error!, isError: true, key: const ValueKey('upi-pay-error'))),
        ]),
      ),
      actions: [
        TextButton(
            onPressed: () => Navigator.pop(context, _started), child: Text(_started ? tr('Close') : tr('Cancel'))),
        if (!_started)
          FilledButton(key: const ValueKey('upi-start'), onPressed: _busy ? null : _start, child: Text(tr('Continue')))
        else
          FilledButton(key: const ValueKey('upi-paid'), onPressed: _busy ? null : _paid, child: Text(tr('I have paid'))),
      ],
    );
  }
}
