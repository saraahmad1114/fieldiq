/**
 * FieldIQ pure logic — no React Native imports, unit-testable in Node.
 * AI answers are grounded/extractive: text comes only from supplied
 * manual chunks, with citations. No invented specifications.
 */
import type { Equipment, ManualChunk, Priority, WorkOrder, WorkOrderStatus } from './data';

export function searchEquipment(list: Equipment[], query: string): Equipment[] {
  const q = query.trim().toLowerCase();
  if (!q) return list;
  return list.filter((e) =>
    [e.id, e.name, e.type, e.location, e.manufacturer, e.model, e.status]
      .join(' ').toLowerCase().includes(q),
  );
}

/** Accept raw "EQ-1001", a URL containing it, or "fieldiq://equipment/EQ-1001". */
export function resolveQr(payload: string, list: Equipment[]): Equipment | null {
  if (!payload) return null;
  const upper = payload.trim().toUpperCase();
  const match = upper.match(/EQ-\d{4}/);
  const id = match ? match[0] : upper;
  return list.find((e) => e.id.toUpperCase() === id) ?? null;
}

const STOP = new Set(['the','a','an','is','are','what','why','how','do','does','i','to','of','on','in','for','and','or','my','it','this','that','when','should','can','with']);

export function tokenize(text: string): string[] {
  return text.toLowerCase().replace(/[^a-z0-9\s-]/g, ' ').split(/\s+/)
    .filter((t) => t.length > 2 && !STOP.has(t));
}

export interface ScoredChunk { chunk: ManualChunk; score: number }

export function retrieveChunks(
  question: string, chunks: ManualChunk[], equipmentId?: string | null, limit = 3,
): ScoredChunk[] {
  const tokens = tokenize(question);
  if (!tokens.length) return [];
  const pool = equipmentId ? chunks.filter((c) => c.equipmentId === equipmentId) : chunks;
  return pool
    .map((chunk) => {
      let score = 0;
      const hay = `${chunk.section} ${chunk.text}`.toLowerCase();
      for (const t of tokens) {
        if (chunk.keywords.some((k) => k.toLowerCase() === t)) score += 3;
        else if (chunk.keywords.some((k) => k.toLowerCase().includes(t) || t.includes(k.toLowerCase()))) score += 1;
        if (hay.includes(t)) score += 1;
      }
      return { chunk, score };
    })
    .filter((s) => s.score >= 3)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit);
}

export const HIGH_RISK_TERMS = [
  'lockout', 'tagout', 'loto', 'energised', 'energized', 'live wire', 'high voltage',
  'confined space', 'pressure relief', 'relief valve', 'bypass', 'override safety',
  'disable alarm', 'gas leak', 'fire', 'explosion', 'ammonia', 'hydrogen',
  'work at height', 'scaffold', 'crane lift', 'hot work', 'welding',
];

export function safetyWarningFor(text: string): string | null {
  const lower = text.toLowerCase();
  const hit = HIGH_RISK_TERMS.find((t) => lower.includes(t));
  if (!hit) return null;
  return `⚠ Safety: this involves "${hit}". Stop and follow your site's approved procedure, permit, and lockout/tagout rules. Do not rely on this app for safety-critical decisions — escalate to a supervisor.`;
}

export interface Citation {
  doc: string; page: number; section: string; equipmentId: string;
  chunkId?: string; documentId?: string; excerpt?: string;
}
export interface Answer {
  text: string;
  citations: Citation[];
  insufficientEvidence: boolean;
  safetyWarning: string | null;
  suggestedFollowUps: string[];
}

export function suggestedFollowUps(
  chunks: { doc: string }[], equipmentId?: string | null,
): string[] {
  if (!chunks.length) {
    return ['Which manual covers this equipment?',
      'What should I record before escalating?'];
  }
  const out = [`What else does the ${chunks[0].doc} say about this?`];
  if (equipmentId) {
    out.push(`What is the maintenance history for ${equipmentId}?`);
    out.push(`Create a work order for ${equipmentId} from this finding`);
  }
  out.push('What safety precautions apply before starting this work?');
  return out.slice(0, 3);
}

export function answerQuestion(
  question: string, chunks: ManualChunk[], equipmentId?: string | null,
): Answer {
  const safetyWarning = safetyWarningFor(question);
  const found = retrieveChunks(question, chunks, equipmentId);
  if (!found.length) {
    return {
      text: 'I don\'t have enough evidence in the available manuals to answer that. I won\'t guess at specifications or procedures. Try rephrasing, select the equipment for context, check the full manual, or escalate to a supervisor.',
      citations: [], insufficientEvidence: true, safetyWarning,
      suggestedFollowUps: suggestedFollowUps([], equipmentId),
    };
  }
  const parts = found.map(({ chunk }) => chunk.text);
  const citations = found.map(({ chunk }) => ({
    doc: chunk.doc, page: chunk.page, section: chunk.section,
    equipmentId: chunk.equipmentId, chunkId: chunk.id, excerpt: chunk.text,
  }));
  const citeLine = citations.map((c, i) => `[${i + 1}] ${c.doc}, p.${c.page} — ${c.section}`).join('\n');
  return {
    text: `${parts.join('\n\n')}\n\nSources:\n${citeLine}\n\n(Demo manuals are synthetic. Always verify against the manufacturer's current manual and site procedure.)`,
    citations, insufficientEvidence: false,
    safetyWarning: safetyWarning ?? safetyWarningFor(parts.join(' ')),
    suggestedFollowUps: suggestedFollowUps(citations, equipmentId),
  };
}

export interface WorkOrderDraft {
  title: string; equipmentId: string; description: string;
  priority: Priority; due: string;
}

export function validateWorkOrder(d: WorkOrderDraft, equipment: Equipment[]): string[] {
  const errors: string[] = [];
  if (d.title.trim().length < 4) errors.push('Title must be at least 4 characters.');
  if (!equipment.some((e) => e.id === d.equipmentId)) errors.push('Select a valid equipment item.');
  if (d.description.trim().length < 10) errors.push('Description must be at least 10 characters.');
  if (!['low', 'medium', 'high', 'critical'].includes(d.priority)) errors.push('Select a priority.');
  if (d.due && !/^\d{4}-\d{2}-\d{2}$/.test(d.due)) errors.push('Due date must be YYYY-MM-DD.');
  return errors;
}

export function filterWorkOrders(
  list: WorkOrder[], opts: { status?: WorkOrderStatus | 'all'; query?: string; assignee?: string },
): WorkOrder[] {
  const q = (opts.query ?? '').trim().toLowerCase();
  return list.filter((w) => {
    if (opts.status && opts.status !== 'all' && w.status !== opts.status) return false;
    if (opts.assignee && w.assignee !== opts.assignee) return false;
    if (q && !`${w.id} ${w.title} ${w.equipmentId} ${w.description}`.toLowerCase().includes(q)) return false;
    return true;
  });
}

export const WORK_ORDER_STATUSES: WorkOrderStatus[] = [
  'open', 'in_progress', 'waiting_for_approval', 'completed', 'cancelled',
];
export const STATUS_LABEL: Record<WorkOrderStatus, string> = {
  open: 'Open', in_progress: 'In Progress',
  waiting_for_approval: 'Waiting for Approval', completed: 'Completed',
  cancelled: 'Cancelled', blocked: 'Waiting for Approval', done: 'Completed',
};
export const NEXT_STATUS: Record<WorkOrderStatus, WorkOrderStatus> = {
  open: 'in_progress', in_progress: 'waiting_for_approval',
  waiting_for_approval: 'completed', completed: 'completed',
  cancelled: 'open', blocked: 'in_progress', done: 'completed',
};
export function normaliseStatus(s: WorkOrderStatus): WorkOrderStatus {
  if (s === 'blocked') return 'waiting_for_approval';
  if (s === 'done') return 'completed';
  return s;
}

/* ---------------- Sync queue ---------------- */
export type SyncState = 'pending' | 'synced' | 'failed';
export interface SyncItem {
  id: string;
  kind: 'work_order_create' | 'work_order_status' | 'feedback'
    | 'work_order_note' | 'attachment' | 'report_approve' | 'document_upload'
    | 'analytics_event';
  payload: Record<string, unknown>;
  state: SyncState;
  attempts: number;
  createdAt: string;
  lastError?: string;
}
export type SyncAction =
  | { type: 'enqueue'; item: SyncItem }
  | { type: 'markSynced'; id: string }
  | { type: 'markFailed'; id: string; error: string }
  | { type: 'retry'; id: string }
  | { type: 'clearSynced' };

export function syncReducer(state: SyncItem[], action: SyncAction): SyncItem[] {
  switch (action.type) {
    case 'enqueue':
      return state.some((s) => s.id === action.item.id) ? state : [...state, action.item];
    case 'markSynced':
      return state.map((s) => (s.id === action.id ? { ...s, state: 'synced' as const, lastError: undefined } : s));
    case 'markFailed':
      return state.map((s) => (s.id === action.id
        ? { ...s, state: 'failed' as const, attempts: s.attempts + 1, lastError: action.error } : s));
    case 'retry':
      return state.map((s) => (s.id === action.id ? { ...s, state: 'pending' as const } : s));
    case 'clearSynced':
      return state.filter((s) => s.state !== 'synced');
    default:
      return state;
  }
}

export function makeSyncItem(kind: SyncItem['kind'], payload: Record<string, unknown>): SyncItem {
  return {
    id: `sync-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    kind, payload, state: 'pending', attempts: 0, createdAt: new Date().toISOString(),
  };
}
