import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';

import '../../core/download/pdf_saver.dart';
import '../../data/datasources/api/api_error.dart';
import 'ops_api.dart';
import 'strings.dart';

/// Download hall tickets (EX-9) from [path]: the office's whole class or school, or a student's own. A refusal
/// is shown as the server words it (for example, the exam is not published yet).
Future<void> downloadHallTickets(BuildContext context, String path) async {
  final messenger = ScaffoldMessenger.of(context);
  try {
    final bytes = await Ops.bytes(path);
    await GetIt.I<PdfSaver>().save(bytes, 'hall-tickets.pdf');
  } catch (e) {
    messenger.showSnackBar(SnackBar(content: Text(serverErrorMessage(e))));
    return;
  }
  messenger.showSnackBar(SnackBar(content: Text(tr('Hall tickets downloaded'))));
}
