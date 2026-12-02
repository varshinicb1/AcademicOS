import 'dart:io';

import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';
import 'package:go_router/go_router.dart';
import 'package:printing/printing.dart';

import '../../../core/local_engine/local_report_card.dart';
import '../../../core/local_engine/local_report_card_pdf_export.dart';
import '../../../core/local_engine/local_store.dart';
import '../../../data/datasources/api/consent_api.dart';
import '../../../data/datasources/api/pillar_api.dart';
import '../../shared/widgets/common_widgets.dart';
import '../../shared/widgets/shell.dart';
import 'package:academicos/core/theme/app_theme.dart';
import '../../workspace/strings.dart';

/// Real class roster -- was a dead `() {}` button before this. Lists every
/// student with real mastery evidence (LocalStore.allStudentIdsWithMastery,
/// the same real data source Mastery's picker now uses) and their real
/// overall mastery percentage, tapping through to their full Mastery view.
class ClassesPage extends StatefulWidget {
  const ClassesPage({super.key});

  @override
  State<ClassesPage> createState() => _ClassesPageState();
}

class _ClassesPageState extends State<ClassesPage> {
  late Future<List<(String id, String name, StudentMastery? mastery, String? fetchError)>> _future;

  @override
  void initState() {
    super.initState();
    _future = _loadRoster();
  }

  // Real bug found by audit: a fetch failure (network error on the
  // server-connected build -- knowledge() never throws offline, it returns
  // a zeroed StudentMastery for a genuinely un-evaluated student) used to
  // be swallowed and shown identically to "no mastery data yet". A teacher
  // scrolling the roster during a network hiccup saw some students silently
  // marked "no data" with no way to tell that from a real absence of data.
  //
  // Real gap found in front of a real school demo: the roster only ever
  // listed students with mastery evidence (allStudentIdsWithMastery) --
  // there was no way to add a student before their first evaluation, so a
  // teacher trying to add their own real class saw nowhere to do it.
  // allNamedStudentIds() includes every student who has a name on file,
  // evaluated or not, so a freshly-added student shows up immediately.
  Future<List<(String id, String name, StudentMastery? mastery, String? fetchError)>> _loadRoster() async {
    final ids = LocalStore.instance.allNamedStudentIds()..sort();
    final api = GetIt.I<PillarApi>();
    final rows = <(String, String, StudentMastery?, String?)>[];
    for (final id in ids) {
      StudentMastery? m;
      String? fetchError;
      try {
        m = await api.knowledge(id);
      } catch (e) {
        m = null;
        fetchError = serverErrorMessage(e);
      }
      rows.add((id, LocalStore.instance.studentName(id), m, fetchError));
    }
    return rows;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(leading: shellLeading(context), title: Text(tr('Classes'))),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _addStudent(context),
        icon: const Icon(Icons.person_add_alt_1),
        label: Text(tr('Add student')),
      ),
      body: FutureBuilder<List<(String, String, StudentMastery?, String?)>>(
        future: _future,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) {
            return LoadingIndicator(message: tr('Loading roster…'));
          }
          if (snap.hasError) {
            // A failed roster read is not "No students yet" (Task 802).
            return ErrorDisplay(
              message: trf('Could not load the roster: {error}', {'error': serverErrorMessage(snap.error!)}),
              onRetry: () => setState(() { _future = _loadRoster(); }),
            );
          }
          final roster = snap.data ?? const [];
          if (roster.isEmpty) {
            return EmptyState(
              icon: Icons.groups_outlined,
              title: tr('No students yet'),
              message: tr('Add your class roster, or students appear here automatically once you evaluate their first answer sheet.'),
              actionLabel: tr('Add student'),
              onAction: () => _addStudent(context),
            );
          }
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Text(trf('Class X — {n} student{n2}', {'n': roster.length, 'n2': roster.length == 1 ? '' : 's'}),
                  style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              Text(tr('Real mastery from every evaluated answer sheet, not a placeholder.'),
                  style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
              const SizedBox(height: 16),
              for (final (id, name, mastery, fetchError) in roster)
                AppCard(
                  onTap: () => context.push('/analytics/mastery', extra: {'studentId': id}),
                  child: Row(
                    children: [
                      CircleAvatar(
                        backgroundColor: theme.colorScheme.secondaryContainer,
                        child: Text(name.isNotEmpty ? name[0].toUpperCase() : '?',
                            style: TextStyle(color: theme.colorScheme.onSecondaryContainer, fontWeight: FontWeight.w700)),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(name, style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
                            Text(id, style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant)),
                          ],
                        ),
                      ),
                      if (mastery != null && mastery.concepts.isEmpty)
                        // A real 0% here (mastery != null, no concepts at
                        // all) means genuinely never evaluated, not "failing"
                        // -- a red "0% mastery" badge for a freshly-added
                        // student reads as broken/alarming for no reason.
                        ChipTag(label: tr('not yet evaluated'), color: AppColors.neutral)
                      else if (mastery != null)
                        ChipTag(
                          label: trf('{round}% mastery', {'round': (mastery.overallMastery * 100).round()}),
                          color: mastery.overallMastery < 0.4
                              ? AppColors.danger
                              : (mastery.overallMastery < 0.7 ? AppColors.warning : AppColors.success),
                        )
                      else if (fetchError != null)
                        Tooltip(
                          message: fetchError,
                          child: ChipTag(label: tr("couldn't load"), color: AppColors.warning),
                        )
                      else
                        ChipTag(label: tr('no data')),
                      const SizedBox(width: 4),
                      if (!LocalStore.instance.isDemoStudent(id))
                        IconButton(
                          tooltip: LocalStore.instance.hasConsent(id)
                              ? tr('Parental consent on file')
                              : tr('Parental consent required — tap to record'),
                          icon: Icon(
                            LocalStore.instance.hasConsent(id) ? Icons.verified_user : Icons.privacy_tip_outlined,
                            color: LocalStore.instance.hasConsent(id) ? AppColors.success : AppColors.warning,
                          ),
                          onPressed: () => _recordConsent(context, id, name),
                        ),
                      IconButton(
                        tooltip: tr('Report card'),
                        icon: const Icon(Icons.description_outlined),
                        onPressed: () => _showReportCard(context, id, name),
                      ),
                    ],
                  ),
                ),
            ],
          );
        },
      ),
    );
  }

  // Real gap found in front of a real school demo: there was no way to add
  // a real student to the roster at all -- only students who'd already
  // been evaluated ever appeared. Persists via the same LocalStore.
  // setStudentName every other real screen (Mastery, Scan & Grade) already
  // reads from, so an added student is immediately usable everywhere, not
  // just here.
  Future<void> _addStudent(BuildContext context) async {
    final nameController = TextEditingController();
    final rollController = TextEditingController();
    final formKey = GlobalKey<FormState>();

    final added = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(tr('Add student')),
        content: Form(
          key: formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextFormField(
                controller: nameController,
                autofocus: true,
                decoration: InputDecoration(labelText: tr('Student name *')),
                validator: (v) => (v == null || v.trim().isEmpty) ? tr('Required') : null,
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: rollController,
                decoration: InputDecoration(
                  labelText: tr('Roll no. / ID (optional)'),
                  helperText: tr('Leave blank to generate one automatically'),
                ),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: Text(tr('Cancel'))),
          FilledButton(
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(dialogContext, true);
            },
            child: Text(tr('Add')),
          ),
        ],
      ),
    );

    if (added != true) return;
    final roll = rollController.text.trim();
    final studentId = roll.isNotEmpty ? roll : 'stu_${DateTime.now().millisecondsSinceEpoch}';
    LocalStore.instance.setStudentName(studentId, nameController.text.trim());

    if (!context.mounted) return;
    setState(() {
      _future = _loadRoster();
    });
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(trf('{trim} added to the roster', {'trim': nameController.text.trim()}))));
  }

  // DPDP Act 2023: every CBSE student is a minor, and this is the point real
  // student data (name + real evaluated marks) actually leaves the device as
  // a document. Demo students are exempt -- they're synthetic, not real
  // children -- but a real student without a recorded consent step is
  // blocked here rather than silently exported, matching the same
  // mandatory-flag-before-write pattern already used for document ingestion
  // (see docs/compliance.md's "New ingestion source" checklist item).
  Future<void> _recordConsent(BuildContext context, String studentId, String studentName) async {
    final existing = LocalStore.instance.getConsent(studentId);
    final guardianController = TextEditingController(text: existing?['guardianName'] as String? ?? '');
    final methodController = TextEditingController(text: existing?['method'] as String? ?? '');
    final formKey = GlobalKey<FormState>();

    final recorded = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(trf('Parental consent — {studentName}', {'studentName': studentName})),
        content: Form(
          key: formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                tr('Record that a real, verifiable consent step already happened outside this app (a signed admission-form clause naming this specific use, or a confirmed call/message to the parent/guardian) — this screen logs the record, it does not itself verify consent.'),
                style: const TextStyle(fontSize: 12.5),
              ),
              const SizedBox(height: 14),
              TextFormField(
                controller: guardianController,
                decoration: InputDecoration(labelText: tr('Parent/guardian name *')),
                validator: (v) => (v == null || v.trim().isEmpty) ? tr('Required') : null,
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: methodController,
                decoration: InputDecoration(
                  labelText: tr('How consent was obtained *'),
                  helperText: tr('e.g. "Signed admission form, clause 4" or "Phone call, 12 Aug"'),
                ),
                validator: (v) => (v == null || v.trim().isEmpty) ? tr('Required') : null,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: Text(tr('Cancel'))),
          FilledButton(
            onPressed: () {
              if (formKey.currentState!.validate()) Navigator.pop(dialogContext, true);
            },
            child: Text(tr('Record consent')),
          ),
        ],
      ),
    );

    if (recorded != true) return;
    final guardianName = guardianController.text.trim();
    final method = methodController.text.trim();

    // Online, the server's consent record is the one grading checks (409
    // "no recorded parental consent" otherwise). This call used to be
    // fire-and-forget (`.ignore()` inside an empty catch): a failed save
    // still showed "Consent recorded" and a green shield, and the teacher
    // found out only when grading refused the student (Task 802 audit). The
    // shield now turns green only once the server has it. The offline build
    // has no server; its on-device record is the only one.
    const offline = bool.fromEnvironment('ACADEMICOS_OFFLINE', defaultValue: false);
    if (!offline && GetIt.I.isRegistered<ConsentApi>()) {
      try {
        await GetIt.I<ConsentApi>().recordConsent(
          studentId: studentId,
          guardianName: guardianName,
          method: method,
        );
      } catch (e) {
        if (!context.mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
            content: Text(trf('Consent for {studentName} was not saved: {e}. Grading stays blocked until it is -- try again.', {'studentName': studentName, 'e': serverErrorMessage(e)}))));
        return;
      }
    }
    LocalStore.instance.setConsent(
      studentId,
      method: method,
      guardianName: guardianName,
    );

    if (!context.mounted) return;
    setState(() {});
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(trf('Consent recorded for {studentName}', {'studentName': studentName}))));
  }

  // Real report-card generation -- was a requested feature never built.
  // Aggregates this student's actual evaluated assessments and mastery
  // record (LocalReportCardService, no invented data) into a real PDF the
  // teacher can view immediately.
  Future<void> _showReportCard(BuildContext context, String studentId, String studentName) async {
    if (!LocalStore.instance.isDemoStudent(studentId) && !LocalStore.instance.hasConsent(studentId)) {
      final proceed = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: Text(tr('Parental consent required')),
          content: Text(
            trf('No recorded parental consent for {studentName}. This report contains real, identifiable student data — record consent first (the shield icon on their row) before exporting it.', {'studentName': studentName}),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: Text(tr('Cancel'))),
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text(tr('Record consent now')),
            ),
          ],
        ),
      );
      if (proceed == true && context.mounted) {
        await _recordConsent(context, studentId, studentName);
      }
      return;
    }
    if (!context.mounted) return;
    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (_) => const Center(child: CircularProgressIndicator()),
    );
    try {
      final data = LocalReportCardService.generate(studentId);
      final path = await LocalReportCardPdfExporter.export(data);
      if (!context.mounted) return;
      Navigator.of(context, rootNavigator: true).pop(); // close loading dialog
      await Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => Scaffold(
          appBar: AppBar(title: Text(trf('Report Card — {studentName}', {'studentName': data.studentName}))),
          body: PdfPreview(build: (format) => File(path).readAsBytes()),
        ),
      ));
    } catch (e) {
      if (!context.mounted) return;
      Navigator.of(context, rootNavigator: true).pop();
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(trf('Could not generate report card: {e}', {'e': serverErrorMessage(e)}))));
    }
  }
}
