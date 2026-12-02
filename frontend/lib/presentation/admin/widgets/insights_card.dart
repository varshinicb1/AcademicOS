import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../../core/constants/release_scope.dart';
import '../../../data/datasources/api/pillar_api.dart';
import '../../workspace/strings.dart';

/// What the school is paying for, per term: which classes have had a paper
/// set, the time the product saved on them, and what its question bank holds
/// for the classes it sells.
///
/// PRD 12.6 gives the principal four metrics, two of them "this term" -- (a)
/// exam coverage and (b) time saved, labelled estimated -- and decision 11
/// compares time saved per term. The figures come from `GET /paper-timing`
/// (the term covering the school's today) and `GET /catalog`.
///
/// Rules this card exists to keep:
///  * a zero that means "nothing has been measured" never prints as a
///    measurement. "0 minutes saved per paper" reads as a finding; it is
///    arithmetic on an empty set;
///  * the server's own caveat about the DECLARED baseline is rendered
///    verbatim beside the saving, because that number gets quoted at people;
///  * all-time figures are never labelled "this term" -- with no term covering
///    today the server's note says so, verbatim;
///  * the one line read without opening anything carries the gap: which
///    classes have no paper yet, or that the school has not declared its
///    classes and so the gap cannot be listed.
class InsightsCard extends StatelessWidget {
  const InsightsCard({
    super.key,
    required this.timing,
    required this.catalog,
    this.onSetBaseline,
    this.onOpenSetup,
  });

  final PaperTiming timing;
  final Catalog catalog;

  /// Opens the web page a setup step names ([TimingSetup.link]). The admin
  /// console passes one that switches to its own tab; absent, the card
  /// navigates to the link.
  final void Function(String link)? onOpenSetup;

  /// Sets (minutes) or clears (null) the term's own baseline. Absent, the
  /// card offers no way to change it.
  final Future<void> Function(double? minutes)? onSetBaseline;

  /// The classes this release serves. A principal deciding whether to renew
  /// should not be shown Class 12 Odissi beside their own classes when we
  /// cannot set a paper for it (docs/product-scorecard.md, "Classes in
  /// scope").
  static const _grades = releaseGrades;

  static const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  /// "2026-04-01" -> "1 Apr 2026"; anything else is shown as it came.
  static String _date(String iso) {
    final d = DateTime.tryParse(iso);
    return d == null ? iso : '${d.day} ${tr(_months[d.month - 1])} ${d.year}';
  }

  static String _papers(int n) => n == 1 ? tr('1 paper') : trf('{n} papers', {'n': n});

  /// One line a principal can read without opening anything: how much the
  /// bank holds for the classes we sell, and how many of those pairs have
  /// nothing at all. The gap is stated, not left to be inferred from a list
  /// nobody expands.
  static String _bankSummary(List<CatalogEntry> rows) {
    if (rows.isEmpty) return tr('No questions for any class yet.');
    final total = rows.fold<int>(0, (s, e) => s + e.questionCount);
    final empty = rows.where((e) => e.questionCount == 0).length;
    final gap = empty == 0
        ? ''
        : trf(', {empty} of {n} class-subject pairs with no questions yet', {'empty': empty, 'n': rows.length});
    return trf('{total} questions across {n} class-subject pairs{gap}.', {'total': total, 'n': rows.length, 'gap': gap});
  }

  /// What the saving is the baseline less: the teachers' own time making
  /// the papers, where the web app measured it.
  String _teacherTimeLine() {
    final n = timing.papersWithTeacherTime;
    final median = timing.medianTeacherMinutes;
    if (n == 0 || median == null) {
      return tr('No teacher time was measured on these papers, so each counts the whole baseline.');
    }
    final rest = timing.papers - n;
    return trf('Teachers took a median of {median} minutes a paper, from opening the builder to generating the paper (measured on {n} of {papers}){rest}.', {'median': median.toStringAsFixed(median < 10 ? 1 : 0), 'n': n, 'papers': _papers(timing.papers), 'rest': rest > 0 ? trf('; the other {papers} count the whole baseline', {'papers': _papers(rest)}) : ''});
  }

  /// The exam coverage line, read unopened.
  String _coverageSummary() {
    final cov = timing.examCoverage;
    final when = timing.isTerm ? tr('this term') : tr('so far');
    final set = trf('{papers} set {when}.', {'papers': _papers(timing.papers), 'when': when});
    // Only when the school really has no classes for the year: with its
    // classes set up and no term, this read "Set up your classes and
    // subjects for this year in calendar setup", which was false and named
    // a screen the web app does not have (audit D43).
    if (!cov.classesDeclared) {
      return trf('{set} This year has no classes set up yet, so the classes still without a paper cannot be listed.', {'set': set});
    }
    // Pairs the bank cannot serve are counted apart: "no paper yet" of a
    // class the bank has no question for puts the bank's gap on the
    // teachers (audit D117).
    final pairs = cov.covered.length + cov.notYet.length;
    final bank = cov.noQuestions.isEmpty
        ? ''
        : trf(' The question bank has no questions yet for {n} more class-subject pair{n2}.', {'n': cov.noQuestions.length, 'n2': cov.noQuestions.length == 1 ? '' : 's'});
    if (cov.notYet.isEmpty) {
      return pairs == 0 ? '$set$bank' : trf('{set} Every class-subject pair the bank can serve has at least one.{bank}', {'set': set, 'bank': bank});
    }
    return trf('{set} {n} of {pairs} class-subject pairs have no paper yet.{bank}', {'set': set, 'n': cov.notYet.length, 'pairs': pairs, 'bank': bank});
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final rows = [
      for (final e in catalog.entries)
        if (_grades.contains(e.grade)) e,
    ]..sort((a, b) => a.grade == b.grade
        ? a.subject.compareTo(b.subject)
        : a.grade.compareTo(b.grade));
    final term = timing.term;
    final cov = timing.examCoverage;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (timing.isTerm && term != null) ...[
              Text(term.name, style: theme.textTheme.titleMedium),
              Text(trf('{startDate} to {endDate}', {'startDate': _date(term.startDate), 'endDate': _date(term.endDate)}),
                  style: theme.textTheme.bodySmall),
            ] else ...[
              Text(tr('All time'), style: theme.textTheme.titleMedium),
              if (timing.scopeNote != null)
                Text(timing.scopeNote!, style: theme.textTheme.bodySmall),
            ],
            // The one step the school has left, as a button to the page that
            // does it -- never an instruction naming a screen without it.
            if (timing.setup case final setup?) ...[
              if (timing.isTerm || timing.scopeNote == null)
                Text(setup.message, style: theme.textTheme.bodySmall),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  key: const ValueKey('timing-setup'),
                  onPressed: () => onOpenSetup != null ? onOpenSetup!(setup.link) : context.go(setup.link),
                  icon: const Icon(Icons.arrow_forward),
                  label: Text(setup.label),
                ),
              ),
            ],
            const Divider(height: 24),
            // Collapsed, like the bank below: the summary carries the gap.
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              childrenPadding: EdgeInsets.zero,
              title: Text(tr('Exam coverage'), style: theme.textTheme.titleMedium),
              subtitle: Text(_coverageSummary(), style: theme.textTheme.bodyMedium),
              children: [
                for (final c in cov.covered)
                  _line(theme, trf('Class {grade} {subject}: {papers}', {'grade': c.grade, 'subject': c.subject, 'papers': _papers(c.papers)})),
                for (final c in cov.notYet)
                  _line(theme, trf('Class {grade} {subject}: no paper yet', {'grade': c.grade, 'subject': c.subject})),
                for (final c in cov.noQuestions)
                  _line(theme, trf('Class {grade} {subject}: the question bank has no questions for this class yet', {'grade': c.grade, 'subject': c.subject})),
              ],
            ),
            if (cov.unattributed > 0)
              Text(
                trf('{unattributed} could not be matched to a class: they were set before papers recorded their class.', {'unattributed': _papers(cov.unattributed)}),
                style: theme.textTheme.bodySmall,
              ),
            const Divider(height: 24),
            Text(tr('Time saved'), style: theme.textTheme.titleMedium),
            const SizedBox(height: 8),
            if (timing.nothingMeasuredYet)
              Text(
                timing.isTerm
                    ? tr('No paper has been generated this term yet, so there is nothing to measure. This fills in as your teachers set papers.')
                    : tr('No paper has been generated through the web app yet, so there is nothing to measure. This fills in as your teachers set papers.'),
                style: theme.textTheme.bodyMedium,
              )
            else ...[
              // "Estimated" in the headline itself, not only in the caveat
              // below it: this is the sentence that gets quoted (audit D49).
              Text(
                trf('An estimated {toStringAsFixed} minutes saved per paper, {toStringAsFixed2} in total, against a baseline of {toStringAsFixed3} minutes a paper ({baselineProvenance}).', {'toStringAsFixed': timing.estimatedMinutesSavedPerPaper.toStringAsFixed(0), 'toStringAsFixed2': timing.estimatedMinutesSavedTotal.toStringAsFixed(0), 'toStringAsFixed3': timing.baselineMinutesPerPaper.toStringAsFixed(0), 'baselineProvenance': timing.baselineProvenance}),
                key: const ValueKey('time-saved-headline'),
                style: theme.textTheme.bodyMedium,
              ),
              const SizedBox(height: 4),
              Text(_teacherTimeLine(), key: const ValueKey('teacher-time'), style: theme.textTheme.bodySmall),
              const SizedBox(height: 8),
              Text(timing.caveat,
                  style: theme.textTheme.bodySmall
                      ?.copyWith(fontStyle: FontStyle.italic)),
            ],
            if (timing.isTerm && term != null && onSetBaseline != null)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  onPressed: () => _editBaseline(context, term),
                  child: Text(term.manualBaselineMinutes == null
                      ? tr("Set this term's baseline")
                      : tr("Change this term's baseline")),
                ),
              ),
            const Divider(height: 24),
            // Collapsed by default: this card sits at the end of the Coverage
            // & Pace tab, and ten class-subject rows expanded pushed that
            // tab's own summary off a 375 px phone -- the responsive suite
            // caught it. The headline stays visible; the detail is one tap.
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              childrenPadding: EdgeInsets.zero,
              title: Text(tr('Question bank'), style: theme.textTheme.titleMedium),
              subtitle: Text(_bankSummary(rows), style: theme.textTheme.bodyMedium),
              children: [
                for (final e in rows)
                  _line(
                    theme,
                    e.questionCount == 0
                        ? trf('Class {grade} {subject}: no questions yet', {'grade': e.grade, 'subject': e.subject})
                        : trf('Class {grade} {subject}: {questionCount} questions, {chapters} chapters, marks {join}', {'grade': e.grade, 'subject': e.subject, 'questionCount': e.questionCount, 'chapters': e.chapters, 'join': e.marksAvailable.join(", ")}),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  static Widget _line(ThemeData theme, String text) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Align(
          alignment: Alignment.centerLeft,
          child: Text(text, style: theme.textTheme.bodyMedium),
        ),
      );

  Future<void> _editBaseline(BuildContext context, TimingTerm term) async {
    final result = await showDialog<_BaselineChoice>(
      context: context,
      builder: (_) => _BaselineDialog(term: term),
    );
    if (result == null || !context.mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    try {
      await onSetBaseline!(result.minutes);
    } catch (e) {
      // Said, not swallowed: an unsaved baseline would otherwise leave the
      // principal quoting the old saving believing it is the new one.
      messenger.showSnackBar(
          SnackBar(content: Text(trf('Could not save the baseline: {e}', {'e': serverErrorMessage(e)}))));
    }
  }
}

/// What the dialog returned: the minutes to set, or null to clear.
class _BaselineChoice {
  const _BaselineChoice(this.minutes);
  final double? minutes;
}

class _BaselineDialog extends StatefulWidget {
  const _BaselineDialog({required this.term});
  final TimingTerm term;

  @override
  State<_BaselineDialog> createState() => _BaselineDialogState();
}

class _BaselineDialogState extends State<_BaselineDialog> {
  late final TextEditingController _minutes = TextEditingController(
      text: widget.term.manualBaselineMinutes?.toStringAsFixed(0) ?? '');
  String? _error;

  @override
  void dispose() {
    _minutes.dispose();
    super.dispose();
  }

  void _save() {
    final value = double.tryParse(_minutes.text.trim());
    // The server's bound: one sitting of at most 10 hours.
    if (value == null || value < 1 || value > 600) {
      setState(() => _error = tr('Enter the minutes, between 1 and 600.'));
      return;
    }
    Navigator.of(context).pop(_BaselineChoice(value));
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(trf("{name}'s baseline", {'name': widget.term.name})),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(tr('How many minutes does a teacher at this school take to set a full paper and its answer key by hand? Time saved this term is measured against it, and says it is your figure.')),
          const SizedBox(height: 16),
          TextField(
            controller: _minutes,
            keyboardType: TextInputType.number,
            decoration: InputDecoration(
              labelText: tr('Minutes per paper'),
              errorText: _error,
            ),
            onSubmitted: (_) => _save(),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('Cancel')),
        ),
        if (widget.term.manualBaselineMinutes != null)
          TextButton(
            onPressed: () => Navigator.of(context).pop(const _BaselineChoice(null)),
            child: Text(tr('Use the default')),
          ),
        FilledButton(onPressed: _save, child: Text(tr('Save'))),
      ],
    );
  }
}
