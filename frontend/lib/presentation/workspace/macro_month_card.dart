import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../shared/widgets/common_widgets.dart';
import 'macro_shared.dart';
import 'notice.dart';
import 'strings.dart';

/// The pace of one class's subject against its year plan (MS-14): on track,
/// using the buffer, or behind, with the server's explanation and what to
/// do. Shown on the macro calendar and on a teacher's My syllabus.
class MacroPaceNotice extends StatelessWidget {
  final Map<String, dynamic> pace;
  const MacroPaceNotice({super.key, required this.pace});

  @override
  Widget build(BuildContext context) {
    final (kind, title) = switch (pace['status']) {
      'on_track' => (NoticeKind.success, tr('On track')),
      'using_buffer' => (NoticeKind.warning, tr('Using the buffer')),
      'behind' => (NoticeKind.danger, tr('Behind the plan')),
      _ => (NoticeKind.info, tr('Pace')),
    };
    return Notice(
      key: ValueKey('macro-pace-${pace['status']}'),
      kind: kind,
      title: title,
      lines: [
        if ('${pace['explanation'] ?? ''}'.isNotEmpty) '${pace['explanation']}',
        if (pace['action'] != null && '${pace['action']}'.isNotEmpty) '${pace['action']}',
      ],
    );
  }
}

/// A plan's months as cards, two across on a wide screen, one on a phone.
class MacroMonthGrid extends StatelessWidget {
  final List<Map<String, dynamic>> months;
  const MacroMonthGrid({super.key, required this.months});

  @override
  Widget build(BuildContext context) {
    if (months.isEmpty) return EmptyNote(tr('No periods are planned in any month yet.'), icon: Icons.calendar_month_outlined);
    return LayoutBuilder(builder: (context, c) {
      final width = c.maxWidth >= 900 ? (c.maxWidth - 12) / 2 : c.maxWidth;
      return Wrap(spacing: 12, runSpacing: 12, children: [
        for (final m in months) SizedBox(width: width, child: MacroMonthCard(month: m)),
      ]);
    });
  }
}

/// One month of a year plan: its teaching, buffer and assessment periods,
/// and each lesson in it with its subtopics and where it carries over.
class MacroMonthCard extends StatelessWidget {
  final Map<String, dynamic> month;
  const MacroMonthCard({super.key, required this.month});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final lessons = [for (final l in (month['lessons'] as List? ?? const [])) Map<String, dynamic>.from(l as Map)];
    int n(String k) => (month[k] as num?)?.toInt() ?? 0;
    final pa = n('paRevision') + n('paExam');
    return AppCard(
      key: ValueKey('macro-month-${month['month']}'),
      margin: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(monthLabel('${month['month']}'), style: theme.textTheme.titleSmall),
        const Gap(4),
        Text(
          [
            trf('{n} teaching', {'n': n('teaching')}),
            trf('{n} buffer', {'n': n('buffer')}),
            trf('{n} assessment', {'n': pa}),
            if (n('unusedTeaching') > 0) trf('{n} unused', {'n': n('unusedTeaching')}),
          ].join(' · '),
          style: theme.textTheme.bodySmall,
        ),
        const Gap(8),
        if (lessons.isEmpty)
          Text(tr('No lessons this month.'), style: theme.textTheme.bodySmall)
        else
          for (final l in lessons)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(
                  trf('{name}: {p} of {t} periods', {'name': l['name'], 'p': l['periods'], 't': l['totalPeriods']}),
                  style: theme.textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
                ),
                Text(
                  l['firstSubtopic'] == l['lastSubtopic']
                      ? '${l['firstSubtopic']}'
                      : trf('{a} to {b}', {'a': l['firstSubtopic'], 'b': l['lastSubtopic']}),
                  style: theme.textTheme.bodySmall,
                ),
                if (l['continuesFrom'] != null || l['continuesInto'] != null)
                  Text(
                    [
                      if (l['continuesFrom'] != null)
                        trf('continues from {m}', {'m': monthLabel('${l['continuesFrom']}')}),
                      if (l['continuesInto'] != null)
                        trf('continues into {m}', {'m': monthLabel('${l['continuesInto']}')}),
                    ].join('; '),
                    style: theme.textTheme.bodySmall?.copyWith(fontStyle: FontStyle.italic),
                  ),
              ]),
            ),
      ]),
    );
  }
}
