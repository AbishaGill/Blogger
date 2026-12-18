/**
 * Email collector for the blog. Bound to a Google Sheet:
 * Sheet > Extensions > Apps Script > paste this file > Deploy > New deployment > Web app
 * (Execute as: Me, Who has access: Anyone). Copy the /exec URL into the forms.
 * Collects only: timestamp, email, source_url. No IP address, nothing else.
 */
var SHEET_NAME = 'Subscribers';
var HEADERS = ['timestamp', 'email', 'source_url'];

function doGet() {
  return ContentService.createTextOutput('ok');
}

function doPost(e) {
  var p = (e && e.parameter) || {};
  if (p.website) return reply_({ ok: true });            // honeypot filled: bot, pretend success, save nothing

  var email = String(p.email || '').trim();
  if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
    return reply_({ ok: false, error: 'invalid_email' });
  }
  var src = String(p.source_url || '').trim().slice(0, 500);
  if (!/^https?:\/\//i.test(src)) src = '';

  var lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    var ss = SpreadsheetApp.getActiveSpreadsheet();
    var sh = ss.getSheetByName(SHEET_NAME) || ss.insertSheet(SHEET_NAME);
    if (sh.getLastRow() === 0) sh.appendRow(HEADERS);

    var last = sh.getLastRow();
    if (last > 1) {
      var existing = sh.getRange(2, 2, last - 1, 1).getValues();
      var lower = email.toLowerCase();
      for (var i = 0; i < existing.length; i++) {
        if (String(existing[i][0]).toLowerCase() === lower) return reply_({ ok: true, duplicate: true });
      }
    }
    // Stop spreadsheet formula injection: values starting with = + - @ get a leading apostrophe.
    var safe = function (v) { return /^[=+\-@]/.test(v) ? "'" + v : v; };
    sh.appendRow([new Date(), safe(email), safe(src)]);
    return reply_({ ok: true });
  } finally {
    lock.releaseLock();
  }
}

function reply_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
