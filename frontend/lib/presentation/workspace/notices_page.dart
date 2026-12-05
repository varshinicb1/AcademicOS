import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../core/session/current_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'dashboard_card.dart' show friendlyDate;
import 'grade_label.dart';
import 'ops_api.dart';
import 'strings.dart';
import 'syllabus_shared.dart' show newOpId;

/// School notices (NOTICE-1): the principal writes a circular, chooses who gets it (parents, students, staff or
/// everyone; or one class) and sends it. It reaches each person's inbox, and parents who agreed also by SMS or
/// WhatsApp. The same send twice (a double tap, a retry) notifies once: one opId per composed notice.
class NoticesPage extends StatefulWidget {
  const NoticesPage({super.key});

  @override
  State<NoticesPage> createState() => _NoticesPageState();
}

class _NoticesPageState extends State<NoticesPage> {
  final _title = TextEditingController();
  final _body = TextEditingController();
  final _titleHi = TextEditingController();
  final _bodyHi = TextEditingController();
  String _audience = 'parents';
  String? _sectionId;
  String _opId = newOpId();
  List<Map<String, dynamic>> _sections = const [];
  List<Map<String, dynamic>>? _sent;
  String? _error, _sendError;
  bool _sending = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _title.dispose();
    _body.dispose();
    _titleHi.dispose();
    _bodyHi.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final years = await Ops.list('/curriculum/academic-years', query: {'school_id': CurrentSession.schoolId});
      years.sort((a, b) => (a['startDate'] as String).compareTo(b['startDate'] as String));
      final sections = years.isEmpty ? <Map<String, dynamic>>[] : await Ops.list('/curriculum/academic-years/${years.last['id']}/sections');
      final sent = await Ops.list('/notices');
      if (mounted) setState(() { _sections = sections; _sent = sent; });
    } catch (e) {
      if (mounted) setState(() => _error = serverErrorMessage(e));
    }
  }

  Future<void> _send() async {
    if (_title.text.trim().isEmpty || _body.text.trim().isEmpty) {
      setState(() => _sendError = tr('Write a title and the notice itself first.'));
      return;
    }
    setState(() { _sending = true; _sendError = null; });
    try {
      await Ops.post('/notices', body: {
        'opId': _opId,
        'title': _title.text.trim(),
        'body': _body.text.trim(),
        'titleHi': _titleHi.text.trim(),
        'bodyHi': _bodyHi.text.trim(),
        'audience': _audience,
        if (_sectionId != null) 'sectionId': _sectionId,
      });
      if (!mounted) return;
      _title.clear(); _body.clear(); _titleHi.clear(); _bodyHi.clear();
      _opId = newOpId();
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr('Notice sent'))));
      await _load();
    } catch (e) {
      // The opId is kept: Send again after a dropped connection notifies nobody twice.
      if (mounted) setState(() => _sendError = serverErrorMessage(e));
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  String _audienceLabel(String a) => switch (a) {
        'parents' => tr('Parents'),
        'students' => tr('Students'),
        'staff' => tr('Staff'),
        _ => tr('Everyone'),
      };

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final sent = _sent;
    final classOk = _audience == 'parents' || _audience == 'students';
    return Scaffold(
      appBar: AppBar(title: Text(tr('Notices'))),
      body: _error != null
          ? ErrorDisplay(message: _error!, onRetry: _load)
          : sent == null
              ? const LoadingIndicator()
              : ListView(padding: const EdgeInsets.all(16), children: [
                  Text(tr('A notice reaches each person\'s inbox. Parents who agreed also get it by SMS or WhatsApp.'),
                      style: theme.textTheme.bodySmall),
                  const Gap(12),
                  TextField(
                    key: const ValueKey('notice-title'),
                    controller: _title,
                    maxLength: 120,
                    decoration: InputDecoration(labelText: tr('Title'), border: const OutlineInputBorder()),
                  ),
                  const Gap(8),
                  TextField(
                    key: const ValueKey('notice-body'),
                    controller: _body,
                    maxLines: 4,
                    maxLength: 600,
                    decoration: InputDecoration(labelText: tr('Notice'), border: const OutlineInputBorder()),
                  ),
                  ExpansionTile(
                    title: Text(tr('Hindi copy (optional)')),
                    children: [
                      TextField(controller: _titleHi, maxLength: 120,
                          decoration: InputDecoration(labelText: tr('Title in Hindi'), border: const OutlineInputBorder())),
                      const Gap(8),
                      TextField(controller: _bodyHi, maxLines: 3, maxLength: 600,
                          decoration: InputDecoration(labelText: tr('Notice in Hindi'), border: const OutlineInputBorder())),
                    ],
                  ),
                  const Gap(8),
                  DropdownButtonFormField<String>(
                    key: const ValueKey('notice-audience'),
                    initialValue: _audience,
                    decoration: InputDecoration(labelText: tr('Send to'), border: const OutlineInputBorder()),
                    items: [for (final a in const ['parents', 'students', 'staff', 'everyone'])
                      DropdownMenuItem(value: a, child: Text(_audienceLabel(a)))],
                    onChanged: (v) => setState(() {
                      _audience = v ?? 'parents';
                      if (!(_audience == 'parents' || _audience == 'students')) _sectionId = null;
                    }),
                  ),
                  if (classOk) ...[
                    const Gap(8),
                    DropdownButtonFormField<String?>(
                      key: const ValueKey('notice-class'),
                      initialValue: _sectionId,
                      decoration: InputDecoration(labelText: tr('Class'), border: const OutlineInputBorder()),
                      items: [
                        DropdownMenuItem(value: null, child: Text(tr('Whole school'))),
                        for (final s in _sections)
                          DropdownMenuItem(value: s['id'] as String,
                              child: Text(sectionLabel(s['gradeNumber'] as int, '${s['name']}'))),
                      ],
                      onChanged: (v) => setState(() => _sectionId = v),
                    ),
                  ],
                  if (_sendError != null) ...[
                    const Gap(8),
                    Text(_sendError!, style: TextStyle(color: theme.colorScheme.error)),
                  ],
                  const Gap(12),
                  FilledButton.icon(
                    key: const ValueKey('notice-send'),
                    onPressed: _sending ? null : _send,
                    icon: const Icon(Icons.send_outlined),
                    label: Text(tr('Send notice')),
                  ),
                  const Gap(24),
                  Text(tr('Sent notices'), style: theme.textTheme.titleMedium),
                  const Gap(8),
                  if (sent.isEmpty) EmptyNote(tr('No notices sent yet.'), icon: Icons.campaign_outlined),
                  for (final n in sent)
                    AppCard(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(n['title'] as String, style: theme.textTheme.titleSmall),
                        const Gap(2),
                        Text(n['body'] as String),
                        const Gap(4),
                        Text(trf('{who}, {count} people, {date}', {
                          'who': _audienceLabel(n['audience'] as String),
                          'count': n['recipients'],
                          'date': friendlyDate((n['createdAt'] as String).substring(0, 10)),
                        }), style: theme.textTheme.bodySmall),
                      ]),
                    ),
                ]),
    );
  }
}
