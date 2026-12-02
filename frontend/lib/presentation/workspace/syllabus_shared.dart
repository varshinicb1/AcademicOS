import 'dart:math';

import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../core/theme/app_theme.dart';
import '../shared/readable.dart';
import '../shared/widgets/common_widgets.dart';
import '../../core/theme/motion.dart';
import 'strings.dart';

/// Where the sign-off, recalculation, class tracker and exam syllabus routes
/// live (curriculum/syllabus_routes.py).
const syllabusBase = '/curriculum/syllabus';

/// The statuses a subtopic is signed off with (MS-13), in picker order.
const progressStatuses = ['not_started', 'in_progress', 'partial', 'completed', 'deferred'];

/// A subtopic's or a chapter's status as a person reads it.
String progressLabel(String? status) => switch (status) {
      'not_started' => tr('Not started'),
      'in_progress' => tr('In progress'),
      'partial' => tr('Partly done'),
      'completed' => tr('Done'),
      'deferred' => tr('Deferred'),
      _ => tr('Not started'),
    };

/// A fresh id for one user action, so that resending the same action (a
/// retry after a dropped connection) changes the record only once.
String newOpId() {
  final r = Random.secure();
  return 'op_${List.generate(12, (_) => r.nextInt(256).toRadixString(16).padLeft(2, '0')).join()}';
}

/// A chapter's status as a small chip: done in the success colour, the rest
/// in the brand's chip.
class ChapterStatusChip extends StatelessWidget {
  final String? status;
  const ChapterStatusChip({super.key, required this.status});

  @override
  Widget build(BuildContext context) =>
      ChipTag(label: progressLabel(status), color: status == 'completed' ? AppColors.success : null);
}

/// The chapter names of a scope, in its order, from the book's chapters
/// (id -> name). A chapter the book does not list is counted, not shown by id.
List<String> scopeChapterNames(List<dynamic> chapterIds, Map<String, String> names) {
  final known = [for (final c in chapterIds) if (names[c] != null) names[c]!];
  final unknown = chapterIds.length - known.length;
  return [...known, if (unknown > 0) trf('and {n} more', {'n': unknown})];
}

/// A locked exam syllabus: its name, subject and cutoff, and its chapters.
class ExamScopeCard extends StatelessWidget {
  final Map<String, dynamic> scope;
  final Map<String, String> chapterNames;
  const ExamScopeCard({super.key, required this.scope, required this.chapterNames});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final chapters = scopeChapterNames(scope['chapterIds'] as List? ?? const [], chapterNames);
    return FadeSlideIn(child: AppCard(
      key: ValueKey('syl-scope-${scope['id']}'),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Icon(Icons.lock_outline, size: 18),
          const Gap(8),
          Expanded(child: Text('${scope['label']} · ${scope['subject']}', style: theme.textTheme.titleSmall)),
        ]),
        const Gap(4),
        Text(trf('Chapters up to {date}', {'date': readableDate('${scope['cutoffDate']}')}),
            style: theme.textTheme.bodySmall),
        const Gap(8),
        if (chapters.isEmpty)
          Text(tr('No chapters are in this exam\'s syllabus.'))
        else
          for (final c in chapters) Text('• $c', style: theme.textTheme.bodyMedium),
      ]),
    ));
  }
}
