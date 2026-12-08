import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import { encodeWav, wavBuffer } from '../components/voice/wav';
import { dashboardHandlers, makePatient, mockFetch, ok, renderApp } from '../test/utils';

beforeEach(() => {
  setAccessToken(null);
  URL.createObjectURL = vi.fn(() => 'blob:voice');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function rec(overrides = {}) {
  return {
    id: 'v1', patient_id: 'p1', title: 'Morning medicine', status: 'approved', creator_role: 'caretaker',
    created_by_me: true, created_by_name: 'Veni', is_default: false, duration_s: 3.2, size_bytes: 102444,
    device_format: 'wav_pcm_s16le_mono_16000', assigned_schedule_ids: [], on_device: false, reject_reason: null,
    created_at: '2026-12-07T10:00:00Z', approved_at: '2026-12-07T10:00:00Z', ...overrides,
  };
}

const LIMITS = { max_seconds: 15, max_approved: 6, approved_count: 1, max_upload_mb: 4, device_format: 'wav_pcm_s16le_mono_16000', device_bytes_per_clip_max: 480044 };
const SCHEDULE = {
  id: 's1', patient_id: 'p1', medication_id: 'm1', medication_name: 'Metformin', medication_status: 'active',
  times: ['08:00'], days_of_week: [0, 1, 2, 3, 4, 5, 6], days_text: 'Every day', start_date: '2026-12-01',
  end_date: null, grace_minutes: 60, status: 'active', timezone: 'Asia/Kolkata', voice_recording_id: null,
  created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z',
};

function handlers(role, recs, extra = {}) {
  const patient = makePatient({}, role);
  return {
    ...dashboardHandlers(role, { patients: [patient] }),
    'GET /api/patients/p1': ok(patient),
    'GET /api/patients/p1/voice-recordings': ok(recs),
    'GET /api/patients/p1/voice-recordings/limits': ok(LIMITS),
    'GET /api/patients/p1/schedules': ok([SCHEDULE]),
    ...extra,
  };
}

describe('WAV encoding', () => {
  it('writes a valid 16-bit mono PCM header', () => {
    expect(encodeWav(new Float32Array(4), 16000).type).toBe('audio/wav');
    const buf = wavBuffer(new Float32Array([0, 1, -1, 0.5]), 48000);
    const v = new DataView(buf);
    const tag = (o) => String.fromCharCode(...new Uint8Array(buf, o, 4));
    expect(tag(0)).toBe('RIFF');
    expect(tag(8)).toBe('WAVE');
    expect(v.getUint16(20, true)).toBe(1); // PCM
    expect(v.getUint16(22, true)).toBe(1); // mono
    expect(v.getUint32(24, true)).toBe(48000);
    expect(v.getUint16(34, true)).toBe(16);
    expect(v.getUint32(40, true)).toBe(8);
    expect(v.getInt16(46, true)).toBe(32767);
    expect(v.getInt16(48, true)).toBe(-32768);
  });
});

describe('Voice reminders page', () => {
  it('caretaker approves a guardian message and assigns a message to a medicine time', async () => {
    const fetch = mockFetch(handlers('caretaker', [
      rec(),
      rec({ id: 'v2', title: 'From Vijay', status: 'pending_approval', creator_role: 'guardian', created_by_me: false, created_by_name: 'Vijay' }),
    ], {
      'POST /api/patients/p1/voice-recordings/v2/approve': ok(rec({ id: 'v2' })),
      'PUT /api/patients/p1/schedules/s1/voice': ok({ ...SCHEDULE, voice_recording_id: 'v1' }),
    }));
    renderApp('/caretaker/patients/p1/voice');
    expect(await screen.findByText('Waiting for approval')).toBeInTheDocument();
    expect(screen.getByText('Not on the device yet')).toBeInTheDocument();
    expect(await screen.findByText(/1 of 6 approved messages used/)).toBeInTheDocument();
    const pending = screen.getByText('From Vijay').closest('li');
    await userEvent.click(within(pending).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(fetch.mock.calls.some(([u, i]) => u.endsWith('/v2/approve') && i.method === 'POST')).toBe(true));

    await userEvent.selectOptions(await screen.findByLabelText('Message for Metformin'), 'v1');
    await waitFor(() => expect(fetch.mock.calls.some(([u, i]) => u.endsWith('/schedules/s1/voice') && i.method === 'PUT')).toBe(true));
    const [, init] = fetch.mock.calls.find(([u]) => u.endsWith('/schedules/s1/voice'));
    expect(JSON.parse(init.body)).toEqual({ recording_id: 'v1' });
    expect(await screen.findByText(/device downloads it on its next sync/)).toBeInTheDocument();
  });

  it('guardian sees only recording tools, uploads a WAV and is told it needs approval', async () => {
    const fetch = mockFetch(handlers('guardian', [], {
      'POST /api/patients/p1/voice-recordings': ok(rec({ status: 'pending_approval', creator_role: 'guardian' }), 201),
    }));
    renderApp('/guardian/patients/p1/voice');
    expect(await screen.findByText('Your messages')).toBeInTheDocument();
    expect(screen.queryByText('Which message plays for each medicine time')).not.toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText('WAV file'), new File(['RIFF'], 'hello.wav', { type: 'audio/wav' }));
    expect(screen.getByLabelText('Preview of your recording')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save message' }));
    expect(await screen.findByText(/short title/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Title'), 'Hello Amma');
    await userEvent.click(screen.getByRole('button', { name: 'Save message' }));
    expect(await screen.findByText(/waiting for the caretaker’s approval/)).toBeInTheDocument();
    const [, init] = fetch.mock.calls.find(([u, i]) => u.endsWith('/voice-recordings') && i?.method === 'POST');
    expect(init.body).toBeInstanceOf(FormData);
    expect(init.body.get('title')).toBe('Hello Amma');
  });

  it('guardian without record_voice permission cannot record', async () => {
    const patient = makePatient({}, 'guardian');
    patient.my_access.permissions.record_voice = false;
    mockFetch({ ...dashboardHandlers('guardian', { patients: [patient] }), 'GET /api/patients/p1': ok(patient) });
    renderApp('/guardian/patients/p1/voice');
    expect(await screen.findByText(/do not have permission to record/)).toBeInTheDocument();
  });

  it('explains when the microphone is blocked', async () => {
    mockFetch(handlers('caretaker', []));
    vi.stubGlobal('AudioContext', vi.fn());
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true, value: { getUserMedia: vi.fn().mockRejectedValue(new Error('denied')) },
    });
    renderApp('/caretaker/patients/p1/voice');
    await userEvent.click(await screen.findByRole('button', { name: '● Start recording' }));
    expect(await screen.findByText(/Microphone access was blocked/)).toBeInTheDocument();
  });

  it('records with the microphone, stops and offers a preview', async () => {
    mockFetch(handlers('caretaker', []));
    const processor = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null };
    const stopTrack = vi.fn();
    class FakeCtx {
      sampleRate = 48000;
      destination = {};
      createMediaStreamSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
      createScriptProcessor() { return processor; }
      close() {}
    }
    vi.stubGlobal('AudioContext', FakeCtx);
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true, value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: stopTrack }] }) },
    });
    renderApp('/caretaker/patients/p1/voice');
    await userEvent.click(await screen.findByRole('button', { name: '● Start recording' }));
    expect(await screen.findByText(/Recording…/)).toBeInTheDocument();
    act(() => processor.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(4096).fill(0.2) } }));
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }));
    expect(screen.getByLabelText('Preview of your recording')).toBeInTheDocument();
    expect(stopTrack).toHaveBeenCalled(); // microphone released
    expect(screen.getByRole('button', { name: 'Record again' })).toBeInTheDocument();
  });
});
