import 'package:flutter/material.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'ops_api.dart';
import 'strings.dart';

/// NET-1: what the linked schools used in the last few weeks, as counts only.
/// A school with too few active students shows no figures of its own (they
/// could point at a child) but is still in the total. Teacher time saved is an
/// estimate and says so, with the assumptions behind it.
class OwnerUsageCard extends StatefulWidget {
  const OwnerUsageCard({super.key});

  @override
  State<OwnerUsageCard> createState() => _OwnerUsageCardState();
}

class _OwnerUsageCardState extends State<OwnerUsageCard> {
  int _days = 30;
  late Future<Map<String, dynamic>> _future = _load();

  Future<Map<String, dynamic>> _load() => Ops.map('/owner/usage', query: {'days': _days});

  void _setDays(int d) => setState(() {
        _days = d;
        _future = _load();
      });

  static String _n(Object? v) => v == null ? '–' : '$v';

  Widget _metric(BuildContext context, String label, Object? value) {
    final theme = Theme.of(context);
    return SizedBox(
      width: 160,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(_n(value), style: theme.textTheme.titleLarge),
        Text(label, style: theme.textTheme.bodySmall),
      ]),
    );
  }

  Widget _figures(BuildContext context, Map<String, dynamic> f) {
    return Wrap(spacing: 16, runSpacing: 12, children: [
      _metric(context, tr('active students'), '${f['activeStudents']} of ${f['students']}'),
      _metric(context, tr('practice questions answered'), f['questionsAnswered']),
      _metric(context, tr('practice sets done'), f['practiceSetsDone']),
      _metric(context, tr('homework submitted'), f['homeworkSubmitted']),
      _metric(context, tr('photo answers read by AI'), f['aiReadSubmissions']),
      _metric(context, tr('doubts asked'), f['doubtsAsked']),
      _metric(context, tr('doubts answered'), f['doubtsAnswered']),
      _metric(context, tr('teacher minutes saved (estimated)'), f['teacherMinutesSavedEstimated']),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AppCard(
      margin: const EdgeInsets.only(top: 8, bottom: 12),
      child: FutureBuilder<Map<String, dynamic>>(
        future: _future,
        builder: (context, snap) {
          final header = Wrap(spacing: 16, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            Text(tr('Usage across your schools'), style: theme.textTheme.titleMedium),
            SegmentedButton<int>(
              showSelectedIcon: false,
              segments: [
                ButtonSegment(value: 7, label: Text(tr('7 days'))),
                ButtonSegment(value: 30, label: Text(tr('30 days'))),
                ButtonSegment(value: 90, label: Text(tr('90 days'))),
              ],
              selected: {_days},
              onSelectionChanged: (s) => _setDays(s.first),
            ),
          ]);
          if (snap.connectionState != ConnectionState.done) {
            return Column(children: [header, const SizedBox(height: 16), const LoadingIndicator()]);
          }
          if (snap.hasError) {
            return Column(children: [
              header,
              ErrorDisplay(message: serverErrorMessage(snap.error!), onRetry: () => _setDays(_days)),
            ]);
          }
          final d = snap.data!;
          final schools = ((d['schools'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
          final total = Map<String, dynamic>.from(d['total'] as Map);
          final assumptions = Map<String, dynamic>.from((d['assumptions'] as Map?) ?? const {});
          return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            header,
            const SizedBox(height: 12),
            Text(tr('All schools together'), style: theme.textTheme.titleSmall),
            const SizedBox(height: 8),
            _figures(context, total),
            const SizedBox(height: 16),
            for (final s in schools) ...[
              Text((s['name'] as String?) ?? (s['schoolId'] as String), style: theme.textTheme.titleSmall),
              const SizedBox(height: 8),
              if (s['suppressed'] == true)
                Text(
                    tr('Too few active students to show this school on its own. It is counted in the total above.'),
                    style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant))
              else
                _figures(context, Map<String, dynamic>.from(s['figures'] as Map)),
              const SizedBox(height: 16),
            ],
            if (assumptions['note'] != null)
              Text(
                  '${assumptions['note']} ${tr('Assumed')}: ${assumptions['minutesPerAiReadSubmission']} '
                  '${tr('minutes per photo answer read and')} ${assumptions['secondsPerPracticeAnswer']} '
                  '${tr('seconds per practice answer.')}',
                  style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
          ]);
        },
      ),
    );
  }
}
