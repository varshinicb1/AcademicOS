import 'package:flutter/material.dart';

import '../../../core/constants/wording.dart';
import '../../../data/datasources/api/api_error.dart';
import '../../../data/datasources/api/paper_builder_api.dart';
import '../../../data/datasources/api/pillar_api.dart' show ChapterEntry;
import '../paper_builder_controller.dart';
import '../../workspace/strings.dart';

/// What the picker searches and what it must not offer again: the paper's
/// class, subject and chapters, and the questions already on it. The
/// builder hands over its own; a saved paper's page (which edits a paper
/// after the builder is gone) builds one from the paper.
class BankPickerSource {
  final PaperBuilderApi api;
  final String subject;
  final int grade;

  /// The paper's chapters, searched by default; empty is the whole syllabus.
  final List<String> chapterIds;

  /// The chapter menu; empty hides it.
  final List<ChapterEntry> chapters;
  final Set<String> onPaper;

  const BankPickerSource({
    required this.api,
    required this.subject,
    required this.grade,
    this.chapterIds = const [],
    this.chapters = const [],
    this.onPaper = const {},
  });

  factory BankPickerSource.of(PaperBuilderController c) => BankPickerSource(
        api: c.api,
        subject: c.subject!,
        grade: c.grade!,
        chapterIds: c.chapterIds.toList(),
        chapters: c.chapters,
        onPaper: c.onShownPaper,
      );
}

/// Opens the bank picker for one slot and returns the chosen question id,
/// or null if the teacher closed it.
Future<String?> showBankPicker(BuildContext context, PaperBuilderController c,
        {required String slot, required int marks}) =>
    showBankPickerFor(context, BankPickerSource.of(c), slot: slot, marks: marks);

/// [showBankPicker] for any paper, not only the builder's.
Future<String?> showBankPickerFor(BuildContext context, BankPickerSource source,
    {required String slot, required int marks}) {
  return showModalBottomSheet<String>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    showDragHandle: true,
    builder: (_) => FractionallySizedBox(
      heightFactor: 0.9,
      child: BankPicker.from(source: source, slot: slot, marks: marks),
    ),
  );
}

/// The question bank, filtered to what fits one slot: same marks, the
/// paper's chapters by default. Each question shows whether it has a
/// verified answer key; one without cannot be picked (PRD rule Q1: no answer
/// key, no question), and one already on the paper is marked as such.
class BankPicker extends StatefulWidget {
  final BankPickerSource source;
  final String slot;
  final int marks;

  /// The builder's picker, searching what [c] holds.
  BankPicker({super.key, required PaperBuilderController c, required this.slot, required this.marks})
      : source = BankPickerSource.of(c);

  const BankPicker.from({super.key, required this.source, required this.slot, required this.marks});

  @override
  State<BankPicker> createState() => _BankPickerState();
}

class _BankPickerState extends State<BankPicker> {
  final _search = TextEditingController();
  late String? _chapter = widget.source.chapterIds.length == 1 ? widget.source.chapterIds.first : null;
  List<BankItem>? _items;
  String? _error;
  bool _errorRetryable = false;
  bool _loading = false;
  int _ticket = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final ticket = ++_ticket;
    setState(() {
      _loading = true;
      _error = null;
      _errorRetryable = false;
    });
    try {
      final s = widget.source;
      final items = await s.api.searchBank(
        subject: s.subject,
        grade: s.grade,
        marks: widget.marks,
        chapterIds: _chapter != null ? [_chapter!] : s.chapterIds,
        keyword: _search.text,
      );
      if (!mounted || ticket != _ticket) return;
      setState(() => _items = items);
    } catch (e) {
      if (!mounted || ticket != _ticket) return;
      setState(() {
        _error = serverErrorMessage(e);
        // The same rule the rest of the builder follows: no "Try again" on a
        // 401/403/404, which answers the same way every time.
        _errorRetryable = isRetryable(e);
      });
    } finally {
      if (mounted && ticket == _ticket) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final onPaper = widget.source.onPaper;
    final items = _items ?? const <BankItem>[];
    return Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.of(context).viewInsets.bottom),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(trf('Pick question {replaceAll} · {marks}', {'replaceAll': widget.slot.replaceAll('_OR', tr(' (OR)')), 'marks': marksText(widget.marks)}),
                style: theme.textTheme.titleMedium),
            const SizedBox(height: 8),
            TextField(
              controller: _search,
              textInputAction: TextInputAction.search,
              decoration: InputDecoration(
                labelText: tr('Search the question text'),
                prefixIcon: const Icon(Icons.search),
                suffixIcon: IconButton(tooltip: tr('Search'), icon: const Icon(Icons.arrow_forward), onPressed: _load),
              ),
              onSubmitted: (_) => _load(),
            ),
            if (widget.source.chapters.isNotEmpty)
              DropdownButton<String?>(
                value: _chapter,
                isExpanded: true,
                items: [
                  DropdownMenuItem<String?>(
                    value: null,
                    child: Text(widget.source.chapterIds.isEmpty ? tr('All chapters') : tr("This paper's chapters")),
                  ),
                  for (final ch in widget.source.chapters)
                    DropdownMenuItem<String?>(
                      value: ch.chapterId,
                      child: Text(ch.chapterName, overflow: TextOverflow.ellipsis),
                    ),
                ],
                onChanged: (v) {
                  setState(() => _chapter = v);
                  _load();
                },
              ),
          ]),
        ),
        if (_loading) const LinearProgressIndicator(),
        Expanded(
          child: _error != null
              ? _message(context, trf('Could not search the bank: {error}', {'error': _error}), retry: _errorRetryable)
              : _items == null
                  ? const SizedBox.shrink()
                  : items.isEmpty
                      ? _message(context,
                          trf('No {marks}-mark questions match. Clear the search or choose another chapter.', {'marks': widget.marks}))
                      : ListView.separated(
                          itemCount: items.length,
                          separatorBuilder: (_, __) => const Divider(height: 1),
                          itemBuilder: (context, i) => _tile(context, items[i], onPaper.contains(items[i].id)),
                        ),
        ),
      ]),
    );
  }

  Widget _tile(BuildContext context, BankItem q, bool alreadyOn) {
    final theme = Theme.of(context);
    final usable = q.hasAnswerKey && !alreadyOn;
    final status = alreadyOn
        ? tr('Already on this paper')
        : q.hasAnswerKey
            ? tr('Has answer key')
            : tr("No answer key -- can't be used");
    return ListTile(
      enabled: usable,
      minVerticalPadding: 10,
      title: Text(q.stem, maxLines: 4, overflow: TextOverflow.ellipsis),
      subtitle: Text('${marksText(q.marks)} · $status',
          style: TextStyle(color: q.hasAnswerKey ? null : theme.colorScheme.error)),
      trailing: usable ? Icon(Icons.add_circle_outline, semanticLabel: tr('Use this question')) : null,
      onTap: usable ? () => Navigator.of(context).pop(q.id) : null,
    );
  }

  Widget _message(BuildContext context, String text, {bool retry = false}) => Padding(
        padding: const EdgeInsets.all(24),
        child: Column(children: [
          Text(text, textAlign: TextAlign.center),
          if (retry) TextButton.icon(onPressed: _load, icon: const Icon(Icons.refresh), label: Text(tr('Try again'))),
        ]),
      );
}
