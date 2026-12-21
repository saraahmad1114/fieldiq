import React, { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import {
  ActivityIndicator, Alert, Pressable, ScrollView, StyleSheet, Switch,
  Text, TextInput, View,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';
import { CameraView, useCameraPermissions } from 'expo-camera';
import {
  DEMO_USERS, MANUAL_CHUNKS, SEED_EQUIPMENT, SEED_WORK_ORDERS,
  type DemoUser, type Equipment, type Priority, type WorkOrder, type WorkOrderStatus,
} from './src/data';
import {
  NEXT_STATUS, answerQuestion, filterWorkOrders, makeSyncItem, resolveQr,
  searchEquipment, syncReducer, validateWorkOrder,
  type Answer, type SyncItem, type WorkOrderDraft,
} from './src/core';

declare const process: { env: Record<string, string | undefined> };
/** Set EXPO_PUBLIC_API_URL in .env to point at a real FieldIQ API. Unset = demo. */
const API_URL = process.env.EXPO_PUBLIC_API_URL;

const KEYS = {
  equipment: 'fieldiq.equipment.v1',
  workOrders: 'fieldiq.workOrders.v1',
  draft: 'fieldiq.woDraft.v1',
  queue: 'fieldiq.syncQueue.v1',
  user: 'fieldiq.user.v1',
  online: 'fieldiq.online.v1',
};
const TOKEN_KEY = 'fieldiq.session.token';

type Tab = 'home' | 'equipment' | 'ai' | 'work' | 'profile';
const TABS: { id: Tab; label: string; icon: string }[] = [
  { id: 'home', label: 'Home', icon: '⌂' },
  { id: 'equipment', label: 'Equipment', icon: '⚙' },
  { id: 'ai', label: 'AI Assistant', icon: '✦' },
  { id: 'work', label: 'Work Orders', icon: '☰' },
  { id: 'profile', label: 'Profile', icon: '◉' },
];

async function apiFetch(path: string, init?: RequestInit, timeoutMs = 4000): Promise<Response> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    return await fetch(`${API_URL}${path}`, { ...init, signal: ctrl.signal });
  } finally { clearTimeout(timer); }
}

interface ChatMsg { id: string; from: 'user' | 'ai'; text: string; answer?: Answer; feedback?: 'helpful' | 'not' }

const EMPTY_DRAFT: WorkOrderDraft = { title: '', equipmentId: 'EQ-1001', description: '', priority: 'medium', due: '' };

export default function App() {
  const [user, setUser] = useState<DemoUser | null>(null);
  const [tab, setTab] = useState<Tab>('home');
  const [hydrated, setHydrated] = useState(false);
  const [online, setOnline] = useState(true);
  const [equipment, setEquipment] = useState<Equipment[]>(SEED_EQUIPMENT);
  const [workOrders, setWorkOrders] = useState<WorkOrder[]>(SEED_WORK_ORDERS);
  const [queue, dispatch] = useReducer(syncReducer, [] as SyncItem[]);
  const [selectedEq, setSelectedEq] = useState<Equipment | null>(null);
  const [showScanner, setShowScanner] = useState(false);
  const [apiMode, setApiMode] = useState<'checking' | 'live' | 'demo'>('checking');

  /* ---------- hydration: offline cache survives restart ---------- */
  useEffect(() => {
    (async () => {
      try {
        const [eq, wo, q, u, on] = await Promise.all([
          AsyncStorage.getItem(KEYS.equipment), AsyncStorage.getItem(KEYS.workOrders),
          AsyncStorage.getItem(KEYS.queue), AsyncStorage.getItem(KEYS.user),
          AsyncStorage.getItem(KEYS.online),
        ]);
        if (eq) setEquipment(JSON.parse(eq) as Equipment[]);
        if (wo) setWorkOrders(JSON.parse(wo) as WorkOrder[]);
        if (q) (JSON.parse(q) as SyncItem[]).forEach((item) => dispatch({ type: 'enqueue', item }));
        if (u) setUser(JSON.parse(u) as DemoUser);
        if (on !== null) setOnline(on === '1');
      } catch { /* corrupted cache -> fall back to seed data */ }
      setHydrated(true);
    })();
  }, []);

  useEffect(() => { if (hydrated) AsyncStorage.setItem(KEYS.equipment, JSON.stringify(equipment)).catch(() => {}); }, [equipment, hydrated]);
  useEffect(() => { if (hydrated) AsyncStorage.setItem(KEYS.workOrders, JSON.stringify(workOrders)).catch(() => {}); }, [workOrders, hydrated]);
  useEffect(() => { if (hydrated) AsyncStorage.setItem(KEYS.queue, JSON.stringify(queue)).catch(() => {}); }, [queue, hydrated]);
  useEffect(() => { if (hydrated) AsyncStorage.setItem(KEYS.online, online ? '1' : '0').catch(() => {}); }, [online, hydrated]);

  /* ---------- API probe with honest demo fallback ---------- */
  useEffect(() => {
    if (!API_URL || !online) { setApiMode('demo'); return; }
    let cancelled = false;
    apiFetch('/health').then((r) => { if (!cancelled) setApiMode(r.ok ? 'live' : 'demo'); })
      .catch(() => { if (!cancelled) setApiMode('demo'); });
    return () => { cancelled = true; };
  }, [online]);

  const attemptSync = useCallback(async (item: SyncItem) => {
    if (!online) {
      dispatch({ type: 'markFailed', id: item.id, error: 'Offline — will retry when connection returns.' });
      return;
    }
    if (!API_URL) { // clearly-labelled demo: simulate a successful sync locally
      dispatch({ type: 'markSynced', id: item.id });
      return;
    }
    try {
      const r = await apiFetch('/sync', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(item),
      });
      if (r.ok) dispatch({ type: 'markSynced', id: item.id });
      else dispatch({ type: 'markFailed', id: item.id, error: `Server returned ${r.status}` });
    } catch (e) {
      dispatch({ type: 'markFailed', id: item.id, error: e instanceof Error ? e.message : 'Network error' });
    }
  }, [online]);

  const enqueueAndSync = useCallback((kind: SyncItem['kind'], payload: Record<string, unknown>) => {
    const item = makeSyncItem(kind, payload);
    dispatch({ type: 'enqueue', item });
    if (online) void attemptSync(item);
    return item;
  }, [attemptSync, online]);

  async function signIn(u: DemoUser) {
    setUser(u);
    AsyncStorage.setItem(KEYS.user, JSON.stringify(u)).catch(() => {});
    try { await SecureStore.setItemAsync(TOKEN_KEY, `demo-token-${u.id}`); }
    catch { /* SecureStore unavailable (e.g. web) — demo session kept in AsyncStorage */ }
  }
  async function signOut() {
    setUser(null); setTab('home'); setSelectedEq(null);
    AsyncStorage.removeItem(KEYS.user).catch(() => {});
    try { await SecureStore.deleteItemAsync(TOKEN_KEY); } catch { /* ignore */ }
  }
  async function deleteLocalData() {
    await AsyncStorage.multiRemove(Object.values(KEYS)).catch(() => {});
    setEquipment(SEED_EQUIPMENT); setWorkOrders(SEED_WORK_ORDERS);
    queue.forEach((i) => dispatch({ type: 'markSynced', id: i.id }));
    dispatch({ type: 'clearSynced' });
    Alert.alert('Local data deleted', 'Cached equipment, work orders, drafts and sync queue were cleared and reset to demo seed data.');
  }

  const pending = queue.filter((q) => q.state === 'pending').length;
  const failed = queue.filter((q) => q.state === 'failed').length;
  const modeLabel = !online ? 'Offline — changes queue on this device'
    : apiMode === 'live' ? 'Connected to FieldIQ API' : 'Demo/offline mode — synthetic data, no server';

  if (!hydrated) {
    return <View style={styles.center}><ActivityIndicator color="#fff" /><Text style={styles.centerText}>Loading FieldIQ…</Text></View>;
  }
  if (!user) return <SignIn onSignIn={signIn} />;
  if (showScanner) {
    return (
      <QrScanner equipment={equipment} onClose={() => setShowScanner(false)}
        onFound={(eq) => { setShowScanner(false); setSelectedEq(eq); setTab('equipment'); }} />
    );
  }

  return (
    <View style={styles.root}>
      <StatusBar style="light" />
      <View style={styles.header}>
        <View>
          <Text style={styles.logo}>FieldIQ</Text>
          <Text style={styles.headerSub}>{user.name} · {user.role}</Text>
        </View>
        <View style={[styles.badge, online ? styles.badgeOn : styles.badgeOff]}>
          <Text style={styles.badgeText}>{online ? '● Online' : '○ Offline'}{pending + failed > 0 ? ` · ${pending + failed} queued` : ''}</Text>
        </View>
      </View>
      <Text style={styles.modeBar} accessibilityLabel={modeLabel}>{modeLabel}</Text>

      <View style={styles.body}>
        {tab === 'home' && (
          <Home user={user} workOrders={workOrders} queue={queue} online={online}
            onScan={() => setShowScanner(true)} onTab={setTab}
            onOpenEq={(eq) => { setSelectedEq(eq); setTab('equipment'); }} equipment={equipment} />
        )}
        {tab === 'equipment' && (
          <EquipmentScreen equipment={equipment} selected={selectedEq} setSelected={setSelectedEq}
            onScan={() => setShowScanner(true)} onAsk={(eq) => { setSelectedEq(eq); setTab('ai'); }} />
        )}
        {tab === 'ai' && (
          <AiScreen equipment={equipment} contextEq={selectedEq} setContextEq={setSelectedEq}
            onFeedback={(helpful, q) => enqueueAndSync('feedback', { helpful, question: q })} />
        )}
        {tab === 'work' && (
          <WorkScreen user={user} equipment={equipment} workOrders={workOrders} online={online}
            onCreate={(wo) => { setWorkOrders((w) => [wo, ...w]); enqueueAndSync('work_order_create', { ...wo }); }}
            onStatus={(wo) => {
              const next = NEXT_STATUS[wo.status];
              setWorkOrders((w) => w.map((x) => (x.id === wo.id
                ? { ...x, status: next, syncState: online ? 'synced' : 'pending' } : x)));
              enqueueAndSync('work_order_status', { id: wo.id, status: next });
            }} />
        )}
        {tab === 'profile' && (
          <Profile user={user} online={online} setOnline={setOnline} queue={queue}
            counts={{ equipment: equipment.length, workOrders: workOrders.length }}
            onRetry={(item) => { dispatch({ type: 'retry', id: item.id }); void attemptSync(item); }}
            onSignOut={signOut} onDelete={deleteLocalData} modeLabel={modeLabel} />
        )}
      </View>

      <View style={styles.tabBar} accessibilityRole="tablist">
        {TABS.map((t) => (
          <Pressable key={t.id} accessibilityRole="tab" accessibilityLabel={t.label}
            accessibilityState={{ selected: tab === t.id }}
            style={[styles.tab, tab === t.id && styles.tabActive]}
            onPress={() => setTab(t.id)}>
            <Text style={[styles.tabIcon, tab === t.id && styles.tabTextActive]}>{t.icon}</Text>
            <Text style={[styles.tabLabel, tab === t.id && styles.tabTextActive]}>{t.label}</Text>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

/* ================= Sign in ================= */
function SignIn({ onSignIn }: { onSignIn: (u: DemoUser) => void }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  function submit() {
    const u = DEMO_USERS.find((d) => d.email === email.trim().toLowerCase());
    if (!u || password !== u.demoPassword) {
      setError('Demo sign-in failed. Use a demo account below (password: demo).');
      return;
    }
    onSignIn(u);
  }
  return (
    <ScrollView contentContainerStyle={styles.signInWrap}>
      <StatusBar style="light" />
      <Text style={styles.logoBig}>FieldIQ</Text>
      <Text style={styles.tagline}>AI field operations assistant for industrial maintenance.</Text>
      <Text style={styles.demoNote}>Demo/offline mode — synthetic data only. Not for operating real equipment.</Text>
      <Text style={styles.label}>Email</Text>
      <TextInput style={styles.input} value={email} onChangeText={setEmail} autoCapitalize="none"
        keyboardType="email-address" placeholder="tech@fieldiq.demo" accessibilityLabel="Email" />
      <Text style={styles.label}>Password</Text>
      <TextInput style={styles.input} value={password} onChangeText={setPassword} secureTextEntry
        placeholder="demo" accessibilityLabel="Password" />
      {!!error && <Text style={styles.error} accessibilityRole="alert">{error}</Text>}
      <Pressable style={styles.primaryBtn} onPress={submit} accessibilityRole="button" accessibilityLabel="Sign in">
        <Text style={styles.primaryBtnText}>Sign in</Text>
      </Pressable>
      <Text style={[styles.label, { marginTop: 24 }]}>Or one-tap demo sign-in by role:</Text>
      {DEMO_USERS.map((u) => (
        <Pressable key={u.id} style={styles.secondaryBtn} onPress={() => onSignIn(u)}
          accessibilityRole="button" accessibilityLabel={`Sign in as demo ${u.role}`}>
          <Text style={styles.secondaryBtnText}>{u.role[0].toUpperCase() + u.role.slice(1)} — {u.email}</Text>
        </Pressable>
      ))}
    </ScrollView>
  );
}

/* ================= Home ================= */
function Home({ user, workOrders, queue, online, onScan, onTab, onOpenEq, equipment }: {
  user: DemoUser; workOrders: WorkOrder[]; queue: SyncItem[]; online: boolean;
  onScan: () => void; onTab: (t: Tab) => void; onOpenEq: (e: Equipment) => void; equipment: Equipment[];
}) {
  const mine = filterWorkOrders(workOrders, { assignee: user.name }).filter((w) => w.status !== 'done');
  const pending = queue.filter((q) => q.state !== 'synced').length;
  return (
    <ScrollView contentContainerStyle={styles.page}>
      <Text style={styles.h1}>Good shift, {user.name.split(' ')[0]}</Text>
      <View style={styles.card}>
        <Text style={styles.cardTitle}>Sync status</Text>
        <Text style={styles.bodyText}>{online ? 'Online' : 'Offline'} · {pending} item(s) pending/failed · {queue.filter((q) => q.state === 'synced').length} synced</Text>
        <Text style={styles.muted}>Work created offline is saved on-device and queued — nothing is lost on restart.</Text>
      </View>
      <Text style={styles.h2}>Quick actions</Text>
      <View style={styles.rowWrap}>
        <Quick label="⌗ Scan QR" onPress={onScan} />
        <Quick label="✦ Ask AI" onPress={() => onTab('ai')} />
        <Quick label="＋ New work order" onPress={() => onTab('work')} />
        <Quick label="⚙ Equipment" onPress={() => onTab('equipment')} />
      </View>
      <Text style={styles.h2}>Assigned to you ({mine.length})</Text>
      {mine.length === 0 && <Text style={styles.muted}>No open work assigned to you. See Work Orders for the full list.</Text>}
      {mine.map((w) => <WorkCard key={w.id} w={w} />)}
      <Text style={styles.h2}>Equipment needing attention</Text>
      {equipment.filter((e) => e.status !== 'operational').map((e) => (
        <Pressable key={e.id} style={styles.card} onPress={() => onOpenEq(e)}
          accessibilityRole="button" accessibilityLabel={`Open ${e.name}`}>
          <Text style={styles.cardTitle}>{e.id} · {e.name}</Text>
          <Text style={styles.bodyText}>Status: {e.status} · {e.location}</Text>
        </Pressable>
      ))}
    </ScrollView>
  );
}
function Quick({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable style={styles.quick} onPress={onPress} accessibilityRole="button" accessibilityLabel={label}>
      <Text style={styles.quickText}>{label}</Text>
    </Pressable>
  );
}

/* ================= Equipment ================= */
function EquipmentScreen({ equipment, selected, setSelected, onScan, onAsk }: {
  equipment: Equipment[]; selected: Equipment | null; setSelected: (e: Equipment | null) => void;
  onScan: () => void; onAsk: (e: Equipment) => void;
}) {
  const [query, setQuery] = useState('');
  const results = useMemo(() => searchEquipment(equipment, query), [equipment, query]);
  if (selected) {
    const chunks = MANUAL_CHUNKS.filter((c) => c.equipmentId === selected.id);
    return (
      <ScrollView contentContainerStyle={styles.page}>
        <Pressable style={styles.secondaryBtn} onPress={() => setSelected(null)} accessibilityRole="button" accessibilityLabel="Back to equipment list">
          <Text style={styles.secondaryBtnText}>← All equipment</Text>
        </Pressable>
        <Text style={styles.h1}>{selected.name}</Text>
        <Text style={styles.bodyText}>{selected.id} · {selected.type} · {selected.status}</Text>
        <View style={styles.card}>
          <Text style={styles.bodyText}>Location: {selected.location}</Text>
          <Text style={styles.bodyText}>Manufacturer: {selected.manufacturer} · {selected.model}</Text>
          <Text style={styles.bodyText}>Serial: {selected.serial} · Installed: {selected.installed}</Text>
          <Text style={styles.bodyText}>Last service: {selected.lastService} · Next: {selected.nextService}</Text>
        </View>
        <Pressable style={styles.primaryBtn} onPress={() => onAsk(selected)} accessibilityRole="button" accessibilityLabel={`Ask AI about ${selected.id}`}>
          <Text style={styles.primaryBtnText}>✦ Ask AI about {selected.id}</Text>
        </Pressable>
        <Text style={styles.h2}>History</Text>
        {selected.history.map((h, i) => (
          <View key={i} style={styles.card}><Text style={styles.cardTitle}>{h.date} — {h.title}</Text><Text style={styles.bodyText}>{h.detail}</Text></View>
        ))}
        <Text style={styles.h2}>Manuals (synthetic demo excerpts)</Text>
        {chunks.map((c) => (
          <View key={c.id} style={styles.card}>
            <Text style={styles.cardTitle}>{c.doc}, p.{c.page} — {c.section}</Text>
            <Text style={styles.bodyText}>{c.text}</Text>
          </View>
        ))}
      </ScrollView>
    );
  }
  return (
    <ScrollView contentContainerStyle={styles.page}>
      <Text style={styles.h1}>Equipment</Text>
      <TextInput style={styles.input} value={query} onChangeText={setQuery}
        placeholder="Search EQ-1001, pump, compressor…" accessibilityLabel="Search equipment" />
      <Pressable style={styles.primaryBtn} onPress={onScan} accessibilityRole="button" accessibilityLabel="Scan equipment QR code">
        <Text style={styles.primaryBtnText}>⌗ Scan QR code</Text>
      </Pressable>
      {results.length === 0 && <Text style={styles.muted}>No equipment matches “{query}”.</Text>}
      {results.map((e) => (
        <Pressable key={e.id} style={styles.card} onPress={() => setSelected(e)}
          accessibilityRole="button" accessibilityLabel={`Open ${e.id} ${e.name}`}>
          <Text style={styles.cardTitle}>{e.id} · {e.name}</Text>
          <Text style={styles.bodyText}>{e.type} · {e.status} · {e.location}</Text>
        </Pressable>
      ))}
    </ScrollView>
  );
}

/* ================= QR scanner ================= */
function QrScanner({ equipment, onClose, onFound }: {
  equipment: Equipment[]; onClose: () => void; onFound: (e: Equipment) => void;
}) {
  const [permission, requestPermission] = useCameraPermissions();
  const [manual, setManual] = useState('');
  const [error, setError] = useState('');
  const lastScan = useRef<{ data: string; at: number }>({ data: '', at: 0 });

  function handle(payload: string) {
    const now = Date.now();
    if (payload === lastScan.current.data && now - lastScan.current.at < 3000) return; // duplicate-scan guard
    lastScan.current = { data: payload, at: now };
    const eq = resolveQr(payload, equipment);
    if (eq) onFound(eq);
    else setError(`No equipment found for “${payload}”. Try EQ-1001, EQ-1002 or EQ-1003.`);
  }
  return (
    <View style={styles.root}>
      <StatusBar style="light" />
      <View style={styles.header}>
        <Text style={styles.logo}>Scan equipment QR</Text>
        <Pressable style={styles.chip} onPress={onClose} accessibilityRole="button" accessibilityLabel="Close scanner">
          <Text style={styles.chipText}>✕ Close</Text>
        </Pressable>
      </View>
      {!permission ? (
        <View style={styles.center}><ActivityIndicator color="#fff" /><Text style={styles.centerText}>Checking camera permission…</Text></View>
      ) : !permission.granted ? (
        <View style={styles.page}>
          <Text style={styles.bodyTextLight}>FieldIQ needs camera access to scan equipment QR codes. You can still enter an ID manually below.</Text>
          <Pressable style={styles.primaryBtn} onPress={requestPermission} accessibilityRole="button" accessibilityLabel="Grant camera permission">
            <Text style={styles.primaryBtnText}>Grant camera permission</Text>
          </Pressable>
        </View>
      ) : (
        <CameraView style={styles.camera} facing="back"
          barcodeScannerSettings={{ barcodeTypes: ['qr'] }}
          onBarcodeScanned={({ data }) => handle(data)} />
      )}
      <View style={styles.page}>
        <Text style={styles.labelLight}>Manual ID fallback</Text>
        <TextInput style={styles.input} value={manual} onChangeText={setManual} autoCapitalize="characters"
          placeholder="EQ-1001" accessibilityLabel="Enter equipment ID manually" />
        {!!error && <Text style={styles.error} accessibilityRole="alert">{error}</Text>}
        <Pressable style={styles.primaryBtn} onPress={() => handle(manual)} accessibilityRole="button" accessibilityLabel="Look up equipment ID">
          <Text style={styles.primaryBtnText}>Look up ID</Text>
        </Pressable>
      </View>
    </View>
  );
}

/* ================= AI Assistant ================= */
function AiScreen({ equipment, contextEq, setContextEq, onFeedback }: {
  equipment: Equipment[]; contextEq: Equipment | null; setContextEq: (e: Equipment | null) => void;
  onFeedback: (helpful: boolean, question: string) => void;
}) {
  const [input, setInput] = useState('');
  const [msgs, setMsgs] = useState<ChatMsg[]>([{
    id: 'welcome', from: 'ai',
    text: 'Ask about the selected equipment. Answers come only from the available (synthetic demo) manuals, with citations — if the manuals don\'t cover it, I\'ll say so instead of guessing.',
  }]);
  function ask() {
    const q = input.trim();
    if (!q) return;
    const answer = answerQuestion(q, MANUAL_CHUNKS, contextEq?.id ?? null);
    setMsgs((m) => [...m,
      { id: `u-${Date.now()}`, from: 'user', text: q },
      { id: `a-${Date.now()}`, from: 'ai', text: answer.text, answer }]);
    setInput('');
  }
  return (
    <ScrollView contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
      <Text style={styles.h1}>AI Assistant</Text>
      <Text style={styles.labelDark}>Equipment context</Text>
      <View style={styles.rowWrap}>
        <Chip label="All equipment" active={!contextEq} onPress={() => setContextEq(null)} />
        {equipment.map((e) => (
          <Chip key={e.id} label={e.id} active={contextEq?.id === e.id} onPress={() => setContextEq(e)} />
        ))}
      </View>
      {msgs.map((m) => (
        <View key={m.id} style={[styles.chatBubble, m.from === 'user' ? styles.chatUser : styles.chatAi]}>
          {!!m.answer?.safetyWarning && <Text style={styles.safety} accessibilityRole="alert">{m.answer.safetyWarning}</Text>}
          {m.answer?.insufficientEvidence && <Text style={styles.insufficient}>Insufficient evidence in manuals</Text>}
          <Text style={m.from === 'user' ? styles.chatUserText : styles.bodyText}>{m.text}</Text>
          {m.from === 'ai' && m.answer && (
            <View style={styles.rowWrap}>
              <Chip label={m.feedback === 'helpful' ? '✓ Helpful' : 'Helpful'} active={m.feedback === 'helpful'}
                onPress={() => { setMsgs((x) => x.map((y) => (y.id === m.id ? { ...y, feedback: 'helpful' } : y))); onFeedback(true, m.text.slice(0, 120)); }} />
              <Chip label={m.feedback === 'not' ? '✓ Not helpful' : 'Not helpful'} active={m.feedback === 'not'}
                onPress={() => { setMsgs((x) => x.map((y) => (y.id === m.id ? { ...y, feedback: 'not' } : y))); onFeedback(false, m.text.slice(0, 120)); }} />
            </View>
          )}
        </View>
      ))}
      <TextInput style={styles.input} value={input} onChangeText={setInput} multiline
        placeholder={contextEq ? `Ask about ${contextEq.id}… e.g. why is it making a rattling noise?` : 'Ask a maintenance question…'}
        accessibilityLabel="Ask the AI assistant" />
      <Pressable style={styles.primaryBtn} onPress={ask} accessibilityRole="button" accessibilityLabel="Send question">
        <Text style={styles.primaryBtnText}>Ask</Text>
      </Pressable>
      <Text style={styles.muted}>Grounded extractive answers with citations. Never invents specs. Safety-critical work: follow site procedure and escalate.</Text>
    </ScrollView>
  );
}
function Chip({ label, active, onPress }: { label: string; active?: boolean; onPress: () => void }) {
  return (
    <Pressable style={[styles.chipLight, active && styles.chipActive]} onPress={onPress}
      accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ selected: !!active }}>
      <Text style={[styles.chipLightText, active && styles.chipActiveText]}>{label}</Text>
    </Pressable>
  );
}

/* ================= Work Orders ================= */
function WorkCard({ w, onStatus }: { w: WorkOrder; onStatus?: (w: WorkOrder) => void }) {
  return (
    <View style={styles.card}>
      <Text style={styles.cardTitle}>{w.id} · {w.title}</Text>
      <Text style={styles.bodyText}>{w.equipmentId} · {w.priority} priority · due {w.due || '—'}</Text>
      <Text style={styles.bodyText}>{w.description}</Text>
      <Text style={styles.muted}>Assignee: {w.assignee} · Status: {w.status.replace('_', ' ')} · Sync: {w.syncState}</Text>
      {onStatus && (
        <Pressable style={styles.secondaryBtn} onPress={() => onStatus(w)} accessibilityRole="button"
          accessibilityLabel={`Advance ${w.id} from ${w.status} to ${NEXT_STATUS[w.status]}`}>
          <Text style={styles.secondaryBtnText}>Mark {NEXT_STATUS[w.status].replace('_', ' ')} →</Text>
        </Pressable>
      )}
    </View>
  );
}

function WorkScreen({ user, equipment, workOrders, online, onCreate, onStatus }: {
  user: DemoUser; equipment: Equipment[]; workOrders: WorkOrder[]; online: boolean;
  onCreate: (w: WorkOrder) => void; onStatus: (w: WorkOrder) => void;
}) {
  const [filter, setFilter] = useState<WorkOrderStatus | 'all'>('all');
  const [query, setQuery] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [draft, setDraft] = useState<WorkOrderDraft>(EMPTY_DRAFT);
  const [errors, setErrors] = useState<string[]>([]);
  const [draftLoaded, setDraftLoaded] = useState(false);

  // Draft survives restart: load once, then persist every change.
  useEffect(() => {
    AsyncStorage.getItem(KEYS.draft).then((d) => {
      if (d) { try { setDraft({ ...EMPTY_DRAFT, ...(JSON.parse(d) as WorkOrderDraft) }); } catch { /* ignore */ } }
      setDraftLoaded(true);
    }).catch(() => setDraftLoaded(true));
  }, []);
  useEffect(() => {
    if (draftLoaded) AsyncStorage.setItem(KEYS.draft, JSON.stringify(draft)).catch(() => {});
  }, [draft, draftLoaded]);

  const list = filterWorkOrders(workOrders, { status: filter, query });
  function create() {
    const errs = validateWorkOrder(draft, equipment);
    setErrors(errs);
    if (errs.length) return;
    onCreate({
      id: `WO-${2000 + workOrders.length + 1}`, title: draft.title.trim(), equipmentId: draft.equipmentId,
      description: draft.description.trim(), status: 'open', priority: draft.priority,
      assignee: user.name, due: draft.due, createdAt: new Date().toISOString(),
      syncState: online ? 'synced' : 'pending',
    });
    setDraft(EMPTY_DRAFT); setShowForm(false);
    Alert.alert(online ? 'Work order created' : 'Saved offline', online
      ? 'Created and queued for sync.' : 'Saved on this device as pending — it will sync when you are back online.');
  }
  return (
    <ScrollView contentContainerStyle={styles.page} keyboardShouldPersistTaps="handled">
      <Text style={styles.h1}>Work Orders</Text>
      <TextInput style={styles.input} value={query} onChangeText={setQuery}
        placeholder="Search work orders…" accessibilityLabel="Search work orders" />
      <View style={styles.rowWrap}>
        {(['all', 'open', 'in_progress', 'blocked', 'done'] as const).map((s) => (
          <Chip key={s} label={s.replace('_', ' ')} active={filter === s} onPress={() => setFilter(s)} />
        ))}
      </View>
      <Pressable style={styles.primaryBtn} onPress={() => setShowForm((v) => !v)}
        accessibilityRole="button" accessibilityLabel={showForm ? 'Hide new work order form' : 'New work order'}>
        <Text style={styles.primaryBtnText}>{showForm ? 'Hide form' : '＋ New work order'}</Text>
      </Pressable>
      {showForm && (
        <View style={styles.card}>
          <Text style={styles.muted}>Draft auto-saves on-device and survives restart.</Text>
          <Text style={styles.labelDark}>Title</Text>
          <TextInput style={styles.input} value={draft.title} accessibilityLabel="Work order title"
            onChangeText={(t) => setDraft({ ...draft, title: t })} placeholder="Inspect pump seal" />
          <Text style={styles.labelDark}>Equipment</Text>
          <View style={styles.rowWrap}>
            {equipment.map((e) => (
              <Chip key={e.id} label={e.id} active={draft.equipmentId === e.id}
                onPress={() => setDraft({ ...draft, equipmentId: e.id })} />
            ))}
          </View>
          <Text style={styles.labelDark}>Description</Text>
          <TextInput style={styles.input} value={draft.description} multiline accessibilityLabel="Work order description"
            onChangeText={(t) => setDraft({ ...draft, description: t })} placeholder="What needs doing, and any safety notes?" />
          <Text style={styles.labelDark}>Priority</Text>
          <View style={styles.rowWrap}>
            {(['low', 'medium', 'high', 'critical'] as Priority[]).map((p) => (
              <Chip key={p} label={p} active={draft.priority === p} onPress={() => setDraft({ ...draft, priority: p })} />
            ))}
          </View>
          <Text style={styles.labelDark}>Due date (YYYY-MM-DD, optional)</Text>
          <TextInput style={styles.input} value={draft.due} accessibilityLabel="Due date"
            onChangeText={(t) => setDraft({ ...draft, due: t })} placeholder="2026-12-31" />
          {errors.map((e) => <Text key={e} style={styles.error} accessibilityRole="alert">{e}</Text>)}
          <Pressable style={styles.primaryBtn} onPress={create} accessibilityRole="button" accessibilityLabel="Create work order">
            <Text style={styles.primaryBtnText}>Create{online ? '' : ' (offline — will queue)'}</Text>
          </Pressable>
        </View>
      )}
      {list.length === 0 && <Text style={styles.muted}>No work orders match.</Text>}
      {list.map((w) => <WorkCard key={w.id} w={w} onStatus={onStatus} />)}
    </ScrollView>
  );
}

/* ================= Profile ================= */
function Profile({ user, online, setOnline, queue, counts, onRetry, onSignOut, onDelete, modeLabel }: {
  user: DemoUser; online: boolean; setOnline: (v: boolean) => void; queue: SyncItem[];
  counts: { equipment: number; workOrders: number };
  onRetry: (i: SyncItem) => void; onSignOut: () => void; onDelete: () => void; modeLabel: string;
}) {
  const roleInfo: Record<DemoUser['role'], string> = {
    technician: 'Create and update work orders, scan equipment, ask the AI assistant.',
    supervisor: 'Technician rights plus assigning and approving work (demo).',
    admin: 'Supervisor rights plus user and site administration (demo).',
  };
  return (
    <ScrollView contentContainerStyle={styles.page}>
      <Text style={styles.h1}>{user.name}</Text>
      <Text style={styles.bodyText}>{user.email}</Text>
      <View style={styles.card}>
        <Text style={styles.cardTitle}>Role: {user.role}</Text>
        <Text style={styles.bodyText}>{roleInfo[user.role]}</Text>
        <Text style={styles.muted}>{modeLabel}</Text>
      </View>
      <View style={styles.card}>
        <View style={styles.switchRow}>
          <Text style={styles.cardTitle}>Online (demo toggle)</Text>
          <Switch value={online} onValueChange={setOnline} accessibilityLabel="Online toggle" />
        </View>
        <Text style={styles.muted}>Turn off to test offline queueing, then back on and retry from the queue below.</Text>
      </View>
      <View style={styles.card}>
        <Text style={styles.cardTitle}>Offline storage on this device</Text>
        <Text style={styles.bodyText}>{counts.equipment} equipment · {counts.workOrders} work orders · drafts auto-saved · {queue.length} sync item(s)</Text>
        <Text style={styles.muted}>Session token is kept in SecureStore where available, with an AsyncStorage fallback in demo mode.</Text>
      </View>
      <Text style={styles.h2}>Sync queue</Text>
      {queue.length === 0 && <Text style={styles.muted}>Queue is empty. Create or update a work order to see items here.</Text>}
      {[...queue].reverse().map((i) => (
        <View key={i.id} style={styles.card}>
          <Text style={styles.cardTitle}>{i.kind.replace(/_/g, ' ')} — {i.state}</Text>
          <Text style={styles.muted}>{new Date(i.createdAt).toLocaleString()} · attempts {i.attempts}{i.lastError ? ` · ${i.lastError}` : ''}</Text>
          {i.state !== 'synced' && (
            <Pressable style={styles.secondaryBtn} onPress={() => onRetry(i)} accessibilityRole="button" accessibilityLabel={`Retry sync item ${i.id}`}>
              <Text style={styles.secondaryBtnText}>Retry sync</Text>
            </Pressable>
          )}
        </View>
      ))}
      <Pressable style={styles.secondaryBtn} onPress={onSignOut} accessibilityRole="button" accessibilityLabel="Sign out">
        <Text style={styles.secondaryBtnText}>Sign out</Text>
      </Pressable>
      <Pressable style={styles.dangerBtn} onPress={() => Alert.alert('Delete local data?',
        'This clears cached equipment, work orders, drafts and the sync queue on this device.',
        [{ text: 'Cancel', style: 'cancel' }, { text: 'Delete', style: 'destructive', onPress: onDelete }])}
        accessibilityRole="button" accessibilityLabel="Delete local data">
        <Text style={styles.dangerBtnText}>Delete local data</Text>
      </Pressable>
      <Text style={styles.muted}>FieldIQ demo · synthetic data only · not for operating real equipment.</Text>
    </ScrollView>
  );
}

/* ================= Styles: premium navy/blue enterprise ================= */
const NAVY = '#0A1F44'; const BLUE = '#1463D8'; const INK = '#10233F';
const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#EEF3FA' },
  center: { flex: 1, backgroundColor: NAVY, alignItems: 'center', justifyContent: 'center', gap: 12 },
  centerText: { color: '#fff', fontSize: 16 },
  header: { backgroundColor: NAVY, paddingTop: 52, paddingHorizontal: 20, paddingBottom: 14, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  logo: { color: '#fff', fontSize: 26, fontWeight: '800', letterSpacing: 0.5 },
  logoBig: { color: '#fff', fontSize: 48, fontWeight: '800', letterSpacing: 0.5 },
  headerSub: { color: '#B9CBE8', fontSize: 13, marginTop: 2 },
  badge: { borderRadius: 999, paddingHorizontal: 12, paddingVertical: 7 },
  badgeOn: { backgroundColor: '#0E5C3F' }, badgeOff: { backgroundColor: '#8A5A00' },
  badgeText: { color: '#fff', fontSize: 12, fontWeight: '700' },
  modeBar: { backgroundColor: '#DCE9FB', color: NAVY, fontSize: 12, fontWeight: '600', paddingHorizontal: 20, paddingVertical: 7 },
  body: { flex: 1 },
  page: { padding: 20, paddingBottom: 36, gap: 12 },
  signInWrap: { flexGrow: 1, backgroundColor: NAVY, padding: 24, paddingTop: 72, gap: 10 },
  tagline: { color: '#D6E4F8', fontSize: 17, lineHeight: 24 },
  demoNote: { color: '#FFD98A', fontSize: 13, fontWeight: '600', marginBottom: 12 },
  h1: { fontSize: 26, fontWeight: '800', color: INK },
  h2: { fontSize: 18, fontWeight: '700', color: INK, marginTop: 8 },
  label: { color: '#D6E4F8', fontWeight: '700', fontSize: 14 },
  labelLight: { color: INK, fontWeight: '700', fontSize: 14 },
  labelDark: { color: INK, fontWeight: '700', fontSize: 14 },
  input: { backgroundColor: '#fff', borderColor: '#C3D3EC', borderWidth: 1, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 13, fontSize: 16, color: INK, minHeight: 50 },
  primaryBtn: { backgroundColor: BLUE, borderRadius: 12, minHeight: 52, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 16 },
  primaryBtnText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  secondaryBtn: { backgroundColor: '#fff', borderColor: '#C3D3EC', borderWidth: 1, borderRadius: 12, minHeight: 50, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 16, marginTop: 8 },
  secondaryBtnText: { color: NAVY, fontSize: 15, fontWeight: '700' },
  dangerBtn: { backgroundColor: '#FFF1F1', borderColor: '#E5A3A3', borderWidth: 1, borderRadius: 12, minHeight: 50, alignItems: 'center', justifyContent: 'center' },
  dangerBtnText: { color: '#9B1C1C', fontSize: 15, fontWeight: '700' },
  error: { color: '#C81E1E', fontSize: 14, fontWeight: '600' },
  card: { backgroundColor: '#fff', borderRadius: 16, padding: 16, gap: 6, borderColor: '#D8E4F5', borderWidth: 1 },
  cardTitle: { fontSize: 16, fontWeight: '700', color: INK },
  bodyText: { fontSize: 15, lineHeight: 22, color: '#2B3D5C' },
  bodyTextLight: { fontSize: 15, lineHeight: 22, color: INK },
  muted: { fontSize: 13, lineHeight: 19, color: '#64748F' },
  rowWrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  quick: { backgroundColor: NAVY, borderRadius: 14, minHeight: 56, paddingHorizontal: 16, justifyContent: 'center', flexGrow: 1 },
  quickText: { color: '#fff', fontSize: 15, fontWeight: '700' },
  chip: { backgroundColor: '#173A75', borderRadius: 999, paddingHorizontal: 14, minHeight: 44, justifyContent: 'center' },
  chipText: { color: '#fff', fontWeight: '700' },
  chipLight: { backgroundColor: '#fff', borderColor: '#C3D3EC', borderWidth: 1, borderRadius: 999, paddingHorizontal: 14, minHeight: 44, justifyContent: 'center' },
  chipLightText: { color: NAVY, fontWeight: '600', fontSize: 14 },
  chipActive: { backgroundColor: BLUE, borderColor: BLUE },
  chipActiveText: { color: '#fff' },
  camera: { flex: 1, minHeight: 320 },
  chatBubble: { borderRadius: 16, padding: 14, gap: 8 },
  chatAi: { backgroundColor: '#fff', borderColor: '#D8E4F5', borderWidth: 1 },
  chatUser: { backgroundColor: NAVY, alignSelf: 'flex-end', maxWidth: '88%' },
  chatUserText: { color: '#fff', fontSize: 15, lineHeight: 22 },
  safety: { backgroundColor: '#FFF3D6', color: '#7A4D00', fontWeight: '700', fontSize: 14, lineHeight: 20, padding: 10, borderRadius: 10, overflow: 'hidden' },
  insufficient: { color: '#9B1C1C', fontWeight: '800', fontSize: 13, textTransform: 'uppercase' },
  switchRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', minHeight: 48 },
  tabBar: { flexDirection: 'row', backgroundColor: '#fff', borderTopColor: '#D8E4F5', borderTopWidth: 1, paddingBottom: 18, paddingTop: 6 },
  tab: { flex: 1, minHeight: 56, alignItems: 'center', justifyContent: 'center', gap: 2, borderRadius: 12 },
  tabActive: { backgroundColor: '#E3EDFD' },
  tabIcon: { fontSize: 19, color: '#64748F' },
  tabLabel: { fontSize: 10, fontWeight: '600', color: '#64748F', textAlign: 'center' },
  tabTextActive: { color: BLUE },
});
