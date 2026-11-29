import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import '../shared/widgets/shell.dart';
import 'notice.dart';
import 'ops_api.dart';
import 'strings.dart';
import 'syllabus_shared.dart';

/// A student's own class syllabus (MS-16, MS-17): `/school/my-syllabus-progress`.
class MySyllabusProgressPage extends StatelessWidget {
  const MySyllabusProgressPage({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: destinationAppBar(context, title: Text(tr('Syllabus'))),
        body: const ClassSyllabusView(),
      );
}

/// What a class has been taught, subject by subject, and the exam syllabus
/// the school has locked for it. A student sees their own class (no
/// [studentId]); a parent, the child named by [studentId]. This is the
/// class's completion, never the child's mastery, and it says so. Only
/// locked scopes are shown: a draft is the school's working copy.
class ClassSyllabusView extends StatefulWidget {
  final String? studentId;
  const ClassSyllabusView({super.key, this.studentId});

  @override
  State<ClassSyllabusView> createState() => _ClassSyllabusViewState();
}

class _ClassSyllabusViewState extends State<ClassSyllabusView> {
  late Future<Map<String, dynamic>> _tracker = _load();

  Future<Map<String, dynamic>> _load() => Ops.map('$syllabusBase/class-tracker',
      query: widget.studentId == null ? null : {'studentId': widget.studentId});

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Map<String, dynamic>>(
      future: _tracker,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) return const LoadingIndicator();
        if (snap.hasError) {
          return ErrorDisplay(message: serverErrorMessage(snap.error!),
              onRetry: () => setState(() { _tracker = _load(); }));
        }
        final t = snap.data!;
        final theme = Theme.of(context);
        final books = [for (final b in (t['books'] as List? ?? const [])) Map<String, dynamic>.from(b as Map)];
        final names = <String, String>{
          for (final b in books)
            for (final c in (b['chapters'] as List? ?? const [])) '${(c as Map)['chapterId']}': '${c['name']}',
        };
        final scopes = [
          for (final l in (t['lockedScopes'] as List? ?? const []))
            if ((l as Map)['status'] == 'locked') Map<String, dynamic>.from(l),
        ];
        return ListView(padding: const EdgeInsets.all(16), children: [
          Notice(
            key: const ValueKey('tracker-measure'),
            kind: NoticeKind.info,
            title: widget.studentId == null
                ? tr('Class completion: what the class has been taught, not what you have mastered')
                : tr('Class completion: what the class has been taught, not what your child has mastered'),
          ),
          const Gap(16),
          if (books.isEmpty)
            Text(tr('The school has not set up this class\'s books yet.'))
          else
            for (final b in books) _BookCard(book: b),
          const Gap(16),
          Text(tr('Exam syllabus'), style: theme.textTheme.titleMedium),
          const Gap(8),
          if (scopes.isEmpty)
            Text(tr('No exam syllabus has been published for this class yet.'), key: const ValueKey('tracker-no-scopes'))
          else
            for (final s in scopes) ExamScopeCard(scope: s, chapterNames: names),
        ]);
      },
    );
  }
}

class _BookCard extends StatelessWidget {
  final Map<String, dynamic> book;
  const _BookCard({required this.book});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final percent = (book['percent'] as num?)?.toInt() ?? 0;
    final chapters = [for (final c in (book['chapters'] as List? ?? const [])) Map<String, dynamic>.from(c as Map)];
    return AppCard(
      key: ValueKey('tracker-book-${book['bookId']}'),
      padding: EdgeInsets.zero,
      child: ExpansionTile(
        shape: const Border(),
        title: Text('${book['subject']}', style: theme.textTheme.titleSmall),
        subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Gap(4),
          Text(trf('{p}% taught', {'p': percent}), key: ValueKey('tracker-percent-${book['bookId']}')),
          const Gap(4),
          LinearProgressIndicator(value: percent / 100),
        ]),
        children: [
          if (chapters.isEmpty)
            Padding(padding: const EdgeInsets.all(16), child: Text(tr('This book has no chapters yet.'))),
          for (final c in chapters)
            ListTile(
              dense: true,
              title: Text('${c['name']}'),
              subtitle: Text(trf('{done} of {total} done', {'done': c['completed'], 'total': c['subtopics']})),
              trailing: ChapterStatusChip(status: '${c['status']}'),
            ),
        ],
      ),
    );
  }
}
