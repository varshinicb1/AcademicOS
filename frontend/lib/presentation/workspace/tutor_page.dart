import 'package:flutter/material.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'notice.dart';
import 'ops_api.dart';
import 'strings.dart';

/// The subjects a student may ask about; the server answers only from the class's reviewed bank
/// for the subject, so a subject it has no questions for is declined, never guessed (TUT-1).
const tutorSubjects = ['Mathematics', 'Science', 'Social Science', 'English', 'Hindi'];

/// Ask the tutor (TUT-1): a doubt, answered step by step from the class's own reviewed material.
/// Every doubt is visible to the teacher; the page says so before the student types.
class TutorPage extends StatefulWidget {
  const TutorPage({super.key});

  @override
  State<TutorPage> createState() => _TutorPageState();
}

class _TutorPageState extends State<TutorPage> {
  List<Map<String, dynamic>>? _history;
  String? _error;
  String _subject = tutorSubjects[1];
  final _question = TextEditingController();
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _question.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final rows = await Ops.list('/my-tutor');
      if (mounted) setState(() => _history = rows.reversed.toList());
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _ask() async {
    final text = _question.text.trim();
    if (text.length < 3 || _busy) return;
    setState(() => _busy = true);
    try {
      final a = await Ops.send('POST', '/my-tutor/ask', body: {'subject': _subject, 'question': text},
          label: 'Tutor question');
      _question.clear();
      if (mounted) setState(() => _history = [...?_history, Map<String, dynamic>.from(a as Map)]);
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final history = _history;
    return Scaffold(
      appBar: AppBar(title: Text(tr('Ask the tutor'))),
      body: SafeArea(
        child: Column(children: [
          Expanded(
            child: history == null
                ? (_error != null ? ErrorDisplay(message: _error!, onRetry: () { setState(() => _error = null); _load(); }) : const LoadingIndicator())
                : Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 720),
                      child: ListView(padding: const EdgeInsets.all(16), children: [
                        Notice(
                          kind: NoticeKind.info,
                          title: tr('Answers come from your class material'),
                          lines: [
                            tr('If it is not in your class material, the tutor will say so instead of guessing.'),
                            tr('Your teacher can see what you ask.'),
                          ],
                        ),
                        const SizedBox(height: 16),
                        if (history.isEmpty)
                          Padding(
                            padding: const EdgeInsets.symmetric(vertical: 24),
                            child: Text(tr('Pick a subject and ask your doubt below.'),
                                textAlign: TextAlign.center, style: Theme.of(context).textTheme.bodyMedium),
                          ),
                        for (final e in history) _Exchange(e),
                      ]),
                    ),
                  ),
          ),
          if (_error == null && history != null)
          Material(
            elevation: 2,
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 720),
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    SizedBox(
                      height: 40,
                      child: ListView(scrollDirection: Axis.horizontal, children: [
                        for (final s in tutorSubjects)
                          Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: ChoiceChip(
                              key: ValueKey('tutor-subject-$s'),
                              label: Text(tr(s)),
                              selected: _subject == s,
                              onSelected: (_) => setState(() => _subject = s),
                            ),
                          ),
                      ]),
                    ),
                    const SizedBox(height: 8),
                    Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                      Expanded(
                        child: TextField(
                          key: const ValueKey('tutor-question'),
                          controller: _question,
                          minLines: 1,
                          maxLines: 4,
                          maxLength: 600,
                          textInputAction: TextInputAction.newline,
                          decoration: InputDecoration(hintText: tr('Type your doubt'), counterText: ''),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        key: const ValueKey('tutor-send'),
                        tooltip: tr('Ask'),
                        onPressed: _busy ? null : _ask,
                        icon: _busy
                            ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                            : const Icon(Icons.send),
                      ),
                    ]),
                  ]),
                ),
              ),
            ),
          ),
        ]),
      ),
    );
  }
}

/// One doubt and its reply: the question on the right, the answer under it with the class material
/// it came from, or a plain note when the tutor would not guess, or a caring card when a child
/// wrote about being unsafe.
class _Exchange extends StatelessWidget {
  final Map<String, dynamic> e;
  const _Exchange(this.e);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final outcome = e['outcome'] as String? ?? '';
    final sources = (e['sources'] as List? ?? const []).cast<Map>();
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Align(
          alignment: Alignment.centerRight,
          child: Container(
            constraints: const BoxConstraints(maxWidth: 520),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
                color: theme.colorScheme.primaryContainer, borderRadius: BorderRadius.circular(12)),
            child: Text('${e['question']}', style: TextStyle(color: theme.colorScheme.onPrimaryContainer)),
          ),
        ),
        const SizedBox(height: 8),
        if (outcome == 'declined_safety')
          Notice(kind: NoticeKind.success, title: tr('You are not alone'), lines: ['${e['answer']}'])
        else if (outcome == 'declined_ungrounded')
          Notice(kind: NoticeKind.warning, title: tr('Not in your class material'), lines: ['${e['answer']}'])
        else
          AppCard(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              SelectableText('${e['answer']}'),
              if (sources.isNotEmpty) ...[
                const SizedBox(height: 12),
                Text(tr('From your class material'), style: theme.textTheme.labelMedium),
                const SizedBox(height: 4),
                for (final s in sources)
                  Text('${s['stem']}', maxLines: 2, overflow: TextOverflow.ellipsis, style: theme.textTheme.bodySmall),
              ],
            ]),
          ),
      ]),
    );
  }
}
