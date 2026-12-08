import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import DoseList from '../components/medications/DoseList';
import { timeAgo } from './caretaker/Devices';
import { dashboardHandlers, fail, makePatient, mockFetch, ok, renderApp } from '../test/utils';
import { render } from '@testing-library/react';

beforeEach(() => setAccessToken(null));
afterEach(() => vi.restoreAllMocks());

function makeDevice(overrides = {}) {
  return {
    id: 'dev1', device_uid: 'ESP32-AABBCC', label: 'Bedroom', status: 'paired', patient_id: 'p1',
    patient_name: 'Radha Krishnan', firmware_version: '1.0.0', online: true, connection: 'online',
    last_seen_at: new Date(Date.now() - 120_000).toISOString(),
    last_heartbeat: { battery_pct: 81, wifi_rssi: -60, storage_free_kb: 3000, queue_len: 0, time_valid: true, config_version: 4 },
    applied_config_version: 4, latest_config_version: 4, config_in_sync: true, sync_status: 'up_to_date',
    last_event_at: null, paired_at: '2026-12-06T10:00:00Z', revoked_at: null, revoke_reason: null,
    ...overrides,
  };
}

const bodyOf = (fetch, method, path) => {
  const call = fetch.mock.calls.find(([url, init]) => url.includes(path) && (init?.method || 'GET') === method);
  return call ? JSON.parse(call[1].body) : undefined;
};

function handlers(extra = {}, devices = [makeDevice()]) {
  return {
    ...dashboardHandlers('caretaker', { patients: [makePatient()] }),
    'GET /api/devices': ok(devices),
    ...extra,
  };
}

describe('devices page', () => {
  it('lists devices with patient, connection, last seen and sync status, without secrets', async () => {
    mockFetch(handlers({}, [
      makeDevice(),
      makeDevice({ id: 'dev2', device_uid: 'ESP32-OLD', label: 'Old unit', status: 'revoked', connection: 'revoked',
        online: false, sync_status: 'revoked', revoked_at: '2026-12-05T10:00:00Z', revoke_reason: 'Replaced' }),
    ]));
    renderApp('/caretaker/devices');
    const paired = await screen.findByRole('list', { name: 'Paired devices' });
    const row = within(paired).getByRole('listitem', { name: 'Device Bedroom' });
    expect(within(row).getByText('Online')).toBeInTheDocument();
    expect(within(row).getByText('Radha Krishnan')).toBeInTheDocument();
    expect(within(row).getByText('2 min ago')).toBeInTheDocument();
    expect(within(row).getByText('Up to date')).toBeInTheDocument();
    expect(within(row).getByText('81%')).toBeInTheDocument();
    const revoked = screen.getByRole('list', { name: 'Revoked devices' });
    expect(within(revoked).getByText(/Replaced/)).toBeInTheDocument();
    expect(within(revoked).queryByRole('button', { name: 'Revoke' })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/ehmd_|token|secret/i);
  });

  it('shows offline and pending sync clearly', async () => {
    mockFetch(handlers({}, [makeDevice({ connection: 'offline', online: false, sync_status: 'pending_on_device',
      last_seen_at: new Date(Date.now() - 3 * 3600_000).toISOString() })]));
    renderApp('/caretaker/devices');
    expect(await screen.findByText('Offline')).toBeInTheDocument();
    expect(screen.getByText('Schedule change pending on device')).toBeInTheDocument();
    expect(screen.getByText('3 h ago')).toBeInTheDocument();
  });

  it('validates and pairs a device with a patient', async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(handlers({
      'POST /api/patients/p1/devices/pair': ok(makeDevice({ id: 'dev3', label: 'Kitchen' }), 201),
    }, []));
    renderApp('/caretaker/devices');
    expect(await screen.findByText('No devices paired yet.')).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Pair a device' });
    await user.type(within(form).getByLabelText('Pairing code'), '12ab');
    await user.click(within(form).getByRole('button', { name: 'Pair device' }));
    expect(await within(form).findByText('Enter the 6-digit code shown on the device screen')).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/devices/pair')).toBeUndefined();
    const code = within(form).getByLabelText('Pairing code');
    await user.clear(code);
    await user.type(code, '482 913');
    await user.type(within(form).getByLabelText(/Name/), 'Kitchen');
    await user.click(within(form).getByRole('button', { name: 'Pair device' }));
    expect(await screen.findByText('Paired Kitchen with Radha Krishnan.')).toBeInTheDocument();
    expect(bodyOf(fetch, 'POST', '/devices/pair')).toEqual({ pairing_code: '482913', label: 'Kitchen' });
  });

  it('shows the server error for a wrong or expired code', async () => {
    const user = userEvent.setup();
    mockFetch(handlers({
      'POST /api/patients/p1/devices/pair': fail(400, 'invalid_pairing_code', 'That code is not valid or has expired.'),
    }, []));
    renderApp('/caretaker/devices');
    const form = await screen.findByRole('form', { name: 'Pair a device' });
    await user.type(within(form).getByLabelText('Pairing code'), '000000');
    await user.click(within(form).getByRole('button', { name: 'Pair device' }));
    expect(await screen.findByText('That code is not valid or has expired.')).toBeInTheDocument();
  });

  it('revokes only after confirmation', async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(handlers({
      'POST /api/patients/p1/devices/dev1/revoke': ok(makeDevice({ status: 'revoked', connection: 'revoked' })),
    }));
    renderApp('/caretaker/devices');
    const row = await screen.findByRole('listitem', { name: 'Device Bedroom' });
    await user.click(within(row).getByRole('button', { name: 'Revoke' }));
    const confirm = within(row).getByRole('group', { name: 'Revoke device' });
    await user.click(within(confirm).getByRole('button', { name: 'Cancel' }));
    expect(bodyOf(fetch, 'POST', '/revoke')).toBeUndefined();
    await user.click(within(row).getByRole('button', { name: 'Revoke' }));
    await user.type(within(row).getByLabelText(/Reason/), 'Lost');
    await user.click(within(row).getByRole('button', { name: 'Yes, revoke' }));
    await waitFor(() => expect(bodyOf(fetch, 'POST', '/revoke')).toEqual({ reason: 'Lost' }));
    expect(await screen.findByText(/was revoked/)).toBeInTheDocument();
  });

  it('sends a sync command and reports when realtime is not configured', async () => {
    const user = userEvent.setup();
    mockFetch(handlers({
      'POST /api/patients/p1/devices/dev1/commands': fail(409, 'realtime_not_enabled', 'Realtime device link is not configured.'),
    }));
    renderApp('/caretaker/devices');
    const row = await screen.findByRole('listitem', { name: 'Device Bedroom' });
    await user.click(within(row).getByRole('button', { name: 'Sync now' }));
    expect(await within(row).findByText('Realtime device link is not configured.')).toBeInTheDocument();
  });

  it('is linked from the caretaker dashboard', async () => {
    mockFetch(handlers({ 'GET /api/alerts': ok([]) }));
    renderApp('/caretaker');
    expect(await screen.findByRole('link', { name: 'Devices' })).toHaveAttribute('href', '/caretaker/devices');
  });

  it('formats last seen', () => {
    const now = Date.parse('2026-12-06T10:00:00Z');
    expect(timeAgo(null, now)).toBe('never');
    expect(timeAgo('2026-12-06T09:59:30Z', now)).toBe('just now');
    expect(timeAgo('2026-12-06T09:45:00Z', now)).toBe('15 min ago');
  });
});

describe('dose list with a device', () => {
  const dose = {
    id: 'd1', dose_key: 's1|2026-12-06|08:00', medication_name: 'Metformin', medication_strength: '500 mg',
    dose_text: '1 tablet', instructions: null, local_date: '2026-12-06', local_time: '08:00', status: 'scheduled',
    last_report: null, allowed_actions: [],
  };

  it('shows unknown instead of missed while the device is offline', () => {
    render(<DoseList doses={[{ ...dose, awaiting_device: true }]} />);
    expect(screen.getByText('Unknown – device offline')).toBeInTheDocument();
    expect(screen.queryByText('Missed')).not.toBeInTheDocument();
  });

  it('labels device acknowledgements as not taken', () => {
    render(<DoseList doses={[{ ...dose, status: 'acknowledged', awaiting_device: false,
      last_report: { type: 'acknowledged', occurred_at: '2026-12-06T02:31:00Z', report_kind: 'device', actor_name: null } }]} />);
    expect(screen.getByText(/Reminder seen at .* \(from the reminder device\)/)).toBeInTheDocument();
    expect(screen.getByText('Seeing a reminder does not mean the medicine was taken.')).toBeInTheDocument();
  });
});
