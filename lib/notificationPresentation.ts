import type { AccountReport } from './myReports';

export function notificationContent(item: AccountReport) {
  const announcement = item.source === 'notifications' && !item.notificationReportSource;
  const urgent = announcement && ['Emergency', 'Mataas na Alerto'].includes(item.noticeLevel || '');
  if (announcement) return { title: item.category, body: item.noticeMessage || item.summary || '', action: '', priority: urgent ? item.noticeLevel === 'Emergency' ? 'Emergency' : 'Important' : '', group: 'Barangay announcement' };
  const group = item.kind === 'blotter' ? 'Blotter report' : 'Service complaint';
  const when = item.hearingDate && Number.isFinite(Date.parse(item.hearingDate)) ? new Date(item.hearingDate).toLocaleString('en-PH', { timeZone: 'Asia/Manila', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
  const event = item.notificationEventKind;
  const raw = (item.summary || '').split('\nTala:\n')[0].split(/\r?\n/).filter(line => !/^(Reference|Pagdinig|Venue):/i.test(line.trim())).join('\n').trim();
  let title = item.category, body = raw, action = '';
  if (event === 'received') { title = 'Report received'; body = 'Natanggap na ang report mo. Susuriin ito ng barangay.'; }
  else if (event === 'hearing_scheduled') {
    const rescheduled = /nabago|binago|resched/i.test(item.category);
    title = when ? rescheduled ? 'Meeting rescheduled' : 'Meeting scheduled' : 'Meeting schedule updated';
    body = when ? `${rescheduled ? 'Na-reschedule' : 'Naka-schedule'} ang meeting sa ${when}.` : 'Na-update ang dating schedule. Wala pang bagong petsang nakatala.';
    if (item.hearingVenue && when) body += ` Venue: ${item.hearingVenue}.`;
    action = when && !item.hearingCompleted ? 'Tingnan ang schedule at kumpirmahin sa barangay ang detalye.' : 'Contact the barangay para sa bagong schedule.';
  }
  else if (event === 'status_changed') {
    title = 'Report status updated';
    body = /investigating|inimbestigahan/i.test(item.status) ? 'Confirmed na ang report mo. Kasalukuyan itong iniimbestigahan ng barangay.' : /under review|sinuri/i.test(item.status) ? 'Under review na ang report mo sa barangay.' : `Na-update ang status ng report mo: ${item.status}.`;
  }
  else if (event === 'hearing_update') { title = item.hearingCompleted ? 'Meeting recorded' : 'Meeting update'; body = item.hearingCompleted ? 'Naitala na ang naganap na meeting.' : 'May bagong update sa meeting ng report mo.'; action = 'Buksan ang report para sa notes at susunod na hakbang.'; }
  else if (event === 'resolved') {
    const cfa = /\bcfa\b|certificate to file action/i.test(item.category + ' ' + raw);
    const settled = /nagkaareglo|pag-aayos|settlement/i.test(item.category + ' ' + raw);
    title = cfa ? 'CFA recorded' : settled ? 'Settlement recorded' : 'Report closed';
    body = cfa ? 'Naitala ang issued Certificate to File Action.' : settled ? 'Nagkaareglo ang mga panig ayon sa recorded outcome.' : 'May final outcome na ang report mo.';
    action = cfa ? 'Contact the barangay para sa susunod na hakbang.' : 'Buksan ang report para sa final details.';
  }
  return { title, body, action, priority: '', group };
}
