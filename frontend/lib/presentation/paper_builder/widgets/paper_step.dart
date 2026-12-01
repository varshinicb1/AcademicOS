import 'package:flutter/material.dart';

import '../../../core/constants/wording.dart';
import '../../../domain/repositories/requests.dart' show GeneratedQuestion, GeneratedSection;
import '../paper_builder_controller.dart';
import 'bank_picker.dart';
import '../../workspace/strings.dart';

/// Step 4: the generated paper, question by question, with Swap (the next
/// best question for the slot, from the server), Pick (the teacher's own
/// choice from the bank) and Remove (the question off the paper; the
/// section then shows as short). The paper is already saved; every change
/// is saved as it is made. Each set has its own questions: Swap and Pick
/// change the set on screen, Remove takes the same place out of every set.
class PaperStep extends StatelessWidget {
  final PaperBuilderController c;
  const PaperStep({super.key, required this.c});

  @override
  Widget build(BuildContext context) {
    final paper = c.shownPaper;
    final header = _Header(c: c);
    if (paper == null) {
      return ListView(padding: const EdgeInsets.all(16), children: [
        header,
        if (c.loadingSet) const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator())),
        if (c.setError != null)
          Text(trf('Could not load Set {viewingSet}: {setError}', {'viewingSet': c.viewingSet, 'setError': c.setError}),
              style: TextStyle(color: Theme.of(context).colorScheme.error)),
      ]);
    }
    final rows = <Widget Function()>[
      () => header,
      for (final s in paper.sections) ...[
        () => _SectionHeading(s: s),
        for (final q in s.questions) () => _QuestionCard(c: c, q: q),
      ],
    ];
    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
      itemCount: rows.length,
      itemBuilder: (_, i) => rows[i](),
    );
  }
}

class _Header extends StatelessWidget {
  final PaperBuilderController c;
  const _Header({required this.c});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final r = c.result!;
    final short = c.shortSections;
    final expected = c.template?.totalMarks ?? c.quickMarksAsked ?? c.paperMarks;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(r.paper.metadata.assessmentTitle, style: theme.textTheme.titleMedium),
      Text(
        trf('{paperMarks} / {expected} marks · {paperQuestions} questions · Class {grade} {subject}', {'paperMarks': c.paperMarks, 'expected': expected, 'paperQuestions': c.paperQuestions, 'grade': c.grade, 'subject': c.subject}),
        key: const ValueKey('paper-totals'),
        style: theme.textTheme.bodyMedium,
      ),
      Text(tr('Saved to your papers. Changes below are saved as you make them.'),
          style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
      if (short.isNotEmpty)
        Container(
          key: const ValueKey('paper-short'),
          margin: const EdgeInsets.only(top: 8),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: theme.colorScheme.errorContainer, borderRadius: BorderRadius.circular(12)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('This paper is short:'), style: theme.textTheme.titleSmall),
            for (final g in short)
              Text(
                  trf('• {title}: {printed} of {needed} questions{removed}', {'title': g.title, 'printed': g.printed, 'needed': g.needed, 'removed': g.removed > 0 ? trf(' (you removed {n})', {'n': g.removed}) : ''}),
                  style: theme.textTheme.bodySmall),
            TextButton(
              onPressed: () => c.goTo(BuilderStep.scope),
              style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
              child: Text(tr('Fix the gaps and generate again')),
            ),
          ]),
        ),
      for (final w in c.paper?.warnings ?? const <String>[])
        Padding(padding: const EdgeInsets.only(top: 6), child: Text('⚠ $w', style: theme.textTheme.bodySmall)),
      if (c.setIds.length > 1) ...[
        const SizedBox(height: 10),
        SegmentedButton<String>(
          segments: [for (final l in c.setIds.keys) ButtonSegment(value: l, label: Text(trf('Set {l}', {'l': l})))],
          selected: {c.viewingSet},
          onSelectionChanged: (s) => c.showSet(s.first),
        ),
        // True of the sets the server makes: each prints its own questions
        // in the same sections and marks (QA P-10).
        if (c.viewingSet != 'A')
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(
                trf('Set {viewingSet} has its own questions in the same sections and marks. Swap or Pick here changes Set {viewingSet2} only; Remove takes the question in the same place out of every set.', {'viewingSet': c.viewingSet, 'viewingSet2': c.viewingSet}),
                key: const ValueKey('set-explained'),
                style: theme.textTheme.bodySmall),
          ),
      ],
      const SizedBox(height: 8),
    ]);
  }
}

class _SectionHeading extends StatelessWidget {
  final GeneratedSection s;
  const _SectionHeading({required this.s});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: 16, bottom: 4),
      child: Text('${sectionHeading(s.label, s.name)} · ${marksText(s.totalMarks)}',
          style: theme.textTheme.titleSmall?.copyWith(color: theme.colorScheme.primary, fontWeight: FontWeight.w700)),
    );
  }
}

class _QuestionCard extends StatelessWidget {
  final PaperBuilderController c;
  final GeneratedQuestion q;
  const _QuestionCard({required this.c, required this.q});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final slot = '${q.displayNumber}';
    final orSlot = '${q.displayNumber}_OR';
    final (key, orKey) = (c.slotKey(slot), c.slotKey(orSlot));
    final busy = c.busySlots.contains(key) || c.busySlots.contains(orKey);
    final error = c.slotErrors[key] ?? c.slotErrors[orKey];
    final notes = [...?c.slotNotes[key], ...?c.slotNotes[orKey]];
    return Card(
      key: ValueKey('question-$slot'),
      margin: const EdgeInsets.symmetric(vertical: 4),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 8, 4),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${q.displayNumber}.', style: theme.textTheme.titleSmall),
            const SizedBox(width: 8),
            Expanded(child: Text(q.stem)),
            const SizedBox(width: 8),
            Text('[${q.marks}]', style: theme.textTheme.labelLarge),
          ]),
          for (final p in q.parts)
            Padding(
              padding: const EdgeInsets.only(left: 24, top: 4),
              child: Text('(${p.partNumber}) ${p.text}', style: theme.textTheme.bodyMedium),
            ),
          if (q.internalChoiceText != null) ...[
            Padding(
              padding: const EdgeInsets.only(top: 6, bottom: 2),
              child: Center(child: Text(tr('OR'), style: theme.textTheme.labelLarge)),
            ),
            Padding(padding: const EdgeInsets.only(left: 24), child: Text(q.internalChoiceText!)),
          ],
          for (final n in notes)
            Padding(padding: const EdgeInsets.only(top: 4), child: Text(n, style: theme.textTheme.bodySmall)),
          if (error != null)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Text(error, style: TextStyle(color: theme.colorScheme.error)),
            ),
          Wrap(spacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
            if (busy) const Padding(
              padding: EdgeInsets.all(12),
              child: SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
            ),
            TextButton.icon(
              onPressed: busy ? null : () => c.swap(slot),
              icon: const Icon(Icons.swap_horiz),
              label: Text(tr('Swap')),
              style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
            ),
            TextButton.icon(
              onPressed: busy ? null : () => _pick(context, slot),
              icon: const Icon(Icons.manage_search),
              label: Text(tr('Pick')),
              style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
            ),
            TextButton.icon(
              onPressed: busy ? null : () => _remove(context, slot),
              icon: const Icon(Icons.remove_circle_outline),
              label: Text(tr('Remove')),
              style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
            ),
            if (q.internalChoiceText != null) ...[
              TextButton(
                onPressed: busy ? null : () => c.swap(orSlot),
                style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
                child: Text(tr('Swap OR')),
              ),
              TextButton(
                onPressed: busy ? null : () => _remove(context, orSlot),
                style: TextButton.styleFrom(minimumSize: const Size(0, 44)),
                child: Text(tr('Remove OR')),
              ),
            ],
          ]),
        ]),
      ),
    );
  }

  /// Asks first, and says what the paper loses: a removal renumbers the
  /// paper and only a Pick by hand brings the question back.
  Future<void> _remove(BuildContext context, String slot) async {
    final alternative = slot.endsWith('_OR');
    final what = alternative
        ? trf('Q{displayNumber} will print without its OR choice.', {'displayNumber': q.displayNumber})
        : trf('The paper drops to {marks}{null} and the questions after it are renumbered.{n}', {'marks': marksText(c.paperMarks - q.marks), 'null': q.internalChoiceText != null ? tr(', its OR choice goes with it,') : '', 'n': c.setIds.length > 1 ? tr(' Every set loses its question in the same place.') : ''});
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(alternative ? trf('Remove the OR choice of Q{displayNumber}?', {'displayNumber': q.displayNumber}) : trf('Remove Q{displayNumber}?', {'displayNumber': q.displayNumber})),
        content: Text(what),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(tr('Keep it'))),
          FilledButton(
            key: const ValueKey('confirm-remove'),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(tr('Remove')),
          ),
        ],
      ),
    );
    if (ok == true) await c.remove(slot);
  }

  Future<void> _pick(BuildContext context, String slot) async {
    final id = await showBankPicker(context, c, slot: slot, marks: q.marks);
    if (id != null) await c.pick(slot, id);
  }
}
