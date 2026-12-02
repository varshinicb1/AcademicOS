
import 'package:flutter/material.dart';

/// Motion tokens and two small widgets, so every screen moves the same way.
///
/// The rules come from Emil Kowalski's design-engineering guidance, translated from CSS to Flutter:
/// - Entering things use a strong ease-out, never ease-in (ease-in feels sluggish).
/// - UI motion stays under 300 ms. Press feedback is 100-160 ms.
/// - Nothing grows from nothing: entrances start slightly offset and transparent, never scale(0).
/// - Pressable things shrink a little on press (0.97) so the UI feels like it is listening.
/// - Stagger is short (30-80 ms) and never blocks input.
/// - With reduced motion on, movement is dropped and a short fade remains.
abstract final class Motion {
  /// cubic-bezier(0.23, 1, 0.32, 1): the strong ease-out for entering elements and interactions.
  static const easeOut = Cubic(0.23, 1, 0.32, 1);

  /// cubic-bezier(0.77, 0, 0.175, 1): for things that move or morph while staying on screen.
  static const easeInOut = Cubic(0.77, 0, 0.175, 1);

  static const press = Duration(milliseconds: 140);
  static const enter = Duration(milliseconds: 240);
  static const stagger = Duration(milliseconds: 45);

  /// True when the user asked the system for less motion.
  static bool reduced(BuildContext context) => MediaQuery.maybeDisableAnimationsOf(context) ?? false;

  /// Digits of equal width, so numbers that change (money, counts, percentages) do not make the layout jitter.
  static const figures = TextStyle(fontFeatures: [FontFeature.tabularFigures()]);
}

/// Shrinks its child to 0.97 while it is pressed. Wrap the pressable surface (a card, a tile), not the page.
///
/// It listens with a [Listener], so it never competes with the child's own tap handling.
class PressScale extends StatefulWidget {
  const PressScale({super.key, required this.child, this.enabled = true});

  final Widget child;
  final bool enabled;

  @override
  State<PressScale> createState() => _PressScaleState();
}

class _PressScaleState extends State<PressScale> {
  bool _down = false;

  void _set(bool v) {
    if (_down != v && mounted) setState(() => _down = v);
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.enabled || Motion.reduced(context)) return widget.child;
    return Listener(
      onPointerDown: (_) => _set(true),
      onPointerUp: (_) => _set(false),
      onPointerCancel: (_) => _set(false),
      child: AnimatedScale(
        scale: _down ? 0.97 : 1,
        duration: Motion.press,
        curve: Motion.easeOut,
        child: widget.child,
      ),
    );
  }
}

/// Fades its child in and lifts it 8 px into place once, when it first appears.
///
/// Give a list's items increasing [index] values for a short cascade; the delay is capped so a long list
/// never makes anyone wait. Reduced motion keeps only the fade.
class FadeSlideIn extends StatelessWidget {
  const FadeSlideIn({super.key, required this.child, this.index = 0});

  final Widget child;
  final int index;

  @override
  Widget build(BuildContext context) {
    final reduced = Motion.reduced(context);
    final delay = Motion.stagger * (index > 5 ? 5 : index);
    final total = Motion.enter + delay;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: total,
      curve: _Delayed(delay.inMilliseconds / total.inMilliseconds),
      builder: (context, t, child) => Opacity(
        opacity: t,
        // The words are there for a screen reader from the first frame; only the picture fades.
        alwaysIncludeSemantics: true,
        child: Transform.translate(offset: Offset(0, reduced ? 0 : (1 - t) * 8), child: child),
      ),
      child: child,
    );
  }
}

/// Holds at 0 for the first [start] fraction, then runs [Motion.easeOut] over the rest.
class _Delayed extends Curve {
  const _Delayed(this.start);
  final double start;

  @override
  double transformInternal(double t) => t <= start ? 0 : Motion.easeOut.transform((t - start) / (1 - start));
}
