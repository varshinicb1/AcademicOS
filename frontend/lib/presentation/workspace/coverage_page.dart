import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../core/theme/app_theme.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'notice.dart';
import 'ops_api.dart';
import 'strings.dart';
import 'syllabus_shared.dart';

/// Syllabus coverage for the whole school (MS-12, demo step 18): for every class and subject, how much
/// the class has been taught, whether the pace is on track, how many buffer periods are left, and
/// whether the year can still hold what remains. Worst first. Built by the server from the same plan
/// and sign-offs the teachers and the class tracker use.
class CoveragePage extends StatefulWidget {
  const CoveragePage({super.key});

  @override
  State<CoveragePage> createState() => _CoveragePageState();
}

class _CoveragePageState extends State<CoveragePage> {
  late Future<Map<String, dynamic>> _data = _load();
  bool _attentionOnly = false;

  Future<Map<String, dynamic>> _load() => Ops.map('$syllabusBase/coverage-overview');

  bool _needsAttention(Map<String, dynamic> r) =>
      r['pace'] == 'behind' || r['pace'] == 'using_buffer' || ((r['capacityShortPeriods'] as num?) ?? 0) > 0 ||
      ((r['alerts'] as List?) ?? const []).isNotEmpty;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('Syllabus coverage'))),
      body: FutureBuilder<Map<String, dynamic>>(
        future: _data,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) return const LoadingIndicator();
          if (snap.hasError) {
            return ErrorDisplay(message: serverErrorMessage(snap.error!), retryLabel: tr('Try again'),
                onRetry: () => setState(() { _data = _load(); }));
          }
          final d = snap.data!;
          final all = [for (final r in (d['rows'] as List? ?? const [])) Map<String, dynamic>.from(r as Map)];
          final rows = _attentionOnly ? all.where(_needsAttention).toList() : all;
          final theme = Theme.of(context);
          return ListView(padding: const EdgeInsets.all(16), children: [
            Text(tr('Every class and subject: what has been taught, the pace against the plan, and whether the year can hold the rest.'),
                style: theme.textTheme.bodySmall),
            const Gap(12),
            Wrap(spacing: 8, runSpacing: 8, children: [
              ChipTag(key: const ValueKey('cov-behind'), label: trf('{n} behind', {'n': d['behind'] ?? 0}),
                  color: ((d['behind'] as num?) ?? 0) > 0 ? AppColors.danger : null),
              ChipTag(key: const ValueKey('cov-buffer'), label: trf('{n} using their buffer', {'n': d['usingBuffer'] ?? 0})),
              ChipTag(key: const ValueKey('cov-capacity'), label: trf('{n} the year cannot hold', {'n': d['capacityAlerts'] ?? 0}),
                  color: ((d['capacityAlerts'] as num?) ?? 0) > 0 ? AppColors.danger : null),
            ]),
            const Gap(8),
            SwitchListTile(
              key: const ValueKey('cov-attention'),
              contentPadding: EdgeInsets.zero,
              title: Text(tr('Only classes that need attention')),
              value: _attentionOnly,
              onChanged: (v) => setState(() => _attentionOnly = v),
            ),
            if (all.isEmpty)
              Notice(kind: NoticeKind.info, title: tr('No classes have a syllabus yet.'),
                  lines: [tr('Set up the year, choose a book for each subject, then sign-offs appear here.')])
            else if (rows.isEmpty)
              Notice(kind: NoticeKind.success, title: tr('Every class is on track.')),
            for (final r in rows) _row(r),
            Text(d['measure'] != null ? tr('Class completion against the plan: what was taught, not what a student has mastered.') : '',
                style: theme.textTheme.bodySmall),
          ]);
        },
      ),
    );
  }

  Widget _row(Map<String, dynamic> r) {
    final theme = Theme.of(context);
    final pace = r['pace'] as String?;
    final percent = ((r['percent'] as num?) ?? 0).toInt();
    final alerts = [for (final a in (r['alerts'] as List? ?? const [])) '$a'];
    final paceLabel = switch (pace) {
      'behind' => tr('Behind'),
      'using_buffer' => tr('Using buffer'),
      'on_track' => tr('On track'),
      _ => tr('No plan yet'),
    };
    return Padding(
      key: ValueKey('cov-row-${r['sectionId']}-${r['bookId']}'),
      padding: const EdgeInsets.only(bottom: 8),
      child: AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text('${r['grade'] ?? ''}-${r['section']} · ${r['subject']}', style: theme.textTheme.titleSmall)),
            ChipTag(label: paceLabel, color: pace == 'behind' ? AppColors.danger : (pace == 'on_track' ? AppColors.success : null)),
          ]),
          const Gap(8),
          LinearProgressIndicator(value: percent / 100),
          const Gap(4),
          Text(trf('{done} of {total} subtopics taught ({percent}%)',
              {'done': r['completedSubtopics'], 'total': r['totalSubtopics'], 'percent': percent}),
              style: theme.textTheme.bodySmall),
          for (final a in alerts) Padding(padding: const EdgeInsets.only(top: 4), child: Text('• $a', style: theme.textTheme.bodySmall)),
        ]),
      ),
    );
  }
}
