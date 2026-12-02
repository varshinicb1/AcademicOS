import 'package:flutter/material.dart';
import 'package:gap/gap.dart';

import '../../../data/datasources/api/curriculum_api.dart';
import '../../shared/widgets/common_widgets.dart';
import '../../workspace/strings.dart';

/// The "Academic Calendar Rules" card on the principal's Calendar & Setup tab:
/// weekly off day(s) and the Saturday rule, submitted as a create (no saved
/// calendar yet) or an update (PUT) through [onSubmit].
///
/// The menus offer the common choices, but the backend accepts more than they
/// hold: several weekly off days (['saturday', 'sunday']) and Saturday rules
/// such as 'first_third' or '1st,3rd'. Before 2026-09-22 a saved calendar
/// outside the menus left the dropdowns on their default, so pressing
/// "Update Calendar" PUT 'sunday' / 'none' and silently dropped the saved
/// rule. A saved value the menus can't hold is now added to its menu as a
/// "Saved: ..." entry and selected, so an untouched Update re-sends it.
class CalendarRulesCard extends StatefulWidget {
  final CalendarInfo? saved;
  final bool busy;
  final void Function(List<String> weeklyOffDays, String alternateSaturdayRule) onSubmit;

  const CalendarRulesCard({super.key, required this.saved, required this.busy, required this.onSubmit});

  static const _ordinals = {'first': '1st', 'second': '2nd', 'third': '3rd', 'fourth': '4th', 'fifth': '5th'};

  /// A Saturday rule in words: 'second_fourth' and '2nd,4th' are "2nd and 4th
  /// Saturdays off". The status line showed the stored value itself (QA S-19).
  static String saturdayRuleWords(String rule) {
    final r = rule.trim().toLowerCase();
    if (r == 'none' || r.isEmpty) return tr('every Saturday a working day');
    if (r == 'all') return tr('every Saturday off');
    final parts = [for (final p in r.split(RegExp(r'[,_\s]+'))) if (p.isNotEmpty) _ordinals[p] ?? p];
    if (parts.isEmpty || parts.any((p) => !RegExp(r'^[1-5](st|nd|rd|th)$').hasMatch(p))) {
      return trf('Saturday rule "{rule}"', {'rule': rule});
    }
    final list = parts.length == 1
        ? parts.single
        : trf('{join} and {last}', {'join': parts.take(parts.length - 1).join(', '), 'last': parts.last});
    return trf('{list} Saturdays off', {'list': list});
  }

  /// Weekly off days in words: "Sundays off", "Saturdays and Sundays off".
  static String weeklyOffWords(List<String> days) {
    if (days.isEmpty) return tr('no weekly off day');
    final names = [for (final d in days) d.isEmpty ? d : '${d[0].toUpperCase()}${d.substring(1).toLowerCase()}s'];
    final list = names.length == 1
        ? names.single
        : trf('{join} and {last}', {'join': names.take(names.length - 1).join(', '), 'last': names.last});
    return trf('{list} off', {'list': list});
  }

  /// The saved calendar as one sentence. With Saturday a weekly off day the
  /// Saturday rule changes nothing, so it is not repeated.
  static String describe(CalendarInfo c) {
    final offs = weeklyOffWords(c.weeklyOffDays);
    if (c.weeklyOffDays.any((d) => d.toLowerCase() == 'saturday')) return trf('Saved: {offs}.', {'offs': offs});
    return trf('Saved: {offs}; {alternateSaturdayRule}.', {'offs': offs, 'alternateSaturdayRule': saturdayRuleWords(c.alternateSaturdayRule)});
  }

  @override
  State<CalendarRulesCard> createState() => _CalendarRulesCardState();
}

class _CalendarRulesCardState extends State<CalendarRulesCard> {
  // Values exactly as the backend's CreateCalendarRequest takes them. Several
  // weekly off days travel as one comma-joined menu value.
  static const _weeklyOffChoices = {'sunday': 'Sunday (Default)', 'saturday': 'Saturday', 'friday': 'Friday'};
  static const _ruleChoices = {
    'none': 'None (All working)',
    'second_fourth': '2nd & 4th Saturdays Off',
    'all': 'All Saturdays Off',
  };

  String _weeklyOff = 'sunday';
  String _rule = 'none';
  // Bumped on every sync so the dropdowns (which read initialValue once)
  // are rebuilt showing the freshly saved values.
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _syncFromSaved();
  }

  @override
  void didUpdateWidget(CalendarRulesCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.saved, widget.saved)) _syncFromSaved();
  }

  String? get _savedWeeklyOff => widget.saved?.weeklyOffDays.join(',');

  String? get _savedRule {
    final rule = widget.saved?.alternateSaturdayRule;
    // The same rule, spelled the way the menu spells it.
    return rule == '2nd,4th' ? 'second_fourth' : rule;
  }

  void _syncFromSaved() {
    _generation++;
    final saved = widget.saved;
    if (saved == null) {
      // No calendar (e.g. a different year): back to a value the menu holds.
      if (!_weeklyOffChoices.containsKey(_weeklyOff)) _weeklyOff = 'sunday';
      if (!_ruleChoices.containsKey(_rule)) _rule = 'none';
      return;
    }
    _weeklyOff = _savedWeeklyOff!;
    _rule = _savedRule!;
  }

  bool get _savedOutsideMenus =>
      widget.saved != null &&
      (!_weeklyOffChoices.containsKey(_savedWeeklyOff) || !_ruleChoices.containsKey(_savedRule));

  String _dayName(String d) => d.isEmpty ? d : d[0].toUpperCase() + d.substring(1);

  /// Every menu entry ellipsizes rather than overflow. Without this and the
  /// `isExpanded: true` below, the field sizes itself to its widest entry --
  /// '2nd & 4th Saturdays Off' -- which is wider than a 375 px phone's card
  /// and overflowed it by 118 px (Task 801, review of 2026-09-22). Same shape
  /// as the console's own _dropdown<T> helper.
  static Widget _entry(String text) => Text(tr(text), overflow: TextOverflow.ellipsis);

  List<DropdownMenuItem<String>> _weeklyOffItems() {
    final items = [
      for (final e in _weeklyOffChoices.entries) DropdownMenuItem(value: e.key, child: _entry(e.value)),
    ];
    final saved = _savedWeeklyOff;
    if (saved != null && !_weeklyOffChoices.containsKey(saved)) {
      final days = widget.saved!.weeklyOffDays;
      items.add(DropdownMenuItem(
        value: saved,
        child: _entry(trf('Saved: {join}', {'join': days.isEmpty ? tr('no weekly off day') : days.map(_dayName).join(' & ')})),
      ));
    }
    return items;
  }

  List<DropdownMenuItem<String>> _ruleItems() {
    final items = [
      for (final e in _ruleChoices.entries) DropdownMenuItem(value: e.key, child: _entry(e.value)),
    ];
    final saved = _savedRule;
    if (saved != null && !_ruleChoices.containsKey(saved)) {
      final words = CalendarRulesCard.saturdayRuleWords(saved);
      items.add(DropdownMenuItem(value: saved, child: _entry(trf('Saved: {toUpperCase}{substring}', {'toUpperCase': words[0].toUpperCase(), 'substring': words.substring(1)}))));
    }
    return items;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final saved = widget.saved;
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(tr('Academic Calendar Rules'), style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600)),
          const Gap(8),
          if (saved != null) ...[
            Text(
              CalendarRulesCard.describe(saved),
              key: const ValueKey('calendar-saved-line'),
              style: theme.textTheme.bodySmall,
            ),
            if (_savedOutsideMenus)
              Text(
                tr('The saved rules include a choice the standard menus do not offer; it is selected below as "Saved: ..." and kept on Update unless you pick another.'),
                style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
              ),
            const Gap(8),
          ],
          DropdownButtonFormField<String>(
            key: ValueKey('weekly-off-$_generation'),
            initialValue: _weeklyOff,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Weekly Off Day')),
            items: _weeklyOffItems(),
            onChanged: (v) => setState(() => _weeklyOff = v ?? 'sunday'),
          ),
          const Gap(12),
          DropdownButtonFormField<String>(
            key: ValueKey('alt-sat-$_generation'),
            initialValue: _rule,
            isExpanded: true,
            decoration: InputDecoration(labelText: tr('Alternate Saturday Rule')),
            items: _ruleItems(),
            onChanged: (v) => setState(() => _rule = v ?? 'none'),
          ),
          const Gap(12),
          FilledButton.icon(
            onPressed: widget.busy
                ? null
                : () => widget.onSubmit(
                    _weeklyOff.split(',').where((d) => d.isNotEmpty).toList(), _rule),
            style: phoneTapTarget(context),
            icon: widget.busy
                ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.calendar_month),
            label: Text(saved == null ? tr('Initialize Calendar') : tr('Update Calendar')),
          ),
        ],
      ),
    );
  }
}
