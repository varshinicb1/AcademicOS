import 'package:flutter/material.dart';

import '../paper_builder_controller.dart';
import '../../workspace/strings.dart';

/// Step 1: which class and subject. Chips, not dropdowns: every choice is one
/// tap and all of them are visible at once on a phone.
class ClassSubjectStep extends StatelessWidget {
  final PaperBuilderController c;
  const ClassSubjectStep({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final last = c.lastTime;
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
      children: [
        // A new paper starts here; the last paper's class and subject are
        // one tap away, never chosen for the teacher (QA P-25).
        if (last != null && c.grade == null)
          Card(
            key: const ValueKey('builder-continue'),
            margin: const EdgeInsets.only(bottom: 16),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(tr('Continue where you left off'), style: theme.textTheme.titleSmall),
                const SizedBox(height: 2),
                Text(
                    trf('Class {grade} · {subject}{null}.', {'grade': last.grade, 'subject': last.subject, 'null': c.memory.templateId != null ? tr(', with the template you used last') : ''}),
                    style: theme.textTheme.bodySmall),
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton.icon(
                    onPressed: c.continueLastTime,
                    style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
                    icon: const Icon(Icons.arrow_forward),
                    label: Text(trf('Continue with Class {grade} {subject}', {'grade': last.grade, 'subject': last.subject})),
                  ),
                ),
              ]),
            ),
          ),
        Text(tr('Which class is this paper for?'), style: theme.textTheme.titleMedium),
        const SizedBox(height: 8),
        Wrap(spacing: 8, runSpacing: 8, children: [
          for (final g in c.offeredGrades)
            ChoiceChip(
              label: Text(trf('Class {g}', {'g': g})),
              selected: c.grade == g,
              onSelected: (_) => c.pickGrade(g),
              materialTapTargetSize: MaterialTapTargetSize.padded,
            ),
        ]),
        const SizedBox(height: 24),
        Text(tr('Subject'), style: theme.textTheme.titleMedium),
        const SizedBox(height: 8),
        if (c.grade == null)
          Text(tr('Choose a class first.'), style: TextStyle(color: theme.colorScheme.onSurfaceVariant))
        else if (c.loadingCatalog)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Row(children: [
              const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2)),
              const SizedBox(width: 12),
              Text(tr('Checking which subjects have questions...')),
            ]),
          )
        else if (c.catalogError != null)
          _CatalogError(c: c)
        else ...[
          Wrap(spacing: 8, runSpacing: 8, children: [
            for (final s in c.subjectsFor(c.grade!))
              ChoiceChip(
                label: Text(s),
                selected: c.subject == s,
                onSelected: (_) => c.pickSubject(s),
                materialTapTargetSize: MaterialTapTargetSize.padded,
              ),
          ]),
          if (c.notYetFor(c.grade!).isNotEmpty)
            Padding(
              key: const ValueKey('subjects-not-yet'),
              padding: const EdgeInsets.only(top: 12),
              child: Text(
                _notYet(c.subjectsFor(c.grade!).isEmpty, c.notYetFor(c.grade!), c.grade!),
                style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
              ),
            ),
        ],
      ],
    );
  }

  /// "Hindi, Sanskrit and Computer Science have no questions for Class 8 yet."
  static String _notYet(bool none, List<String> subjects, int grade) {
    if (none) return trf('The question bank has no questions for Class {grade} yet.', {'grade': grade});
    final list = subjects.length == 1
        ? subjects.first
        : trf('{join} and {last}', {'join': subjects.sublist(0, subjects.length - 1).join(', '), 'last': subjects.last});
    final verb = subjects.length == 1 ? 'has' : 'have';
    return trf('{list} {verb} no questions for Class {grade} yet.', {'list': list, 'verb': verb, 'grade': grade});
  }
}

/// The catalog did not load: the sentence, and Retry where retrying can work.
class _CatalogError extends StatelessWidget {
  final PaperBuilderController c;
  const _CatalogError({required this.c});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(c.catalogError!, style: TextStyle(color: theme.colorScheme.error)),
      if (c.catalogRetryable)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: OutlinedButton(
            onPressed: c.loadCatalog,
            style: OutlinedButton.styleFrom(minimumSize: const Size(88, 44)),
            child: Text(tr('Retry')),
          ),
        ),
    ]);
  }
}

/// The class and subject in force, with the one tap that changes them --
/// shown at the top of every later step.
class ClassSubjectBanner extends StatelessWidget {
  final PaperBuilderController c;
  const ClassSubjectBanner({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(children: [
      Icon(Icons.school_outlined, size: 20, color: theme.colorScheme.primary),
      const SizedBox(width: 8),
      Expanded(
        child: Text(trf('Class {grade} · {subject}', {'grade': c.grade, 'subject': c.subject}),
            style: theme.textTheme.titleSmall, overflow: TextOverflow.ellipsis),
      ),
      TextButton(
        onPressed: () => c.goTo(BuilderStep.classSubject),
        style: TextButton.styleFrom(minimumSize: const Size(64, 44)),
        child: Text(tr('Change')),
      ),
    ]);
  }
}
