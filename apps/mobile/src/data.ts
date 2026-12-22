/**
 * FieldIQ seed data — SYNTHETIC / DEMO ONLY.
 * No real plant, customer, manual, or specification data.
 * Manual excerpts are invented for demonstration and must never be
 * used to operate real equipment. Always follow your site's
 * approved procedures and the manufacturer's current manual.
 */

export type Role = 'technician' | 'engineer' | 'manager';

export interface DemoUser {
  id: string;
  name: string;
  email: string;
  role: Role;
  /** Demo-only password hint shown in the app. Not a real credential. */
  demoPassword: string;
  /** Synthetic backend demo password, used only when EXPO_PUBLIC_API_URL is set. */
  backendPassword: string;
}

export type EquipmentStatus = 'operational' | 'degraded' | 'down' | 'maintenance';

export interface Equipment {
  id: string; // e.g. EQ-1001 — also the QR payload value
  name: string;
  type: string;
  location: string;
  status: EquipmentStatus;
  manufacturer: string;
  model: string;
  serial: string;
  installed: string;
  lastService: string;
  nextService: string;
  history: { date: string; title: string; detail: string }[];
}

export interface ManualChunk {
  id: string;
  equipmentId: string;
  doc: string;
  page: number;
  section: string;
  text: string;
  keywords: string[];
}

export type WorkOrderStatus =
  | 'open' | 'in_progress' | 'waiting_for_approval' | 'completed' | 'cancelled'
  | 'blocked' | 'done'; // blocked/done: legacy cached values, mapped on load
export type Priority = 'low' | 'medium' | 'high' | 'critical';

export interface WorkOrderNote { id: string; author: string; text: string; at: string }
export interface WorkOrderAttachment {
  id: string; filename: string; sizeBytes?: number; uri?: string;
  uploadedBy: string; uploadedAt: string; syncState: 'synced' | 'pending' | 'failed';
}
export interface MaintenanceReport {
  status: 'draft' | 'approved' | 'changes_requested';
  reviewRequired: boolean; generatedAt: string;
  findings: string; actionsTaken: string; partsUsed: string[];
  approvedBy?: string; reviewerNotes?: string;
}
export interface WorkOrder {
  id: string;
  title: string;
  equipmentId: string;
  description: string;
  status: WorkOrderStatus;
  priority: Priority;
  assignee: string;
  due: string;
  createdAt: string;
  syncState: 'synced' | 'pending' | 'failed';
  notes?: WorkOrderNote[];
  attachments?: WorkOrderAttachment[];
  findings?: string;
  actionsTaken?: string;
  partsUsed?: string[];
  report?: MaintenanceReport;
  version?: number;
}

export interface DemoDocument {
  id: string; title: string; equipmentId: string | null;
  status: 'queued' | 'processing' | 'completed' | 'failed' | 'superseded';
  version: number; chunkCount: number; accessLevel: string; error?: string;
}

export const SEED_DOCUMENTS: DemoDocument[] = [
  { id: 'doc-pump-manual', title: 'Centrifugal Pump Operations Manual', equipmentId: 'EQ-1001', status: 'completed', version: 1, chunkCount: 3, accessLevel: 'internal' },
  { id: 'doc-compressor-manual', title: 'Air Compressor Service Manual', equipmentId: 'EQ-1002', status: 'completed', version: 1, chunkCount: 2, accessLevel: 'internal' },
  { id: 'doc-safety-procedures', title: 'Site Safety Procedures', equipmentId: null, status: 'completed', version: 1, chunkCount: 1, accessLevel: 'internal' },
];

export const DEMO_USERS: DemoUser[] = [
  { id: 'u-tech', name: 'Alex Rivera (Demo)', email: 'tech@fieldiq.demo', role: 'technician', demoPassword: 'demo', backendPassword: 'tech1234' },
  { id: 'u-eng', name: 'Sam Chen (Demo)', email: 'engineer@fieldiq.demo', role: 'engineer', demoPassword: 'demo', backendPassword: 'eng1234' },
  { id: 'u-mgr', name: 'Jordan Lee (Demo)', email: 'manager@fieldiq.demo', role: 'manager', demoPassword: 'demo', backendPassword: 'mgr1234' },
];

export const SEED_EQUIPMENT: Equipment[] = [
  {
    id: 'EQ-1001',
    name: 'Cooling Water Pump P-101',
    type: 'Centrifugal Pump',
    location: 'Utilities — Bay A (Demo)',
    status: 'operational',
    manufacturer: 'DemoFlow Industries',
    model: 'DF-CP 200 (synthetic)',
    serial: 'DEMO-1001',
    installed: '2022-03-14',
    lastService: '2026-11-02',
    nextService: '2027-02-02',
    history: [
      { date: '2026-11-02', title: 'Quarterly inspection', detail: 'Seal area dry, no abnormal noise noted in demo record.' },
      { date: '2026-08-18', title: 'Coupling guard refitted', detail: 'Guard refitted after alignment check in demo record.' },
      { date: '2026-05-06', title: 'Bearing lubrication', detail: 'Lubrication completed per demo schedule.' },
    ],
  },
  {
    id: 'EQ-1002',
    name: 'Instrument Air Compressor C-201',
    type: 'Rotary Screw Compressor',
    location: 'Utilities — Bay B (Demo)',
    status: 'degraded',
    manufacturer: 'DemoAir Systems',
    model: 'DA-RS 75 (synthetic)',
    serial: 'DEMO-1002',
    installed: '2021-09-01',
    lastService: '2026-10-11',
    nextService: '2027-01-11',
    history: [
      { date: '2026-12-10', title: 'High discharge temperature alarm', detail: 'Alarm logged; cooler fins reported dusty in demo record.' },
      { date: '2026-10-11', title: 'Filter change', detail: 'Air filter replaced in demo record.' },
    ],
  },
  {
    id: 'EQ-1003',
    name: 'Packaging Conveyor CV-301',
    type: 'Belt Conveyor',
    location: 'Packaging — Line 3 (Demo)',
    status: 'maintenance',
    manufacturer: 'DemoConvey Co.',
    model: 'DC-BC 900 (synthetic)',
    serial: 'DEMO-1003',
    installed: '2023-01-20',
    lastService: '2026-12-01',
    nextService: '2027-03-01',
    history: [
      { date: '2026-12-01', title: 'Belt tracking adjustment', detail: 'Belt re-centred; idlers inspected in demo record.' },
      { date: '2026-09-15', title: 'Emergency stop test', detail: 'E-stop function tested in demo record.' },
    ],
  },
];

export const MANUAL_CHUNKS: ManualChunk[] = [
  {
    id: 'mc-1001-1', equipmentId: 'EQ-1001', doc: 'DF-CP200 Demo Manual (synthetic)', page: 12, section: 'Pre-start checks',
    text: 'Before starting pump P-101, confirm the suction valve is open, the discharge path is lined up, the coupling guard is fitted, and the seal area shows no visible leak. Never run the pump dry.',
    keywords: ['start', 'pre-start', 'suction', 'guard', 'dry', 'leak', 'seal', 'pump'],
  },
  {
    id: 'mc-1001-2', equipmentId: 'EQ-1001', doc: 'DF-CP200 Demo Manual (synthetic)', page: 24, section: 'Cavitation symptoms',
    text: 'A rattling or gravel-like noise with fluctuating discharge pressure can indicate cavitation. Reduce load if your site procedure allows, check suction strainer condition and liquid level, and escalate to a supervisor if the noise persists.',
    keywords: ['cavitation', 'noise', 'rattling', 'pressure', 'strainer', 'vibration', 'pump'],
  },
  {
    id: 'mc-1001-3', equipmentId: 'EQ-1001', doc: 'DF-CP200 Demo Manual (synthetic)', page: 31, section: 'Mechanical seal leak',
    text: 'If the mechanical seal leaks beyond an occasional drip, do not tighten the gland while the pump is running. Isolate and depressurise following lockout/tagout, then raise a work order for seal replacement.',
    keywords: ['seal', 'leak', 'drip', 'gland', 'lockout', 'isolate', 'pump'],
  },
  {
    id: 'mc-1002-1', equipmentId: 'EQ-1002', doc: 'DA-RS75 Demo Manual (synthetic)', page: 18, section: 'High discharge temperature',
    text: 'High discharge temperature on compressor C-201 is commonly associated with a fouled cooler, low oil level, or blocked ventilation. Check cooler cleanliness and room ventilation first; stop the machine and escalate if temperature keeps rising.',
    keywords: ['temperature', 'hot', 'overheat', 'cooler', 'oil', 'ventilation', 'compressor', 'alarm'],
  },
  {
    id: 'mc-1002-2', equipmentId: 'EQ-1002', doc: 'DA-RS75 Demo Manual (synthetic)', page: 9, section: 'Daily checks',
    text: 'Daily checks for C-201: oil level in the sight glass, condensate drain operation, unusual noise, and any oil or air leaks. Record findings in the shift log.',
    keywords: ['daily', 'check', 'oil', 'condensate', 'drain', 'leak', 'compressor'],
  },
  {
    id: 'mc-1002-3', equipmentId: 'EQ-1002', doc: 'DA-RS75 Demo Manual (synthetic)', page: 27, section: 'Pressure relief',
    text: 'Never adjust or block the pressure relief valve. If it lifts repeatedly, take the compressor out of service per site procedure and escalate immediately.',
    keywords: ['relief', 'valve', 'pressure', 'safety', 'compressor'],
  },
  {
    id: 'mc-1003-1', equipmentId: 'EQ-1003', doc: 'DC-BC900 Demo Manual (synthetic)', page: 14, section: 'Belt tracking',
    text: 'If conveyor CV-301 belt tracks to one side, stop the belt, apply lockout/tagout, and inspect for material build-up on idlers and pulleys before adjusting tracking. Never reach into a moving belt.',
    keywords: ['belt', 'tracking', 'idler', 'pulley', 'conveyor', 'alignment'],
  },
  {
    id: 'mc-1003-2', equipmentId: 'EQ-1003', doc: 'DC-BC900 Demo Manual (synthetic)', page: 6, section: 'Emergency stop',
    text: 'Test the emergency stop and pull-cord switches on CV-301 at the interval in your site plan. A failed test means the conveyor stays out of service until repaired.',
    keywords: ['emergency', 'stop', 'e-stop', 'pull-cord', 'safety', 'conveyor', 'test'],
  },
  {
    id: 'mc-1003-3', equipmentId: 'EQ-1003', doc: 'DC-BC900 Demo Manual (synthetic)', page: 20, section: 'Motor trip',
    text: 'If the CV-301 drive motor trips repeatedly, do not keep resetting it. Check for a jammed belt or overloaded line under lockout/tagout and raise a work order.',
    keywords: ['motor', 'trip', 'reset', 'jam', 'overload', 'conveyor'],
  },
];

export const SEED_WORK_ORDERS: WorkOrder[] = [
  {
    id: 'WO-2001', title: 'Inspect C-201 cooler fins', equipmentId: 'EQ-1002',
    description: 'High discharge temperature alarm on 2026-12-10. Inspect and clean cooler per site procedure.',
    status: 'open', priority: 'high', assignee: 'Alex Rivera (Demo)', due: '2026-12-23',
    createdAt: '2026-12-11T09:00:00.000Z', syncState: 'synced',
  },
  {
    id: 'WO-2002', title: 'P-101 seal area check', equipmentId: 'EQ-1001',
    description: 'Routine visual check of mechanical seal area for leaks.',
    status: 'in_progress', priority: 'medium', assignee: 'Alex Rivera (Demo)', due: '2026-12-24',
    createdAt: '2026-12-15T09:00:00.000Z', syncState: 'synced',
  },
  {
    id: 'WO-2003', title: 'CV-301 e-stop test due', equipmentId: 'EQ-1003',
    description: 'Perform emergency stop and pull-cord test; record result.',
    status: 'open', priority: 'critical', assignee: 'Sam Chen (Demo)', due: '2026-12-22',
    createdAt: '2026-12-16T09:00:00.000Z', syncState: 'synced',
  },
];
