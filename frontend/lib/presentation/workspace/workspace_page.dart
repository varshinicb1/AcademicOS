import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/session/current_session.dart';
import '../../core/session/owner_session.dart';
import '../../data/datasources/api/api_error.dart';
import '../shared/widgets/common_widgets.dart';
import 'dashboard_card.dart';
import 'setup_checklist.dart';
import 'young_home.dart';
import 'ops_api.dart';
import 'profiles.dart';
import '../../core/theme/motion.dart';
import 'strings.dart';
import '../shared/widgets/shell.dart';

/// The school workspace: every day-to-day tool for the signed-in role on one
/// page -- homework, progress, cover, exams, parents, notifications and the
/// principal's admin tools. Each tile opens its own page under /school.
class WorkspacePage extends StatefulWidget {
  const WorkspacePage({super.key});

  @override
  State<WorkspacePage> createState() => _WorkspacePageState();
}

typedef _Tile = ({IconData icon, String title, String subtitle, String path});

/// The paths of a role's workspace tiles. A test holds each one to the router's role guard:
/// the student's My fees tile was listed and the guard sent it back home.
@visibleForTesting
List<String> workspaceTilePaths(String role, {Set<String> caps = const {}}) =>
    [for (final t in _tilesFor(role, caps)) t.path];

/// Each role's tiles. [caps] are the admin areas the principal gave a teacher (M1.4).
List<_Tile> _tilesFor(String role, Set<String> caps) {
  final inbox = (icon: Icons.notifications_outlined, title: tr('Notifications'), subtitle: tr('Your inbox, quiet hours and alerts'), path: '/school/inbox');
  switch (role) {
    case 'student':
      return [
        (icon: Icons.today_outlined, title: tr('Today'), subtitle: tr('Your periods, homework due and the next exam'), path: '/school/today'),
        (icon: Icons.calendar_view_week_outlined, title: tr('My week'), subtitle: tr('The timetable, with times'), path: '/school/week'),
        (icon: Icons.assignment_outlined, title: tr('My homework'), subtitle: tr('Due work, answers and marks'), path: '/school/my-homework'),
        (icon: Icons.insights_outlined, title: tr('My progress'), subtitle: tr('Subjects, chapters and what to revise'), path: '/school/my-learning'),
        (icon: Icons.event_note_outlined, title: tr('My exams'), subtitle: tr('Your datesheet'), path: '/school/my-exams'),
        (icon: Icons.grading_outlined, title: tr('My report card'), subtitle: tr('This term\'s marks by subject'), path: '/school/my-report-card'),
        (icon: Icons.emoji_objects_outlined, title: tr('Progress card'), subtitle: tr('Skills this term, and your own view'), path: '/school/my-hpc'),
        (icon: Icons.how_to_reg_outlined, title: tr('My attendance'), subtitle: tr('Days attended, and days away or late'), path: '/school/my-attendance'),
        (icon: Icons.menu_book_outlined, title: tr('Class syllabus'), subtitle: tr('What your class has been taught, and the exam syllabus'), path: '/school/my-syllabus-progress'),
        (icon: Icons.receipt_long_outlined, title: tr('My fees'), subtitle: tr('What is paid and still to pay'), path: '/school/my-fees'),
        inbox,
      ];
    case 'parent':
      return [
        (icon: Icons.family_restroom_outlined, title: tr('My children'), subtitle: tr('Timetable, homework, progress and consent'), path: '/school/family'),
        (icon: Icons.forum_outlined, title: tr('Messages'), subtitle: tr("Write to your child's teachers"), path: '/school/messages'),
        inbox,
      ];
    case 'principal':
      return [
        (icon: Icons.library_books_outlined, title: tr('Question bank'), subtitle: tr('Coverage by chapter and topic; review answers'), path: '/school/question-bank'),
        (icon: Icons.assessment_outlined, title: tr('Term report'), subtitle: tr('The term by class, section and subject; Excel or PDF'), path: '/school/term-report'),
        (icon: Icons.how_to_reg_outlined, title: tr('Attendance & cover'), subtitle: tr('Mark absences, leave and substitutions'), path: '/school/cover'),
        (icon: Icons.restore_outlined, title: tr('Periods owed'), subtitle: tr('Make up or waive lost periods; close a day at short notice'), path: '/school/periods-owed'),
        (icon: Icons.assignment_outlined, title: tr('Homework'), subtitle: tr('Set, mark and follow up'), path: '/school/homework'),
        (icon: Icons.insights_outlined, title: tr('Class progress'), subtitle: tr('Mastery by section and chapter'), path: '/school/class-progress'),
        (icon: Icons.fact_check_outlined, title: tr('Class register'), subtitle: tr("Students' attendance for any class"), path: '/school/attendance'),
        (icon: Icons.forum_outlined, title: tr('Messages'), subtitle: tr('Conversations with parents'), path: '/school/messages'),
        (icon: Icons.table_chart_outlined, title: tr('Timetable'), subtitle: tr('Allocations, rooms, the bell; generate and publish'), path: '/school/timetable'),
        (icon: Icons.menu_book_outlined, title: tr('Lesson plans'), subtitle: tr("Date each section's lessons from its book and timetable"), path: '/school/lesson-plans'),
        (icon: Icons.date_range_outlined, title: tr('Macro calendar'), subtitle: tr("The year month by month, and each section's plan on it"), path: '/school/macro-calendar'),
        (icon: Icons.donut_small_outlined, title: tr('Syllabus coverage'), subtitle: tr('What every class has been taught, against the plan'), path: '/school/coverage'),
        (icon: Icons.rule_folder_outlined, title: tr('Exam syllabus'), subtitle: tr('Which chapters each exam covers; lock and publish'), path: '/school/exam-syllabus'),
        (icon: Icons.tune_outlined, title: tr('Planning settings'), subtitle: tr('The week and each subject\'s periods the year plan uses'), path: '/school/planning-settings'),
        (icon: Icons.badge_outlined, title: tr('School profile'), subtitle: tr('The name and logo printed on papers'), path: '/school/school-profile'),
        (icon: Icons.grading_outlined, title: tr('Report cards'), subtitle: tr('A term\'s marks for a section, as a PDF'), path: '/school/report-cards'),
        (icon: Icons.how_to_reg_outlined, title: tr('Admission enquiries'), subtitle: tr('Families asking for a seat, and who to call today'), path: '/school/admissions'),
        (icon: Icons.campaign_outlined, title: tr('Notices'), subtitle: tr('Send a circular to parents, students or staff'), path: '/school/notices'),
        (icon: Icons.receipt_long_outlined, title: tr('Fees'), subtitle: tr('Fees per class, payments and dues'), path: '/school/fees'),
        (icon: Icons.table_rows_outlined, title: tr('Fee set-up'), subtitle: tr('Fee master, dues carried over, fee report'), path: '/school/fee-tools'),
        (icon: Icons.payments_outlined, title: tr('Payroll'), subtitle: tr('Staff pay: prepare, approve, pay'), path: '/school/payroll'),
        (icon: Icons.privacy_tip_outlined, title: tr('Privacy'), subtitle: tr('Data requests and incidents, with deadlines'), path: '/school/privacy'),
        (icon: Icons.fact_check_outlined, title: tr('Census and APAAR readiness'), subtitle: tr('What is missing before the forms are filled'), path: '/school/readiness'),
        (icon: Icons.emoji_objects_outlined, title: tr('Holistic Progress Card'), subtitle: tr('Competencies by student, for the term'), path: '/school/hpc'),
        (icon: Icons.workspace_premium_outlined, title: tr('Certificates'), subtitle: tr('Bonafide and report cards with a verification code'), path: '/school/documents'),
        (icon: Icons.qr_code_2_outlined, title: tr('UPI fees'), subtitle: tr('Check payments parents made by UPI'), path: '/school/upi'),
        (icon: Icons.event_note_outlined, title: tr('Exams'), subtitle: tr('Datesheets and invigilation'), path: '/school/exams'),
        (icon: Icons.rate_review_outlined, title: tr('Paper reviews'), subtitle: tr('Papers waiting for review or approval'), path: '/school/reviews'),
        (icon: Icons.upload_file_outlined, title: tr('Import & export'), subtitle: tr('Sections, people, allocations, holidays'), path: '/school/import'),
        (icon: Icons.admin_panel_settings_outlined, title: tr('Staff permissions'), subtitle: tr('Make a teacher an admin for one area'), path: '/school/grants'),
        inbox,
      ];
    default:
      // A teacher the principal made an admin sees those tools too (M1.4).
      return [
        if (caps.contains('leave'))
          (icon: Icons.how_to_reg_outlined, title: tr('Attendance & cover'), subtitle: tr('You manage leave and cover'), path: '/school/cover'),
        if (caps.contains('leave'))
          (icon: Icons.restore_outlined, title: tr('Periods owed'), subtitle: tr('Make up or waive lost periods'), path: '/school/periods-owed'),
        if (caps.contains('exams'))
          (icon: Icons.event_note_outlined, title: tr('Exams'), subtitle: tr('You manage exam planning'), path: '/school/exams'),
        if (caps.contains('exams'))
          (icon: Icons.rule_folder_outlined, title: tr('Exam syllabus'), subtitle: tr('Which chapters each exam covers; lock and publish'), path: '/school/exam-syllabus'),
        if (caps.contains('timetable'))
          (icon: Icons.table_chart_outlined, title: tr('Timetable'), subtitle: tr('You manage the timetable'), path: '/school/timetable'),
        if (caps.contains('timetable'))
          (icon: Icons.menu_book_outlined, title: tr('Lesson plans'), subtitle: tr("Date each section's lessons from its book and timetable"), path: '/school/lesson-plans'),
        if (caps.contains('users'))
          (icon: Icons.upload_file_outlined, title: tr('Import & export'), subtitle: tr('You manage people'), path: '/school/import'),
        if (caps.contains('qbank_review'))
          (icon: Icons.library_books_outlined, title: tr('Question bank'), subtitle: tr('You review its answers'), path: '/school/question-bank?review=1')
        else
          (icon: Icons.library_books_outlined, title: tr('Question bank'), subtitle: tr('Coverage by chapter and topic'), path: '/school/question-bank'),
        if (caps.contains('fees'))
          (icon: Icons.receipt_long_outlined, title: tr('Fees'), subtitle: tr('You record fee payments'), path: '/school/fees'),
        if (caps.contains('fees'))
          (icon: Icons.table_rows_outlined, title: tr('Fee set-up'), subtitle: tr('Fee master, dues carried over, fee report'), path: '/school/fee-tools'),
        if (caps.contains('payroll'))
          (icon: Icons.payments_outlined, title: tr('Payroll'), subtitle: tr('You prepare and pay staff'), path: '/school/payroll'),
        if (caps.contains('reports'))
          (icon: Icons.assessment_outlined, title: tr('Term report'), subtitle: tr('You manage reports'), path: '/school/term-report'),
        (icon: Icons.payments_outlined, title: tr('My payslips'), subtitle: tr('Your pay, month by month'), path: '/school/my-pay'),
        (icon: Icons.today_outlined, title: tr('My day'), subtitle: tr('Periods, duties and check-in'), path: '/school/my-day'),
        (icon: Icons.fact_check_outlined, title: tr('Class register'), subtitle: tr("Take today's attendance for your classes"), path: '/school/attendance'),
        (icon: Icons.calendar_view_week_outlined, title: tr('My week'), subtitle: tr('The timetable, with times'), path: '/school/week'),
        (icon: Icons.assignment_outlined, title: tr('Homework'), subtitle: tr('Set, mark and follow up'), path: '/school/homework'),
        (icon: Icons.insights_outlined, title: tr('Class progress'), subtitle: tr('Your sections, and who needs help'), path: '/school/class-progress'),
        (icon: Icons.menu_book_outlined, title: tr('My syllabus'), subtitle: tr('Sign off what is taught; pace and the year plan'), path: '/school/my-syllabus'),
        (icon: Icons.forum_outlined, title: tr('Messages'), subtitle: tr('Conversations with parents'), path: '/school/messages'),
        (icon: Icons.rate_review_outlined, title: tr('Paper reviews'), subtitle: tr('Papers others asked you to review'), path: '/school/reviews'),
        (icon: Icons.event_note_outlined, title: tr('My exam duties'), subtitle: tr('Invigilation roster'), path: '/school/my-exams'),
        (icon: Icons.grading_outlined, title: tr('Report cards'), subtitle: tr('For your class, as its class teacher'), path: '/school/report-cards'),
        inbox,
      ];
  }
}

class _WorkspacePageState extends State<WorkspacePage> {
  int _unread = 0;
  Set<String> _caps = {};
  // A class 1-5 student gets the young learners' home (SA-7).
  bool _young = false;

  @override
  void initState() {
    super.initState();
    // An owner switching schools (ROLE-4) lands here, and when it was here
    // already the router keeps this page: reload it for the new school.
    OwnerSession.switched.addListener(_onSwitch);
    _load();
  }

  @override
  void dispose() {
    OwnerSession.switched.removeListener(_onSwitch);
    super.dispose();
  }

  void _onSwitch() {
    if (!mounted) return;
    setState(() {
      _unread = 0;
      _caps = {};
      _young = false;
    });
    _load();
  }

  void _load() {
    _loadUnread();
    if (CurrentSession.role == 'student') {
      Ops.map('/curriculum/my-timetable').then((t) {
        final grade = t['grade'] as int?;
        if (mounted) setState(() => _young = grade != null && grade <= 5);
      }, onError: (Object e) {
        // The usual home is shown; say why the simpler one is not.
        if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
      });
    }
    if (CurrentSession.role == 'teacher') {
      Ops.map('/my-grants').then((g) {
        if (mounted) setState(() => _caps = (g['capabilities'] as List).cast<String>().toSet());
      }, onError: (Object _) {
        // not-a-failure: without its grants a teacher simply sees no admin tiles; every admin page reports its own errors
      });
    }
  }

  Future<void> _loadUnread() async {
    try {
      final inbox = await Ops.map('/notifications', query: {'limit': 1});
      if (mounted) setState(() => _unread = (inbox['unreadCount'] as num?)?.toInt() ?? 0);
    } catch (_) {
      // not-a-failure: the unread badge is a convenience; the inbox page reports a failed load itself
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final tiles = _tilesFor(CurrentSession.role, _caps);
    return Scaffold(
      appBar: destinationAppBar(context, title: Text(tr('School')), actions: [
        // English / हिन्दी for these pages, per device (TA-9): the same
        // setting as Settings, Language, which says the same about coverage.
        IconButton(
          tooltip: uiHindi ? 'Switch to English' : 'हिन्दी में देखें',
          icon: const Icon(Icons.translate),
          onPressed: () {
            setState(() => setUiLanguage(uiHindi ? 'en' : 'hi'));
            if (uiHindi) {
              ScaffoldMessenger.of(context)
                ..hideCurrentSnackBar()
                ..showSnackBar(SnackBar(content: Text(tr(hindiCoverage))));
            }
          },
        ),
        // A shared family phone: switch between the children and parents on it (SA-8).
        if (CurrentSession.role == 'student' || CurrentSession.role == 'parent')
          IconButton(tooltip: tr('Switch profile'), icon: const Icon(Icons.switch_account_outlined),
              onPressed: () => showProfileSwitcher(context)),
        if (CurrentSession.role != 'parent')
          IconButton(tooltip: tr('Copy my calendar link'), icon: const Icon(Icons.event_available),
              onPressed: () => copyCalendarLink(context)),
      ]),
      // Keyed by school, so the dashboard reloads after an owner's switch.
      body: Column(key: ValueKey('school:${CurrentSession.schoolId}'), children: [
        const OfflineBanner(),
        if (_young)
          const Expanded(child: YoungHome())
        else
          Expanded(
            child: RefreshIndicator(
              onRefresh: _loadUnread,
              child: LayoutBuilder(builder: (context, c) {
                final cols = c.maxWidth > 900 ? 3 : (c.maxWidth > 600 ? 2 : 1);
                // One scroll for the cards and the tiles: the dashboard and the
                // setup checklist above a fixed grid left a phone no room for it.
                return CustomScrollView(slivers: [
                  // A principal whose school is not set up yet sees its first
                  // steps (QA S-09); the principal and reports admins see today
                  // at a glance (ADM-2).
                  if (CurrentSession.role == 'principal') const SliverToBoxAdapter(child: SetupChecklistCard()),
                  if (CurrentSession.role == 'principal' || _caps.contains('reports'))
                    const SliverToBoxAdapter(child: DashboardCard()),
                  SliverPadding(
                    padding: const EdgeInsets.all(16),
                    // One column is a list, each tile as tall as its words: a
                    // fixed 4.2:1 tile cut a phone's two-line subtitles short.
                    sliver: cols == 1
                        ? SliverList.list(children: [for (final (i, t) in tiles.indexed) FadeSlideIn(index: i, child: _tile(context, theme, t))])
                        // A fixed height, not an aspect ratio: at 3:1 a desktop tile was
                        // 160 px tall for two lines of text (2026-10-04).
                        : SliverGrid(
                            gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                              crossAxisCount: cols,
                              mainAxisSpacing: 12,
                              crossAxisSpacing: 12,
                              mainAxisExtent: 116,
                            ),
                            delegate: SliverChildListDelegate([for (final (i, t) in tiles.indexed) FadeSlideIn(index: i, child: _tile(context, theme, t))]),
                          ),
                  ),
                ]);
              }),
            ),
          ),
      ]),
    );
  }

  Widget _tile(BuildContext context, ThemeData theme, _Tile t) => AppCard(
        onTap: () => context.push(t.path).then((_) => _loadUnread()),
        child: Row(children: [
          Badge(
            isLabelVisible: t.path == '/school/inbox' && _unread > 0,
            label: Text('$_unread'),
            child: Icon(t.icon, size: 32, color: theme.colorScheme.primary),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(t.title, maxLines: 1, overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600)),
                const SizedBox(height: 4),
                Text(t.subtitle, style: theme.textTheme.bodySmall, maxLines: 2, overflow: TextOverflow.ellipsis),
              ],
            ),
          ),
        ]),
      );
}
