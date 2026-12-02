import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';

import '../../core/download/pdf_saver.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'fee_tools_page.dart' show rupeesToPaise;
import 'fees_page.dart' show formatRupees;
import 'ops_api.dart';
import '../../core/theme/motion.dart';
import 'strings.dart';

String payStatusLabel(String s) => switch (s) {
      'draft' => tr('Draft'),
      'approved' => tr('Approved'),
      'paid' => tr('Paid'),
      'reversed' => tr('Cancelled'),
      _ => s,
    };

String _monthOf(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}';

String _monthName(String m) {
  const names = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
    'November', 'December'];
  final p = m.split('-');
  return '${tr(names[int.parse(p[1]) - 1])} ${p[0]}';
}

String _shift(String m, int by) {
  final p = m.split('-');
  return _monthOf(DateTime(int.parse(p[0]), int.parse(p[1]) + by));
}

const _payMethods = ['bank', 'cash', 'cheque', 'upi', 'other'];

String _payMethodLabel(String m) => switch (m) {
      'bank' => tr('Bank transfer'),
      'cash' => tr('Cash'),
      'cheque' => tr('Cheque'),
      'upi' => 'UPI',
      _ => tr('Other'),
    };

/// Staff pay (PAY-1), for the principal and for a teacher given the payroll grant: who is on the
/// payroll, each month's pay prepared, approved by someone other than its preparer, paid, and, if
/// wrong, cancelled with a reason that stays on the record.
class PayrollPage extends StatelessWidget {
  const PayrollPage({super.key});

  @override
  Widget build(BuildContext context) => DefaultTabController(
        length: 2,
        child: Scaffold(
          appBar: destinationAppBar(
            context,
            title: Text(tr('Payroll')),
            bottom: TabBar(tabs: [Tab(text: tr('Monthly pay')), Tab(text: tr('Staff'))]),
          ),
          body: const TabBarView(children: [PayMonthTab(), StaffTab()]),
        ),
      );
}

class PayMonthTab extends StatefulWidget {
  const PayMonthTab({super.key});

  @override
  State<PayMonthTab> createState() => _PayMonthTabState();
}

class _PayMonthTabState extends State<PayMonthTab> {
  String _month = _monthOf(DateTime.now());
  List<Map<String, dynamic>>? _rows, _staff;
  Map<String, dynamic>? _summary;
  String? _error, _note;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final month = _month;
    try {
      final rows = await Ops.list('/payroll/months', query: {'month': month});
      final staff = await Ops.list('/payroll/staff');
      final summary = await Ops.map('/payroll/summary', query: {'month': month});
      if (!mounted || month != _month) return;
      setState(() {
        _rows = rows;
        _staff = staff;
        _summary = summary;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  void _go(int by) {
    setState(() {
      _month = _shift(_month, by);
      _rows = null;
      _note = null;
    });
    _load();
  }

  Future<void> _act(String path, {Map<String, dynamic>? body}) async {
    setState(() {
      _busy = true;
      _note = null;
    });
    try {
      await Ops.post(path, body: body ?? const {});
      await _load();
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _dialog(Widget d) async {
    final done = await showDialog<bool>(context: context, builder: (_) => d);
    if (done == true && mounted) _load();
  }

  Future<void> _copy() async {
    setState(() {
      _busy = true;
      _note = null;
    });
    try {
      final r = await Ops.post('/payroll/months/copy', body: {'fromMonth': _shift(_month, -1), 'toMonth': _month});
      await _load();
      if (mounted) {
        setState(() => _note = trf('{n} drafted from last month, {k} left as they were.',
            {'n': (r as Map)['created'], 'k': r['skipped']}));
      }
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _export() async {
    try {
      final bytes = await Ops.bytes('/payroll/months/export', query: {'month': _month});
      await GetIt.I<PdfSaver>().save(bytes, 'payroll-$_month.csv');
    } catch (e) {
      if (mounted) setState(() => _note = serverErrorMessage(e));
    }
  }

  Widget _menu(Map<String, dynamic> r) {
    final id = '${r['id']}';
    final status = '${r['status']}';
    return PopupMenuButton<String>(
      key: ValueKey('pay-menu-${r['staffCode']}'),
      tooltip: tr('Actions'),
      enabled: !_busy,
      onSelected: (v) {
        switch (v) {
          case 'edit':
            _dialog(PayRowDialog(month: _month, existing: r));
          case 'approve':
            _act('/payroll/months/$id/approve');
          case 'reopen':
            _act('/payroll/months/$id/reopen');
          case 'pay':
            _dialog(PayDialog(row: r));
          case 'reverse':
            _dialog(PayReasonDialog(row: r));
          case 'history':
            showDialog<void>(context: context, builder: (_) => PayHistoryDialog(row: r));
        }
      },
      itemBuilder: (_) => [
        if (status == 'draft') PopupMenuItem(value: 'edit', child: Text(tr('Edit the draft'))),
        if (status == 'draft') PopupMenuItem(value: 'approve', child: Text(tr('Approve'))),
        if (status == 'approved') PopupMenuItem(value: 'pay', child: Text(tr('Mark as paid'))),
        if (status == 'approved') PopupMenuItem(value: 'reopen', child: Text(tr('Send back to draft'))),
        if (status == 'paid') PopupMenuItem(value: 'reverse', child: Text(tr('Cancel this payment'))),
        PopupMenuItem(value: 'history', child: Text(tr('History'))),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (_error != null) {
      return ErrorDisplay(message: _error!, onRetry: () {
        setState(() => _error = null);
        _load();
      });
    }
    final rows = _rows, s = _summary;
    if (rows == null || s == null) return const LoadingIndicator();
    final withRow = {for (final r in rows) '${r['staffId']}'};
    final without = [for (final x in _staff ?? const []) if (x['status'] == 'active' && !withRow.contains('${x['id']}')) x];
    Widget figure(String label, int paise) => Padding(
          padding: const EdgeInsets.only(right: 24, bottom: 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            Text(label, style: theme.textTheme.bodySmall),
            Text(formatRupees(paise), style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600)),
          ]),
        );
    return ListView(key: const ValueKey('payroll-month'), padding: const EdgeInsets.all(16), children: [
      Row(children: [
        IconButton(key: const ValueKey('month-prev'), tooltip: tr('Earlier month'), onPressed: () => _go(-1), icon: const Icon(Icons.chevron_left)),
        Expanded(child: Text(_monthName(_month), textAlign: TextAlign.center, style: theme.textTheme.titleMedium)),
        IconButton(key: const ValueKey('month-next'), tooltip: tr('Later month'), onPressed: () => _go(1), icon: const Icon(Icons.chevron_right)),
      ]),
      const SizedBox(height: 8),
      Wrap(children: [
        figure(tr('This month costs'), s['totalNetPaise'] as int),
        figure(tr('Paid'), s['paidPaise'] as int),
        figure(tr('Still to pay'), s['unpaidPaise'] as int),
      ]),
      Text(trf('{n} of {m} staff have pay prepared.', {'n': s['staffWithPay'], 'm': s['activeStaff']}),
          style: theme.textTheme.bodySmall),
      const SizedBox(height: 12),
      Wrap(spacing: 12, runSpacing: 8, children: [
        FilledButton.tonalIcon(
          key: const ValueKey('copy-last-month'),
          onPressed: _busy ? null : _copy,
          icon: const Icon(Icons.content_copy_outlined),
          label: Text(tr('Copy last month')),
        ),
        OutlinedButton.icon(
          key: const ValueKey('export-month'),
          onPressed: rows.isEmpty ? null : _export,
          icon: const Icon(Icons.download_outlined),
          label: const Text('CSV'),
        ),
      ]),
      if (_note != null)
        Padding(padding: const EdgeInsets.only(top: 12), child: Text(_note!, key: const ValueKey('pay-note'))),
      const SizedBox(height: 8),
      if (rows.isEmpty && without.isEmpty)
        EmptyState(
            icon: Icons.payments_outlined,
            title: tr('No staff yet'),
            message: tr('Add your staff on the Staff tab, then prepare their pay here.')),
      for (final r in rows)
        ListTile(
          key: ValueKey('pay-${r['staffCode']}'),
          contentPadding: EdgeInsets.zero,
          title: Text('${r['staffName']}'),
          subtitle: Text([
            '${r['staffCode']}',
            if ('${r['department']}'.isNotEmpty) '${r['department']}',
            if (r['paidOn'] != null) '${tr('Paid')} ${friendlyDate('${r['paidOn']}')}',
          ].join(' · ')),
          trailing: Row(mainAxisSize: MainAxisSize.min, children: [
            Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
              Text(formatRupees(r['netPaise'] as int), style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600)),
              ChipTag(label: payStatusLabel('${r['status']}')),
            ]),
            _menu(r),
          ]),
        ),
      if (without.isNotEmpty) ...[
        SectionHeader(title: tr('No pay prepared yet')),
        for (final x in without)
          ListTile(
            key: ValueKey('nopay-${x['staffCode']}'),
            contentPadding: EdgeInsets.zero,
            title: Text('${x['name']}'),
            subtitle: Text('${x['staffCode']}'),
            trailing: TextButton(
              onPressed: () => _dialog(PayRowDialog(month: _month, staff: x)),
              child: Text(tr('Prepare pay')),
            ),
          ),
      ],
    ]);
  }
}

/// Basic pay, allowances and deductions for one person and month. The net is worked out by the
/// server, never typed.
class PayRowDialog extends StatefulWidget {
  final String month;
  final Map? staff;
  final Map<String, dynamic>? existing;
  const PayRowDialog({super.key, required this.month, this.staff, this.existing});

  @override
  State<PayRowDialog> createState() => _PayRowDialogState();
}

class _PayRowDialogState extends State<PayRowDialog> {
  late final _basic = TextEditingController(text: _init('basicPaise')),
      _allow = TextEditingController(text: _init('allowancesPaise')),
      _deduct = TextEditingController(text: _init('deductionsPaise')),
      _note = TextEditingController(text: '${widget.existing?['note'] ?? ''}');
  String? _error;
  bool _saving = false;

  String _init(String k) {
    final v = widget.existing?[k];
    return v is int && v > 0 ? '${v ~/ 100}' : '';
  }

  @override
  void dispose() {
    _basic.dispose();
    _allow.dispose();
    _deduct.dispose();
    _note.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final b = rupeesToPaise(_basic.text), a = rupeesToPaise(_allow.text), d = rupeesToPaise(_deduct.text);
    if (b == null || a == null || d == null || b <= 0) {
      setState(() => _error = tr('Enter the basic pay, and rupees as numbers.'));
      return;
    }
    if (d > b + a) {
      setState(() => _error = tr('The deductions are more than the pay.'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final body = {'basicPaise': b, 'allowancesPaise': a, 'deductionsPaise': d, 'note': _note.text.trim()};
    try {
      if (widget.existing != null) {
        await Ops.patch('/payroll/months/${widget.existing!['id']}', body: body);
      } else {
        await Ops.post('/payroll/months', body: {...body, 'staffId': widget.staff!['id'], 'month': widget.month});
      }
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final who = widget.existing?['staffName'] ?? widget.staff?['name'];
    Widget money(String key, TextEditingController c, String label) => Padding(
          padding: const EdgeInsets.only(top: 8),
          child: TextField(
            key: ValueKey(key),
            controller: c,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: label, prefixText: 'Rs '),
          ),
        );
    return AlertDialog(
      title: Text('$who · ${_monthName(widget.month)}'),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            money('pay-basic', _basic, tr('Basic pay')),
            money('pay-allowances', _allow, tr('Allowances')),
            money('pay-deductions', _deduct, tr('Deductions')),
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: TextField(
                  key: const ValueKey('pay-note-field'),
                  controller: _note,
                  maxLength: 200,
                  decoration: InputDecoration(labelText: tr('Note (optional)'))),
            ),
            if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(tr('Cancel'))),
        FilledButton(key: const ValueKey('save-pay'), onPressed: _saving ? null : _save, child: Text(tr('Save'))),
      ],
    );
  }
}

/// Records that the month's pay went out: the date, how, and a reference to find it by.
class PayDialog extends StatefulWidget {
  final Map<String, dynamic> row;
  const PayDialog({super.key, required this.row});

  @override
  State<PayDialog> createState() => _PayDialogState();
}

class _PayDialogState extends State<PayDialog> {
  DateTime _date = DateTime.now();
  String _method = 'bank';
  final _ref = TextEditingController();
  String? _error;
  bool _saving = false;

  @override
  void dispose() {
    _ref.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await Ops.post('/payroll/months/${widget.row['id']}/pay',
          body: {'paidOn': isoDate(_date), 'method': _method, 'reference': _ref.text.trim()});
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text('${tr('Mark as paid')}: ${widget.row['staffName']}'),
        content: SizedBox(
          width: 420,
          child: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(formatRupees(widget.row['netPaise'] as int), style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                key: const ValueKey('pay-date'),
                onPressed: () async {
                  final now = DateTime.now();
                  final d = await showDatePicker(
                      context: context, initialDate: _date, firstDate: DateTime(now.year - 1), lastDate: now);
                  if (d != null) setState(() => _date = d);
                },
                icon: const Icon(Icons.event_outlined),
                label: Text(friendlyDate(isoDate(_date))),
              ),
              DropdownButtonFormField<String>(
                key: const ValueKey('pay-method'),
                initialValue: _method,
                decoration: InputDecoration(labelText: tr('How it was paid')),
                items: [for (final m in _payMethods) DropdownMenuItem(value: m, child: Text(_payMethodLabel(m)))],
                onChanged: (v) => setState(() => _method = v ?? 'bank'),
              ),
              TextField(
                  key: const ValueKey('pay-reference'),
                  controller: _ref,
                  maxLength: 80,
                  decoration: InputDecoration(labelText: tr('Reference (bank transaction, cheque number)'))),
              if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ]),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(tr('Cancel'))),
          FilledButton(key: const ValueKey('save-paid'), onPressed: _saving ? null : _save, child: Text(tr('Mark as paid'))),
        ],
      );
}

/// Cancelling a paid month needs a reason, which stays on the record with who gave it.
class PayReasonDialog extends StatefulWidget {
  final Map<String, dynamic> row;
  const PayReasonDialog({super.key, required this.row});

  @override
  State<PayReasonDialog> createState() => _PayReasonDialogState();
}

class _PayReasonDialogState extends State<PayReasonDialog> {
  final _reason = TextEditingController();
  String? _error;
  bool _saving = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_reason.text.trim().isEmpty) {
      setState(() => _error = tr('Say why this payment is cancelled.'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await Ops.post('/payroll/months/${widget.row['id']}/reverse', body: {'reason': _reason.text.trim()});
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text('${tr('Cancel this payment')}: ${widget.row['staffName']}'),
        content: SizedBox(
          width: 420,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('The month stays on the record, marked cancelled. A new row can be prepared for it afterwards.')),
            const SizedBox(height: 12),
            TextField(
                key: const ValueKey('pay-reverse-reason'),
                controller: _reason,
                maxLength: 200,
                decoration: InputDecoration(labelText: tr('Reason'))),
            if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(tr('Keep it'))),
          FilledButton(key: const ValueKey('save-reverse-pay'), onPressed: _saving ? null : _save, child: Text(tr('Cancel this payment'))),
        ],
      );
}

/// Everything that happened to one month's pay: who prepared, approved, paid or cancelled it.
class PayHistoryDialog extends StatelessWidget {
  final Map<String, dynamic> row;
  const PayHistoryDialog({super.key, required this.row});

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text('${tr('History')}: ${row['staffName']}'),
        content: SizedBox(
          width: 420,
          child: FutureBuilder<List<Map<String, dynamic>>>(
            future: Ops.list('/payroll/months/${row['id']}/events'),
            builder: (context, snap) {
              if (snap.connectionState != ConnectionState.done) return const SizedBox(height: 80, child: LoadingIndicator());
              if (snap.hasError) return Text(serverErrorMessage(snap.error!));
              final ev = snap.data!;
              return ListView(shrinkWrap: true, children: [
                for (final e in ev)
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    title: Text(_eventLabel('${e['action']}')),
                    subtitle: Text('${e['at']}'.split('T').first),
                  ),
              ]);
            },
          ),
        ),
        actions: [TextButton(onPressed: () => Navigator.of(context).pop(), child: Text(tr('Close')))],
      );

  static String _eventLabel(String a) => switch (a) {
        'prepared' || 'created' => tr('Prepared'),
        'edited' => tr('Edited'),
        'approved' => tr('Approved'),
        'reopened' || 'draft' => tr('Sent back to draft'),
        'paid' => tr('Paid'),
        'reversed' => tr('Cancelled'),
        _ => a,
      };
}

class StaffTab extends StatefulWidget {
  const StaffTab({super.key});

  @override
  State<StaffTab> createState() => _StaffTabState();
}

class _StaffTabState extends State<StaffTab> {
  List<Map<String, dynamic>>? _staff;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final s = await Ops.list('/payroll/staff');
      if (mounted) setState(() => _staff = s);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _add() async {
    final done = await showDialog<bool>(context: context, builder: (_) => const StaffDialog());
    if (done == true && mounted) _load();
  }

  Future<void> _setStatus(Map<String, dynamic> s, String status) async {
    try {
      await Ops.patch('/payroll/staff/${s['id']}', body: {'status': status});
      if (mounted) _load();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) {
      return ErrorDisplay(message: _error!, onRetry: () {
        setState(() => _error = null);
        _load();
      });
    }
    final staff = _staff;
    if (staff == null) return const LoadingIndicator();
    return ListView(key: const ValueKey('payroll-staff'), padding: const EdgeInsets.all(16), children: [
      Align(
        alignment: Alignment.centerLeft,
        child: FilledButton.icon(
          key: const ValueKey('add-staff'),
          onPressed: _add,
          icon: const Icon(Icons.person_add_alt_1_outlined),
          label: Text(tr('Add a staff member')),
        ),
      ),
      const SizedBox(height: 8),
      Text(tr('To add many at once, upload the staff list in Set up your school.'), style: Theme.of(context).textTheme.bodySmall),
      if (staff.isEmpty)
        EmptyState(icon: Icons.badge_outlined, title: tr('No staff yet'), message: tr('Add the first member of staff.')),
      for (final s in staff)
        ListTile(
          key: ValueKey('staff-${s['staffCode']}'),
          contentPadding: EdgeInsets.zero,
          title: Text('${s['name']}'),
          subtitle: Text([
            '${s['staffCode']}',
            if ('${s['designation']}'.isNotEmpty) '${s['designation']}',
            if ('${s['department']}'.isNotEmpty) '${s['department']}',
          ].join(' · ')),
          trailing: s['status'] == 'active'
              ? TextButton(onPressed: () => _setStatus(s, 'left'), child: Text(tr('Mark as left')))
              : Row(mainAxisSize: MainAxisSize.min, children: [
                  ChipTag(label: tr('Left')),
                  TextButton(onPressed: () => _setStatus(s, 'active'), child: Text(tr('Rejoined'))),
                ]),
        ),
    ]);
  }
}

class StaffDialog extends StatefulWidget {
  const StaffDialog({super.key});

  @override
  State<StaffDialog> createState() => _StaffDialogState();
}

class _StaffDialogState extends State<StaffDialog> {
  final _code = TextEditingController(),
      _name = TextEditingController(),
      _dept = TextEditingController(),
      _desig = TextEditingController(),
      _phone = TextEditingController();
  String? _error;
  bool _saving = false;

  @override
  void dispose() {
    for (final c in [_code, _name, _dept, _desig, _phone]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    if (_code.text.trim().isEmpty || _name.text.trim().isEmpty) {
      setState(() => _error = tr('Give the staff id and the name.'));
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await Ops.post('/payroll/staff', body: {
        'staffCode': _code.text.trim(), 'name': _name.text.trim(), 'department': _dept.text.trim(),
        'designation': _desig.text.trim(), 'phone': _phone.text.trim(),
      });
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    Widget field(String key, TextEditingController c, String label, {TextInputType? type}) => Padding(
          padding: const EdgeInsets.only(top: 8),
          child: TextField(key: ValueKey(key), controller: c, keyboardType: type, decoration: InputDecoration(labelText: label)),
        );
    return AlertDialog(
      title: Text(tr('Add a staff member')),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            field('staff-code', _code, tr('Staff id')),
            field('staff-name', _name, tr('Name')),
            field('staff-dept', _dept, tr('Department')),
            field('staff-desig', _desig, tr('Designation')),
            field('staff-phone', _phone, tr('Phone'), type: TextInputType.phone),
            if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ]),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(tr('Cancel'))),
        FilledButton(key: const ValueKey('save-staff'), onPressed: _saving ? null : _save, child: Text(tr('Save'))),
      ],
    );
  }
}

/// A staff member's own paid months. Drafts and approved months are not shown, and nobody else's
/// pay is reachable from here: the server returns only the signed-in person's own.
class MyPayslipsPage extends StatelessWidget {
  const MyPayslipsPage({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: destinationAppBar(context, title: Text(tr('My payslips'))),
        body: FutureBuilder<List<Map<String, dynamic>>>(
          future: Ops.list('/my-payslips'),
          builder: (context, snap) {
            if (snap.connectionState != ConnectionState.done) return const LoadingIndicator();
            if (snap.hasError) return ErrorDisplay(message: serverErrorMessage(snap.error!));
            final rows = snap.data!;
            if (rows.isEmpty) {
              return EmptyState(
                  icon: Icons.payments_outlined,
                  title: tr('No payslips yet'),
                  message: tr('Your pay appears here once the school has paid a month.'));
            }
            return ListView(key: const ValueKey('my-payslips'), padding: const EdgeInsets.all(16), children: [
              for (final (i, r) in rows.indexed)
                FadeSlideIn(index: i, child: AppCard(
                  margin: const EdgeInsets.only(bottom: 12),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(_monthName('${r['month']}'), style: Theme.of(context).textTheme.titleSmall),
                    const SizedBox(height: 8),
                    Text('${tr('Basic pay')}: ${formatRupees(r['basicPaise'] as int)}', style: Motion.figures),
                    Text('${tr('Allowances')}: ${formatRupees(r['allowancesPaise'] as int)}', style: Motion.figures),
                    Text('${tr('Deductions')}: ${formatRupees(r['deductionsPaise'] as int)}', style: Motion.figures),
                    const SizedBox(height: 4),
                    Text('${tr('Net pay')}: ${formatRupees(r['netPaise'] as int)}',
                        style: Theme.of(context).textTheme.titleMedium?.merge(Motion.figures).copyWith(fontWeight: FontWeight.w600)),
                    if (r['paidOn'] != null)
                      Text('${tr('Paid')} ${friendlyDate('${r['paidOn']}')}', style: Theme.of(context).textTheme.bodySmall),
                  ]),
                )),
            ]);
          },
        ),
      );
}
