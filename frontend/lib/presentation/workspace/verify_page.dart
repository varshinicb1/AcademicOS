import 'package:flutter/material.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'ops_api.dart';
import 'inline_message.dart';
import 'strings.dart';

/// Checks a certificate's printed code (DOC-1). Open to anyone, signed in or not: the answer names the
/// school, the kind, the number, the date and a short name, and says whether the school has withdrawn it.
/// It confirms the school issued a document with that code; it does not show what is on the document.
class VerifyPage extends StatefulWidget {
  final String? code;
  const VerifyPage({super.key, this.code});

  @override
  State<VerifyPage> createState() => _VerifyPageState();
}

class _VerifyPageState extends State<VerifyPage> {
  late final TextEditingController _code = TextEditingController(text: widget.code ?? '');
  Map<String, dynamic>? _result;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    if ((widget.code ?? '').isNotEmpty) _check();
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    final code = _code.text.trim();
    if (code.isEmpty) {
      setState(() => _error = tr('Type the code printed on the certificate.'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _result = null;
    });
    try {
      final d = await Ops.map('/verify/${Uri.encodeComponent(code)}');
      if (mounted) setState(() => _result = d);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final r = _result;
    return Scaffold(
      appBar: AppBar(title: Text(tr('Check a certificate'))),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 560),
          child: ListView(padding: const EdgeInsets.all(16), children: [
            Text(tr('Type the code printed under the QR code on a certificate to see whether the school issued it.'),
                style: theme.textTheme.bodyMedium),
            const SizedBox(height: 16),
            TextField(
              key: const ValueKey('verify-code'),
              controller: _code,
              autofocus: (widget.code ?? '').isEmpty,
              textInputAction: TextInputAction.search,
              textCapitalization: TextCapitalization.characters,
              onSubmitted: (_) => _check(),
              decoration: InputDecoration(labelText: tr('Certificate code')),
            ),
            const SizedBox(height: 12),
            FilledButton(key: const ValueKey('verify-go'), onPressed: _busy ? null : _check, child: Text(tr('Check'))),
            if (_error != null)
              Padding(padding: const EdgeInsets.only(top: 12), child: InlineMessage(_error!, isError: true, key: const ValueKey('verify-error'))),
            if (_busy) const Padding(padding: EdgeInsets.all(24), child: LoadingIndicator()),
            if (r != null) ...[
              const SizedBox(height: 24),
              _answer(theme, r),
              const SizedBox(height: 12),
              Text('${r['note']}', key: const ValueKey('verify-note'), style: theme.textTheme.bodySmall),
            ],
          ]),
        ),
      ),
    );
  }

  Widget _answer(ThemeData theme, Map<String, dynamic> r) {
    final status = '${r['status']}';
    if (status == 'unknown') {
      return Card(
        key: const ValueKey('verify-unknown'),
        child: ListTile(
          leading: const Icon(Icons.help_outline),
          title: Text(tr('No certificate has this code')),
          subtitle: Text(tr('Check the code against the paper. If it matches, ask the school.')),
        ),
      );
    }
    final revoked = status == 'revoked';
    return Card(
      key: ValueKey(revoked ? 'verify-revoked' : 'verify-valid'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(revoked ? Icons.block_outlined : Icons.verified_outlined,
                color: revoked ? theme.colorScheme.error : theme.colorScheme.primary),
            const SizedBox(width: 8),
            Expanded(
                child: Text(revoked ? tr('The school has withdrawn this certificate') : tr('Issued by the school'),
                    style: theme.textTheme.titleMedium)),
          ]),
          const SizedBox(height: 12),
          Text('${r['school']}'),
          Text('${r['title']} · ${r['number']}'),
          Text('${tr('Student')}: ${r['student']}'),
          Text('${tr('Issued on')} ${r['issuedOn']}'),
          if (revoked) Text('${tr('Withdrawn on')} ${r['revokedOn']}'),
        ]),
      ),
    );
  }
}
