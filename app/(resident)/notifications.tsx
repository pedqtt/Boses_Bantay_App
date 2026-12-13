import { liveDataCache } from '@/lib/live-data-cache';
import { ReportNotifications } from '@/components/reports/ReportNotifications';
import { useAuth } from '@/lib/auth-context';
import type { AccountReport } from '@/lib/myReports';
import { useCallback, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { isSupabaseConfigured, supabase } from '@/lib/supabase';
import { fetchAccountReports } from '@/lib/api/myReports';
import { fetchResidentNotificationPage, initialNotificationCursor, mergeNotificationItems } from '@/lib/api/residentNotifications';

export default function NotificationsScreen() {
  const { profile } = useAuth();
  const owner = profile?.id ?? '';
  const [dataOwner, setDataOwner] = useState(owner);
  const [reports, setReports] = useState<AccountReport[]>(() => liveDataCache.accounts.get(owner)?.reports ?? []);
  const [notices, setNotices] = useState<AccountReport[]>(() => liveDataCache.accounts.get(owner)?.notices ?? []);
  const [loading, setLoading] = useState(!liveDataCache.accounts.has(owner));
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [partial, setPartial] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [liveError, setLiveError] = useState('');
  const generation = useRef(0);
  const currentOwner = useRef(owner); currentOwner.current = owner;
  const cursor = useRef(initialNotificationCursor());
  const cursorOwner = useRef('');
  const initialized = useRef(false);
  const loadingMoreRef = useRef(false);

  const load = useCallback(async (manual = false) => {
    const request = ++generation.current;
    if (cursorOwner.current !== owner) { cursor.current = initialNotificationCursor(); cursorOwner.current = owner; initialized.current = false; }
    setRefreshing(manual);
    setLoading(!liveDataCache.accounts.has(owner));
    setError('');
    try {
      if (!isSupabaseConfigured || !supabase || !owner) throw Error('Mag-sign in muli upang makita ang notifications.');
      const { data: { user }, error: authError } = await supabase.auth.getUser();
      if (authError || user?.id !== owner) throw Error('Mag-sign in muli upang makita ang notifications.');
      const [r, n] = await Promise.allSettled([fetchAccountReports(supabase, owner), fetchResidentNotificationPage(supabase, owner)]);
      if (request !== generation.current || currentOwner.current !== owner) return;
      if (r.status === 'rejected' && n.status === 'rejected') throw Error('Hindi ma-load ang notifications. Pakisubukan muli.');
      const nextReports = r.status === 'fulfilled' ? r.value.reports : liveDataCache.accounts.get(owner)?.reports ?? [];
      const oldNotices = liveDataCache.accounts.get(owner)?.notices ?? [];
      const nextNotices = n.status === 'fulfilled' ? mergeNotificationItems(oldNotices, n.value.items) : oldNotices;
      if (n.status === 'fulfilled' && !initialized.current) { cursor.current = n.value.cursor; setHasMore(n.value.hasMore); initialized.current = true; }
      setDataOwner(owner); setReports(nextReports); setNotices(nextNotices);
      const incomplete = r.status === 'rejected' || n.status === 'rejected' || (r.status === 'fulfilled' && r.value.warnings.length > 0) || (n.status === 'fulfilled' && n.value.partial);
      setPartial(incomplete);
      liveDataCache.accounts.set(owner, { reports: nextReports, notices: nextNotices, partial: incomplete });
    } catch (failure) { if (request === generation.current && currentOwner.current === owner) { if (liveDataCache.accounts.has(owner)) setLiveError('Hindi makuha ang pinakabagong updates. Awtomatikong susubukang muli kapag nakakonekta.'); else setError(failure instanceof Error ? failure.message : 'Hindi ma-load ang notifications.'); } }
    finally { if (request === generation.current) { setLoading(false); setRefreshing(false); } }
  }, [owner]);

  async function loadMore() {
    if (!supabase || !owner || loadingMoreRef.current || !hasMore) return;
    loadingMoreRef.current = true; setLoadingMore(true);
    const request = generation.current;
    try {
      const page = await fetchResidentNotificationPage(supabase, owner, cursor.current);
      if (currentOwner.current !== owner || request !== generation.current) return;
      cursor.current = page.cursor; setHasMore(page.hasMore); setPartial((value) => value || page.partial);
      setNotices((old) => {
        const items = mergeNotificationItems(old, page.items);
        const cache = liveDataCache.accounts.get(owner);
        if (cache) liveDataCache.accounts.set(owner, { ...cache, notices: items });
        return items;
      });
      setLiveError('');
    } catch { if (currentOwner.current === owner) setLiveError('Hindi ma-load ang mas lumang abiso. Pindutin ang Tingnan pa upang subukang muli.'); }
    finally { loadingMoreRef.current = false; if (currentOwner.current === owner) setLoadingMore(false); }
  }

  useFocusEffect(useCallback(() => {
    void load();
    if (!supabase || !owner) return () => { generation.current++; };
    const client = supabase;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const changed = () => { if (timer) clearTimeout(timer); timer = setTimeout(() => { void load(); }, 200); };
    const channel = client.channel(`notifications-live-${owner}`)
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'resident_report_notifications', filter: `user_id=eq.${owner}` }, changed)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'notifications' }, changed)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'reports', filter: `user_id=eq.${owner}` }, changed)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'service_complaints' }, changed)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'pre_blotters', filter: `user_id=eq.${owner}` }, changed)
      .subscribe((status) => { if (status === 'SUBSCRIBED') { setLiveError(''); changed(); } else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT') setLiveError('Muling kumokonekta sa live updates…'); });
    const appState = AppState.addEventListener('change', (value) => { if (value === 'active') changed(); });
    return () => { generation.current++; if (timer) clearTimeout(timer); appState.remove(); void client.removeChannel(channel); };
  }, [load, owner]));
  return <ReportNotifications page owner={owner} reports={dataOwner === owner ? reports : []} notices={dataOwner === owner ? notices : []} loading={loading} error={error} partial={partial} refreshing={refreshing} refresh={() => load(true)} loadMore={loadMore} hasMore={hasMore} loadingMore={loadingMore} liveMessage={liveError} />;
}

