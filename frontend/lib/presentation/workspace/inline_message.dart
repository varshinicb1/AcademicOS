import 'package:flutter/material.dart';

/// A short message under a form: a failure (error colour, icon) or a confirmation (neutral). Screen readers
/// announce it when it appears, and the icon means the state is never carried by colour alone.
class InlineMessage extends StatelessWidget {
  final String text;
  final bool isError;
  const InlineMessage(this.text, {super.key, this.isError = false});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final colour = isError ? scheme.error : scheme.onSurfaceVariant;
    return Semantics(
      liveRegion: true,
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(isError ? Icons.error_outline : Icons.check_circle_outline, size: 18, color: colour),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: Theme.of(context).textTheme.bodyMedium?.copyWith(color: colour))),
      ]),
    );
  }
}
