import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:qr/qr.dart';

import '../shared/widgets/common_widgets.dart';
import 'strings.dart';

/// What the QR on a student's slip opens: the sign-in page with the name and PIN filled in. They sit in
/// the part of the address after `#`, which the browser never sends to a server, and the sign-in page
/// replaces the address with a plain `/login` as soon as it has read them. Empty when the app has no web
/// address (a phone app), where the slip shows the name and PIN only.
String pinSlipLink(String login, String pin) {
  final base = Uri.base;
  if (!base.scheme.startsWith('http') || !base.hasAuthority) return '';
  return '${base.origin}/#/login?u=${Uri.encodeQueryComponent(login)}&p=${Uri.encodeQueryComponent(pin)}';
}

/// A QR code, drawn black on white so a phone camera reads it in either theme.
class QrView extends StatelessWidget {
  final String data;
  final double size;
  const QrView({super.key, required this.data, this.size = 160});

  @override
  Widget build(BuildContext context) {
    final image = QrImage(QrCode.fromData(data: data, errorCorrectLevel: QrErrorCorrectLevel.M));
    return Semantics(
      label: tr('QR code for signing in'),
      child: Container(
        width: size,
        height: size,
        color: Colors.white,
        padding: const EdgeInsets.all(8),
        child: CustomPaint(painter: _QrPainter(image)),
      ),
    );
  }
}

class _QrPainter extends CustomPainter {
  final QrImage image;
  _QrPainter(this.image);

  @override
  void paint(Canvas canvas, Size size) {
    final n = image.moduleCount;
    final cell = size.shortestSide / n;
    final paint = Paint()..color = Colors.black;
    for (var y = 0; y < n; y++) {
      for (var x = 0; x < n; x++) {
        if (image.isDark(y, x)) canvas.drawRect(Rect.fromLTWH(x * cell, y * cell, cell + 0.5, cell + 0.5), paint);
      }
    }
  }

  @override
  bool shouldRepaint(_QrPainter old) => old.image != image;
}

/// One student's sign-in slip: name, sign-in name, PIN and the QR. The PIN is shown once; the school hands
/// the slip out and, if it is lost, issues a new PIN.
class PinSlip extends StatelessWidget {
  final String name;
  final String login;
  final String pin;
  const PinSlip({super.key, required this.name, required this.login, required this.pin});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final link = pinSlipLink(login, pin);
    return AppCard(
      child: Wrap(spacing: 16, runSpacing: 12, crossAxisAlignment: WrapCrossAlignment.center, children: [
        if (link.isNotEmpty) QrView(data: link),
        ConstrainedBox(
          constraints: const BoxConstraints(minWidth: 200, maxWidth: 360),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, style: theme.textTheme.titleMedium),
            const SizedBox(height: 8),
            Text(tr('Sign-in name'), style: theme.textTheme.bodySmall),
            SelectableText(login, key: const ValueKey('slip-login')),
            const SizedBox(height: 8),
            Text('PIN', style: theme.textTheme.bodySmall),
            SelectableText(pin, key: const ValueKey('slip-pin'), style: theme.textTheme.headlineSmall?.copyWith(letterSpacing: 4)),
            const SizedBox(height: 8),
            OutlinedButton.icon(
                style: phoneTapTarget(context),
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: '$name\n$login\n$pin'));
                  if (context.mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr('Copied'))));
                },
                icon: const Icon(Icons.copy),
                label: Text(tr('Copy'))),
          ]),
        ),
      ]),
    );
  }
}

/// Every slip from an upload or a reset, in one dialog. The PINs are shown only now.
Future<void> showPinSlips(BuildContext context, List<Map> pins) {
  return showDialog<void>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(tr('Sign-in slips')),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('Give each student their slip. The PIN is shown only now; if it is lost, issue a new one from Student records.'),
                style: Theme.of(ctx).textTheme.bodySmall),
            const SizedBox(height: 12),
            for (final p in pins)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: PinSlip(name: '${p['name'] ?? ''}', login: '${p['email']}', pin: '${p['code']}'),
              ),
          ]),
        ),
      ),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: Text(tr('Close')))],
    ),
  );
}
