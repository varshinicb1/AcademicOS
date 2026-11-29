import '../../core/session/current_session.dart';
import 'ops_api.dart';
import 'strings.dart';

/// Where the macro-scheduler's routes live (curriculum/macro_plan_routes.py).
const macroBase = '/curriculum/macro';

/// This year's sections and the classes they make: what the planning pages
/// offer in their class pickers. The macro routes read the year that covers
/// today on their own; the sections come from the latest year, as on the
/// lesson plans page.
class MacroSchool {
  final String yearId;
  final List<Map<String, dynamic>> sections;
  const MacroSchool(this.yearId, this.sections);

  static Future<MacroSchool> load() async {
    final years = await Ops.list('/curriculum/academic-years', query: {'school_id': CurrentSession.schoolId});
    if (years.isEmpty) throw OpsError(409, tr('Your school has no academic year set up yet.'));
    years.sort((a, b) => (a['startDate'] as String).compareTo(b['startDate'] as String));
    final yearId = years.last['id'] as String;
    final sections = await Ops.list('/curriculum/academic-years/$yearId/sections');
    return MacroSchool(yearId, sections);
  }

  /// Every class that has a section this year, lowest first.
  List<int> get grades {
    final g = {for (final s in sections) (s['gradeNumber'] as num).toInt()}.toList()..sort();
    return g;
  }

  Map<String, dynamic> section(String id) => sections.firstWhere((s) => s['id'] == id);

  String sectionLabel(String id) {
    final s = section(id);
    return '${s['gradeNumber']}-${s['name']}';
  }
}

const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/// "2026-10" -> "Oct 2026"; anything else comes back as it was.
String monthLabel(String ym) {
  final parts = ym.split('-');
  if (parts.length < 2) return ym;
  final y = int.tryParse(parts[0]);
  final m = int.tryParse(parts[1]);
  if (y == null || m == null || m < 1 || m > 12) return ym;
  return '${_months[m - 1]} $y';
}

/// A planning policy as the settings page names it. The server lists the
/// policies still on their provisional defaults by these keys.
String policyName(String key) => switch (key) {
      'buffer' => tr('Buffer periods'),
      'paCushion' => tr('Periodic assessment cushion'),
      'summative' => tr('Summative exam days'),
      'alternation' => tr('Alternating subjects'),
      _ => tr('A planning policy'),
    };

/// What a provisional policy says beside it.
String get provisionalLabel => tr('Provisional - not yet confirmed by the school');
