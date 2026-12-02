import 'package:flutter/material.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'notice.dart';
import 'ops_api.dart';
import 'strings.dart';

/// What students asked the tutor (TUT-1): a teacher's own sections, the principal's whole school.
/// "Needs a look" keeps the doubts the tutor would not answer and any that raised a safeguarding
/// concern, so a teacher sees first what only a teacher can fix.
class TutorDoubtsPage extends StatefulWidget {
  final bool flaggedOnly;
  const TutorDoubtsPage({super.key, this.flaggedOnly = false});

  @override
  State<TutorDoubtsPage> createState() => _TutorDoubtsPageState();
}

class _TutorDoubtsPageState extends State<TutorDoubtsPage> {
  List<Map<String, dynamic>>? _rows;
  String? _error;
  late bool _flagged = widget.flaggedOnly;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _rows = null);
    try {
      final rows = await Ops.list('/tutor/exchanges', query: {'flagged': _flagged});
      if (mounted) setState(() => _rows = rows);
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final rows = _rows;
    return Scaffold(
      appBar: AppBar(title: Text(tr('Student doubts'))),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 840),
          child: rows == null
              ? (_error != null ? ErrorDisplay(message: _error!) : const LoadingIndicator())
              : ListView(padding: const EdgeInsets.all(16), children: [
                  Wrap(spacing: 8, children: [
                    ChoiceChip(
                        key: const ValueKey('doubts-all'),
                        label: Text(tr('All doubts')),
                        selected: !_flagged,
                        onSelected: (_) {
                          _flagged = false;
                          _load();
                        }),
                    ChoiceChip(
                        key: const ValueKey('doubts-flagged'),
                        label: Text(tr('Needs a look')),
                        selected: _flagged,
                        onSelected: (_) {
                          _flagged = true;
                          _load();
                        }),
                  ]),
                  const SizedBox(height: 16),
                  if (rows.isEmpty)
                    EmptyState(
                      icon: Icons.forum_outlined,
                      title: tr('No doubts yet.'),
                      message: tr('When a student asks the tutor something, it shows here.'),
                    ),
                  for (final r in rows) ...[
                    if (r['outcome'] == 'declined_safety')
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Notice(
                            kind: NoticeKind.danger,
                            title: trf('{student} may need support', {'student': r['studentName']}),
                            lines: [tr('Please see them today. The tutor gave a caring reply and a helpline.')]),
                      ),
                    AppCard(
                      margin: const EdgeInsets.only(bottom: 12),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${r['studentName']} · ${r['sectionName']} · ${tr('${r['subject']}')}',
                            style: theme.textTheme.labelLarge),
                        const SizedBox(height: 4),
                        Text('${r['question']}'),
                        const SizedBox(height: 8),
                        Text(
                          r['outcome'] == 'answered'
                              ? '${r['answer']}'
                              : r['outcome'] == 'declined_ungrounded'
                                  ? tr('The tutor would not guess: this is not in the class material.')
                                  : tr('Safeguarding reply sent.'),
                          style: theme.textTheme.bodySmall,
                        ),
                      ]),
                    ),
                  ],
                ]),
        ),
      ),
    );
  }
}
