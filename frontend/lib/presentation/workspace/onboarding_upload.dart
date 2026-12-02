import 'dart:convert';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:get_it/get_it.dart';

import '../../core/download/pdf_saver.dart';
import '../../core/theme/app_theme.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'ops_api.dart';
import 'pin_slip.dart';
import 'strings.dart';

const onboardingBase = '/admin/onboarding';

/// What one upload kind is (GET /admin/onboarding/kinds): a spreadsheet of rows, or a document or image.
class UploadKind {
  final String key, title, help, kind;
  final List<String> accepts, needs;
  final List<String> columns;
  UploadKind(Map<String, dynamic> j)
      : key = j['key'] as String,
        title = j['title'] as String,
        help = j['help'] as String,
        kind = j['kind'] as String,
        accepts = List<String>.from(j['accepts'] as List),
        needs = List<String>.from(j['needs'] as List),
        columns = List<String>.from(j['columns'] as List);

  bool get isSheet => kind == 'sheet';
}

/// One thing a school can upload, from "get the template" to "it is in": the file is checked and kept
/// when chosen, planned row by row (nothing written), and applied when the principal says so, all of it
/// or only the rows that are fine. A file can be sent again, fixed, after a refusal; rows already done
/// are not done twice. Everything it says comes from the server, so a new kind needs no new screen.
class UploadPanel extends StatefulWidget {
  final UploadKind kind;
  final Map<String, dynamic>? latest;        // the newest upload of this kind from the overview, if any
  final VoidCallback onChanged;              // something in the school's data changed: reload the checklist

  const UploadPanel({super.key, required this.kind, required this.latest, required this.onChanged});

  @override
  State<UploadPanel> createState() => _UploadPanelState();
}

class _UploadPanelState extends State<UploadPanel> {
  Map<String, dynamic>? _preview;            // PreviewOut
  Map<String, dynamic>? _result;             // ApplyOut
  String? _error;
  String? _working;                          // what is happening now, in words
  String _filter = 'fix';

  @override
  void initState() {
    super.initState();
    final l = widget.latest;
    if (l != null && widget.kind.isSheet && l['filePresent'] == true) _reopen(l['id'] as String);
  }

  Future<void> _guard(String working, Future<void> Function() body) async {
    setState(() {
      _working = working;
      _error = null;
    });
    try {
      await body();
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _working = null);
    }
  }

  Future<void> _reopen(String id) => _guard(tr('Reading your file'), () async {
        final p = Map<String, dynamic>.from(await Ops.post('$onboardingBase/uploads/$id/preview', body: {}) as Map);
        if (mounted) setState(() => _preview = p);
      });

  Future<void> _choose() async {
    final k = widget.kind;
    final exts = [for (final a in k.accepts) if (a == 'jpeg') ...['jpg', 'jpeg'] else a];
    final picked = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: exts);
    if (picked == null || picked.files.isEmpty) return;
    final f = picked.files.single;
    await _guard(tr('Checking your file'), () async {
      final bytes = await f.readAsBytes();
      final r = Map<String, dynamic>.from(await Ops.post('$onboardingBase/uploads',
          body: {'kind': k.key, 'filename': f.name, 'contentBase64': base64Encode(bytes)}) as Map);
      if (!mounted) return;
      setState(() {
        _preview = r;
        _result = null;
        _filter = (r['counts'] as Map?)?['error'] != null && (r['counts']['error'] as int) > 0 ? 'fix' : 'all';
      });
      widget.onChanged();
    });
  }

  Future<void> _apply(String mode) {
    final id = (_preview!['upload'] as Map)['id'] as String;
    return _guard(tr('Adding to your school'), () async {
      final r = Map<String, dynamic>.from(
          await Ops.post('$onboardingBase/uploads/$id/apply', body: {'mode': mode}) as Map);
      if (!mounted) return;
      setState(() {
        _result = r;
        _preview = null;
      });
      widget.onChanged();
    });
  }

  Future<void> _save(String path, String name, {Map<String, dynamic>? query}) async {
    try {
      final bytes = await Ops.bytes(path, query: query);
      await GetIt.I<PdfSaver>().save(bytes, name);
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
    }
  }

  Future<void> _remove() {
    final id = ((_preview?['upload'] ?? widget.latest) as Map)['id'] as String;
    return _guard(tr('Removing the file'), () async {
      await Ops.delete('$onboardingBase/uploads/$id');
      if (!mounted) return;
      setState(() {
        _preview = null;
        _result = null;
      });
      widget.onChanged();
    });
  }

  Future<void> _copyInvites(List<Map> invites) async {
    final b = StringBuffer('name,sign_in_or_email,code_or_pin,kind\n');
    for (final i in invites) {
      b.writeln('${_csv(i['name'])},${_csv(i['email'])},${i['code']},${i['kind'] ?? 'invite'}');
    }
    await Clipboard.setData(ClipboardData(text: b.toString()));
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr('Invite list copied'))));
  }

  static String _csv(Object? v) {
    final s = '$v';
    final safe = s.isNotEmpty && '=+-@'.contains(s[0]) ? "'$s" : s;
    return safe.contains(RegExp(r'[",\n]')) ? '"${safe.replaceAll('"', '""')}"' : safe;
  }

  @override
  Widget build(BuildContext context) {
    final k = widget.kind;
    final theme = Theme.of(context);
    return AppCard(
      key: ValueKey('upload-${k.key}'),
      margin: const EdgeInsets.only(bottom: 16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(tr(k.title), style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600)),
        const SizedBox(height: 4),
        Text(tr(k.help), style: theme.textTheme.bodySmall),
        if (k.needs.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text('${tr('Do these first')}: ${k.needs.map(tr).join(', ')}', style: theme.textTheme.bodySmall),
        ],
        const SizedBox(height: 12),
        Wrap(spacing: 8, runSpacing: 8, children: [
          FilledButton.icon(
              key: ValueKey('choose-${k.key}'),
              style: phoneTapTarget(context),
              onPressed: _working == null ? _choose : null,
              icon: const Icon(Icons.upload_file),
              label: Text(k.isSheet ? tr('Choose a file') : tr('Choose a file to keep'))),
          if (k.isSheet) ...[
            OutlinedButton.icon(
                style: phoneTapTarget(context),
                onPressed: () => _save('$onboardingBase/templates/${k.key}', '${k.key}-template.xlsx',
                    query: {'format': 'xlsx'}),
                icon: const Icon(Icons.grid_on_outlined),
                label: Text(tr('Excel template'))),
            TextButton.icon(
                style: phoneTapTarget(context),
                onPressed: () => _save('$onboardingBase/templates/${k.key}', '${k.key}-template.csv',
                    query: {'format': 'csv'}),
                icon: const Icon(Icons.description_outlined),
                label: Text(tr('CSV template'))),
          ],
        ]),
        if (_working != null) ...[
          const SizedBox(height: 12),
          Row(children: [
            const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
            const SizedBox(width: 8),
            Flexible(child: Text('${_working!}...', key: const ValueKey('upload-working'))),
          ]),
        ],
        if (_error != null) ...[
          const SizedBox(height: 12),
          Semantics(
              liveRegion: true,
              child: Text(_error!, key: const ValueKey('upload-error'), style: TextStyle(color: theme.colorScheme.error))),
        ],
        if (_preview != null) _previewView(context, _preview!),
        if (_result != null) _resultView(context, _result!),
        if (_preview == null && _result == null && widget.latest != null) _lastView(context, widget.latest!),
      ]),
    );
  }

  Widget _lastView(BuildContext context, Map<String, dynamic> u) {
    final stored = u['status'] == 'stored';
    final applied = u['status'] == 'applied';
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: ListTile(
        key: ValueKey('last-${widget.kind.key}'),
        contentPadding: EdgeInsets.zero,
        leading: Icon(stored || applied ? Icons.check_circle : Icons.pending_outlined,
            color: stored || applied ? AppColors.success : null),
        title: Text('${u['filename']}'),
        subtitle: Text(_statusWords(u)),
        trailing: Wrap(children: [
          if (u['filePresent'] == true && widget.kind.isSheet)
            TextButton(onPressed: () => _reopen(u['id'] as String), child: Text(tr('Review'))),
          if (stored && !widget.kind.isSheet && widget.kind.key != 'logo')
            IconButton(
                tooltip: tr('Download'),
                icon: const Icon(Icons.download_outlined),
                onPressed: () => _save('$onboardingBase/uploads/${u['id']}/file', '${u['filename']}')),
          IconButton(tooltip: tr('Remove'), icon: const Icon(Icons.delete_outline), onPressed: _working == null ? _remove : null),
        ]),
      ),
    );
  }

  String _statusWords(Map u) {
    final scanned = u['scanned'] == 'clamav' ? tr('Virus scanned') : tr('Checked for unsafe content');
    final c = Map<String, dynamic>.from(u['counts'] as Map? ?? const {});
    return switch (u['status']) {
      'stored' => '${tr('Kept')}. $scanned.',
      'applied' => trf('Added: {n} rows in all.', {'n': u['appliedTotal']}),
      'partly_applied' => trf('{n} added, {e} still to fix.', {'n': u['appliedTotal'], 'e': c['error'] ?? 0}),
      'has_errors' => trf('{e} rows need fixing before they can be added.', {'e': c['error'] ?? 0}),
      'ready' => trf('{n} rows ready to add.', {'n': c['ok'] ?? 0}),
      'nothing_new' => tr('Everything in this file is already in your school.'),
      'expired' => tr('This file waited too long and was deleted. Choose it again.'),
      _ => '${u['status']}',
    };
  }

  Widget _previewView(BuildContext context, Map<String, dynamic> p) {
    final theme = Theme.of(context);
    final up = Map<String, dynamic>.from(p['upload'] as Map);
    if (!widget.kind.isSheet) return _lastView(context, up);
    final counts = Map<String, dynamic>.from(p['counts'] as Map);
    final problems = List<String>.from(p['problems'] as List);
    final notes = [...List<String>.from(p['renamed'] as List), ...List<String>.from(p['ignored'] as List),
      ...List<String>.from(p['notes'] as List)];
    final rows = [for (final r in (p['rows'] as List).cast<Map>()) Map<String, dynamic>.from(r)];
    final shown = rows.where((r) => switch (_filter) {
          'fix' => r['status'] == 'error',
          'add' => r['status'] == 'ok',
          'have' => r['status'] == 'skip',
          _ => true,
        }).toList();
    final ok = counts['ok'] ?? 0, skip = counts['skip'] ?? 0, err = counts['error'] ?? 0;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, key: const ValueKey('upload-preview'), children: [
      const Divider(height: 32),
      Text('${up['filename']}', style: theme.textTheme.titleSmall),
      if (up['duplicate'] == true)
        Padding(
          padding: const EdgeInsets.only(top: 4),
          child: Text(tr('You sent this exact file before; this is where it stands now.'), style: theme.textTheme.bodySmall),
        ),
      const SizedBox(height: 8),
      for (final m in problems)
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Icon(Icons.error_outline, size: 20, color: theme.colorScheme.error),
            const SizedBox(width: 8),
            Expanded(child: Text(m, key: const ValueKey('upload-problem'))),
          ]),
        ),
      if (problems.isEmpty)
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final (key, label, icon, color) in [
            ('add', trf('{n} to add', {'n': ok}), Icons.add_circle_outline, AppColors.success),
            ('have', trf('{n} already there', {'n': skip}), Icons.check_circle_outline, theme.disabledColor),
            ('fix', trf('{n} to fix', {'n': err}), Icons.error_outline, theme.colorScheme.error),
          ])
            ChoiceChip(
              key: ValueKey('filter-$key'),
              avatar: Icon(icon, size: 18, color: color),
              label: Text(label),
              showCheckmark: false,
              selected: _filter == key,
              onSelected: (_) => setState(() => _filter = key),
            ),
          ChoiceChip(
              key: const ValueKey('filter-all'),
              label: Text(tr('All')),
              showCheckmark: false,
              selected: _filter == 'all',
              onSelected: (_) => setState(() => _filter = 'all')),
        ]),
      if (notes.isNotEmpty)
        ExpansionTile(
          key: const ValueKey('upload-notes'),
          tilePadding: EdgeInsets.zero,
          title: Text(tr('How we read your file')),
          children: [for (final n in notes) Align(alignment: Alignment.centerLeft, child: Padding(
              padding: const EdgeInsets.only(bottom: 4), child: Text(n, style: theme.textTheme.bodySmall)))],
        ),
      const SizedBox(height: 8),
      for (final r in shown.take(60))
        ListTile(
          dense: true,
          contentPadding: EdgeInsets.zero,
          leading: Icon(
              switch (r['status']) { 'ok' => Icons.add_circle_outline, 'skip' => Icons.check_circle_outline, _ => Icons.error_outline },
              color: switch (r['status']) { 'ok' => AppColors.success, 'skip' => theme.disabledColor, _ => theme.colorScheme.error }),
          title: Text(r['message'] as String),
          subtitle: Text(trf('Row {n}: {cells}', {'n': r['row'], 'cells': (r['cells'] as Map).values.where((v) => '$v'.isNotEmpty).join(' | ')}),
              maxLines: 2, overflow: TextOverflow.ellipsis),
        ),
      if (shown.length > 60 || p['truncated'] == true)
        Padding(padding: const EdgeInsets.only(top: 4), child: Text(
            tr('Only the first rows are shown. The whole file is checked.'), style: theme.textTheme.bodySmall)),
      const SizedBox(height: 12),
      Wrap(spacing: 8, runSpacing: 8, children: [
        if (p['canApply'] == true)
          FilledButton(
              key: const ValueKey('apply-all'),
              style: phoneTapTarget(context),
              onPressed: _working == null ? () => _apply('all_or_nothing') : null,
              child: Text(trf('Add {n} rows', {'n': ok}))),
        if (p['canApplyValidRows'] == true) ...[
          FilledButton(
              key: const ValueKey('apply-valid'),
              style: phoneTapTarget(context),
              onPressed: _working == null ? () => _apply('valid_rows') : null,
              child: Text(trf('Add the {n} rows that are fine', {'n': ok}))),
          OutlinedButton.icon(
              key: const ValueKey('download-fixes'),
              style: phoneTapTarget(context),
              onPressed: () => _save('$onboardingBase/uploads/${up['id']}/errors.csv', '${widget.kind.key}-rows-to-fix.csv'),
              icon: const Icon(Icons.download_outlined),
              label: Text(tr('Download the rows to fix'))),
        ],
        TextButton(style: phoneTapTarget(context), onPressed: _working == null ? _remove : null, child: Text(tr('Remove this file'))),
      ]),
      if (p['canApplyValidRows'] == true)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(tr('Fix the rows in the file you download, then choose it again. Rows already added are not added twice.'),
              style: theme.textTheme.bodySmall),
        ),
    ]);
  }

  Widget _resultView(BuildContext context, Map<String, dynamic> r) {
    final theme = Theme.of(context);
    final failed = (r['failed'] as List).cast<Map>();
    final invites = (r['invites'] as List).cast<Map>();
    final left = r['leftWithErrors'] as int;
    final finished = r['finished'] == true;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, key: const ValueKey('upload-result'), children: [
      const Divider(height: 32),
      Row(children: [
        Icon(finished ? Icons.check_circle : Icons.info_outline, color: finished ? AppColors.success : AppColors.warning),
        const SizedBox(width: 8),
        Expanded(child: Text(
            finished
                ? trf('Done: {n} rows added.', {'n': r['applied']})
                : trf('{n} rows added. Some still need you.', {'n': r['applied']}),
            style: theme.textTheme.titleSmall)),
      ]),
      if (left > 0)
        Padding(padding: const EdgeInsets.only(top: 8), child: Text(
            trf('{n} rows have a problem. Choose the file again to see them and download the rows to fix.', {'n': left}))),
      for (final f in failed)
        Padding(padding: const EdgeInsets.only(top: 4), child: Text(trf('Row {n}: {message}', {'n': f['row'], 'message': f['message']}),
            style: TextStyle(color: theme.colorScheme.error))),
      if (invites.isNotEmpty) ...[
        const SizedBox(height: 12),
        Text(invites.any((i) => i['kind'] == 'pin')
            ? trf('{n} logins and invites were made. A PIN login works at once; an invite waits until the person accepts.', {'n': invites.length})
            : trf('{n} invites were made. Nobody has an account until they accept.', {'n': invites.length})),
        const SizedBox(height: 4),
        Text(tr('Send each person their code yourself, by phone or in person. The codes are shown only now.'),
            style: theme.textTheme.bodySmall),
        const SizedBox(height: 8),
        OutlinedButton.icon(
            key: const ValueKey('copy-invites'),
            style: phoneTapTarget(context),
            onPressed: () => _copyInvites(invites),
            icon: const Icon(Icons.copy),
            label: Text(tr('Copy the invite list'))),
        if (invites.any((i) => i['kind'] == 'pin'))
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: FilledButton.icon(
                key: const ValueKey('show-pin-slips'),
                style: phoneTapTarget(context),
                onPressed: () => showPinSlips(context, [for (final i in invites) if (i['kind'] == 'pin') i]),
                icon: const Icon(Icons.qr_code_2),
                label: Text(tr('Show sign-in slips'))),
          ),
      ],
    ]);
  }
}
