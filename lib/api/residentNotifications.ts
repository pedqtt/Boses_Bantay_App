import type { SupabaseClient } from '@supabase/supabase-js';
import type { AccountReport } from '@/lib/myReports';
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const PREFIX = /^\[([^|]+)\|([^\]]+)\]\s*/;
const TARGETS = new Set(['Lahat ng Residente', 'System-wide Broadcast']);
export const NOTIFICATION_PAGE_SIZE = 12;
type Cursor = { createdAt: string; id: string } | null;
export type NotificationCursor = { notices: Cursor; events: Cursor; noticesDone: boolean; eventsDone: boolean };
export const initialNotificationCursor = (): NotificationCursor => ({ notices: null, events: null, noticesDone: false, eventsDone: false });
export function mergeNotificationItems(...groups: AccountReport[][]): AccountReport[] {
  const map = new Map<string, AccountReport>();
  for (const group of groups) for (const item of group) map.set(`${item.source}:${item.id}`, item);
  return [...map.values()].sort((a, b) => (Date.parse(b.createdAt) || 0) - (Date.parse(a.createdAt) || 0) || b.id.localeCompare(a.id));
}
function older(query: any, cursor: Cursor) {
  if (!cursor) return query;
  if (!Number.isFinite(Date.parse(cursor.createdAt)) || !/^(?:[0-9]+|[0-9a-f-]{36})$/i.test(cursor.id)) throw Error('Invalid notification cursor');
  return query.or(`created_at.lt.${cursor.createdAt},and(created_at.eq.${cursor.createdAt},id.lt.${cursor.id})`);
}
function next(rows: any[], previous: Cursor): Cursor { const row = rows.at(-1); return row ? { id: String(row.id), createdAt: row.created_at } : previous; }
export async function fetchResidentNotificationPage(client: SupabaseClient, userId: string, cursor = initialNotificationCursor()) {
  if (!UUID.test(userId)) throw Error('Invalid notification account');
  const announcements = async () => {
    if (cursor.noticesDone) return [];
    const query = (columns: string) => older(client.from('notifications').select(columns).or(`user_id.is.null,user_id.eq.${userId}`), cursor.notices).order('created_at', { ascending: false }).order('id', { ascending: false }).limit(NOTIFICATION_PAGE_SIZE);
    let { data, error } = await query('id,user_id,title,message,notification_type,created_at,sender:users!sent_by(first_name,last_name)');
    if (error) ({ data, error } = await query('id,user_id,title,message,notification_type,created_at'));
    if (error) throw error;
    return data || [];
  };
  const reportEvents = async () => {
    if (cursor.eventsDone) return [];
    const { data, error } = await older(client.from('resident_report_notifications').select('*').eq('user_id', userId), cursor.events).order('created_at', { ascending: false }).order('id', { ascending: false }).limit(NOTIFICATION_PAGE_SIZE);
    if (error) throw error;
    return data || [];
  };
  const [noticeResult, eventResult] = await Promise.allSettled([announcements(), reportEvents()]);
  if (noticeResult.status === 'rejected' && eventResult.status === 'rejected') throw Error('Hindi ma-load ang notifications. Pakisubukan muli.');
  const notices = noticeResult.status === 'fulfilled' ? noticeResult.value : [];
  const events = eventResult.status === 'fulfilled' ? eventResult.value : [];
  const items: AccountReport[] = notices.flatMap((row: any): AccountReport[] => {
    const match = row.title?.match(PREFIX);
    if (row.user_id !== userId && !TARGETS.has(match?.[1]?.trim())) return [];
    const sender = Array.isArray(row.sender) ? row.sender[0] : row.sender;
    return [{ id: String(row.id), source: 'notifications', referenceNo: '', category: (match ? row.title.replace(PREFIX, '') : row.title)?.trim() || 'Abiso ng barangay', summary: row.message, noticeMessage: row.message, noticeType: row.notification_type || 'Hindi nakatala', noticeTarget: match?.[1]?.trim() || 'Para sa iyo', noticeLevel: match?.[2]?.trim() || 'Hindi nakatala', noticeSender: [sender?.first_name, sender?.last_name].filter(Boolean).join(' ') || 'Barangay', status: '', createdAt: row.created_at || '', updatedAt: null, location: '', kind: 'blotter', createdByMe: false, assignedToMe: false, photoCount: 0, hearingDate: null, hearingCompleted: false }];
  });
  for (const row of events) items.push({ id: row.id, source: 'notifications', referenceNo: row.reference_no, category: row.title, summary: row.message, noticeMessage: row.message, noticeType: 'Report update', noticeTarget: 'Para sa iyo', noticeSender: row.sender_name?.trim() || (row.event_kind === 'received' ? 'Automatic receipt' : 'Not recorded'), status: row.report_status, createdAt: row.created_at, updatedAt: null, location: '', kind: row.report_kind === 'service_complaint' ? 'service_complaint' : 'blotter', createdByMe: true, assignedToMe: false, photoCount: 0, hearingDate: row.hearing_date, hearingVenue: [...String(row.message || '').matchAll(/^Venue: ([^\r\n]+)$/gm)].at(-1)?.[1]?.trim() || '', hearingCompleted: row.hearing_completed, notificationReportSource: row.report_source, notificationReportId: row.report_id, notificationEventKind: row.event_kind, notificationAdminNote: String(row.message || '').split('\nTala:\n').slice(1).join('\nTala:\n').trim() });
  const nextCursor: NotificationCursor = { notices: next(notices, cursor.notices), events: next(events, cursor.events), noticesDone: noticeResult.status === 'fulfilled' ? cursor.noticesDone || notices.length < NOTIFICATION_PAGE_SIZE : cursor.noticesDone, eventsDone: eventResult.status === 'fulfilled' ? cursor.eventsDone || events.length < NOTIFICATION_PAGE_SIZE : cursor.eventsDone };
  return { items: mergeNotificationItems(items), cursor: nextCursor, hasMore: !nextCursor.noticesDone || !nextCursor.eventsDone, partial: noticeResult.status === 'rejected' || eventResult.status === 'rejected' };
}
export async function fetchResidentNotices(client: SupabaseClient, userId: string): Promise<AccountReport[]> {
  const page = await fetchResidentNotificationPage(client, userId);
  return page.items;
}
