import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import { dashboardHandlers, makePatient, mockFetch, ok, renderApp } from '../test/utils';

beforeEach(() => {
  setAccessToken(null);
  URL.createObjectURL = vi.fn(() => 'blob:journal');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const TODAY = {
  local_date: '2026-12-07',
  message: 'Every new day is a fresh start.',
  mood_today: null,
  breathing: [{ id: 'gentle', name: 'Gentle breathing', description: 'Simple slow breaths.',
    steps: [{ label: 'Breathe in', seconds: 1 }, { label: 'Breathe out', seconds: 1 }], rounds: 1 }],
  help_contacts: [{ name: 'Emergency', number: '112', note: 'Any emergency' },
    { name: 'Tele-MANAS', number: '14416', note: 'Free, 24 hours' }],
  disclaimer: 'These check-ins help your care team stay in touch. They are not a medical test and do not give a diagnosis.',
};

function entry(o = {}) {
  return { id: 'j1', text: 'Had a nice walk', transcript_source: 'typed', visibility: 'private', has_audio: false,
    audio_duration_s: null, is_mine: true, created_at: '2026-12-07T05:00:00Z', updated_at: '2026-12-07T05:00:00Z', ...o };
}

function patientHandlers(extra = {}) {
  const patient = makePatient({ has_linked_account: true }, 'self');
  return {
    ...dashboardHandlers('patient', { patients: [patient] }),
    'GET /api/patients/p1/wellbeing/today': ok(TODAY),
    'GET /api/patients/p1/wellbeing/journal': ok([]),
    'POST /api/patients/p1/wellbeing/activities': ok({ id: 'a1', type: 'breathing' }, 201),
    ...extra,
  };
}

const lastCall = (fetch, suffix, method) =>
  fetch.mock.calls.filter(([u, i]) => u.endsWith(suffix) && (i?.method || 'GET') === method).at(-1);

describe('Patient wellbeing page', () => {
  it('is reachable from the patient sidebar', async () => {
    mockFetch(patientHandlers());
    renderApp('/patient');
    const nav = await screen.findByRole('navigation', { name: 'Main' });
    await userEvent.click(within(nav).getByRole('link', { name: 'Daily Positive Message' }));
    expect(await screen.findByText(/Every new day is a fresh start/)).toBeInTheDocument();
    await userEvent.click(within(nav).getByRole('link', { name: 'Mood Check-in' }));
    expect(await screen.findByRole('group', { name: 'How are you feeling today?' })).toBeInTheDocument();
  });

  it('keeps the all-in-one wellbeing page with its disclaimer', async () => {
    mockFetch(patientHandlers());
    renderApp('/patient/wellbeing');
    expect(await screen.findByText(/Every new day is a fresh start/)).toBeInTheDocument();
    expect(screen.getByText(/not a medical test/)).toBeInTheDocument();
  });

  it('checks in a mood with an optional note and shows a kind reply', async () => {
    const fetch = mockFetch(patientHandlers({
      'POST /api/patients/p1/wellbeing/moods': ok({
        checkin: { id: 'm1', local_date: '2026-12-07', mood: 2, label: 'Low', note: 'Knee hurts',
          created_at: '2026-12-07T05:00:00Z', updated_at: '2026-12-07T05:00:00Z' },
        reply: 'Thank you for sharing. Some days are harder.', message: TODAY.message,
      }),
    }));
    renderApp('/patient/wellbeing');
    await userEvent.type(await screen.findByLabelText(/Anything you would like to add/), 'Knee hurts');
    const group = screen.getByRole('group', { name: 'How are you feeling today?' });
    await userEvent.click(within(group).getByRole('button', { name: /Low$/ }));
    expect(await screen.findByText(/Some days are harder/)).toBeInTheDocument();
    expect(JSON.parse(lastCall(fetch, '/wellbeing/moods', 'POST')[1].body)).toEqual({ mood: 2, note: 'Knee hurts' });
    expect(within(group).getByRole('button', { name: /Low$/ })).toHaveAttribute('aria-pressed', 'true');
  });

  it('saves a typed journal entry with the chosen sharing level', async () => {
    const fetch = mockFetch(patientHandlers({
      'POST /api/patients/p1/wellbeing/journal': ok(entry({ visibility: 'caretaker' }), 201),
    }));
    renderApp('/patient/wellbeing');
    await userEvent.click(await screen.findByRole('button', { name: 'Save my entry' }));
    expect(await screen.findByText(/Write a few words or record your voice/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/What would you like to write about/), 'Had a nice walk');
    await userEvent.click(screen.getByRole('radio', { name: /Me and my caretaker/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Save my entry' }));
    expect(await screen.findByText(/Saved. Thank you/)).toBeInTheDocument();
    const body = lastCall(fetch, '/wellbeing/journal', 'POST')[1].body;
    expect(body).toBeInstanceOf(FormData);
    expect(body.get('text')).toBe('Had a nice walk');
    expect(body.get('visibility')).toBe('caretaker');
    expect(body.get('transcript_source')).toBe('typed');
    expect(body.get('file')).toBeNull();
  });

  it('speech to text is opt-in, fills an editable text box, and the voice is saved', async () => {
    const fetch = mockFetch(patientHandlers({
      'POST /api/patients/p1/wellbeing/journal': ok(entry({ transcript_source: 'browser_speech', has_audio: true }), 201),
    }));
    const processor = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null };
    class FakeCtx {
      sampleRate = 48000;
      destination = {};
      createMediaStreamSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
      createScriptProcessor() { return processor; }
      close() {}
    }
    let recognition;
    class FakeSR {
      constructor() { recognition = this; }
      start = vi.fn();
      stop = vi.fn();
    }
    vi.stubGlobal('AudioContext', FakeCtx);
    vi.stubGlobal('webkitSpeechRecognition', FakeSR);
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true, value: { getUserMedia: vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }] }) },
    });
    renderApp('/patient/wellbeing');
    const toggle = await screen.findByRole('checkbox', { name: /Turn my spoken words into text/ });
    expect(toggle).not.toBeChecked(); // privacy: off unless the patient turns it on
    expect(screen.getByText(/sends the sound to its own online speech service/)).toBeInTheDocument();
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole('button', { name: 'Start speaking' }));
    expect(await screen.findByText(/Listening…/)).toBeInTheDocument();
    expect(recognition.lang).toBe('en-IN');
    expect(recognition.start).toHaveBeenCalled();
    act(() => {
      processor.onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(4096).fill(0.1) } });
      recognition.onresult({ resultIndex: 0, results: [Object.assign([{ transcript: 'I went to the temple' }], { isFinal: true })] });
    });
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }));
    expect(recognition.stop).toHaveBeenCalled();
    const box = screen.getByLabelText(/What would you like to write about/);
    expect(box).toHaveValue('I went to the temple');
    expect(screen.getByText(/correct any words the computer got wrong/)).toBeInTheDocument();
    await userEvent.type(box, ' today');
    await userEvent.click(screen.getByRole('button', { name: 'Save my entry' }));
    await screen.findByText(/Saved. Thank you/);
    const body = lastCall(fetch, '/wellbeing/journal', 'POST')[1].body;
    expect(body.get('text')).toBe('I went to the temple today');
    expect(body.get('transcript_source')).toBe('browser_speech');
    expect(body.get('file')).toBeInstanceOf(Blob);
  });

  it('lists past entries; the patient can change sharing and delete', async () => {
    const fetch = mockFetch(patientHandlers({
      'GET /api/patients/p1/wellbeing/journal': ok([entry()]),
      'PATCH /api/patients/p1/wellbeing/journal/j1': ok(entry({ visibility: 'care_team' })),
      'DELETE /api/patients/p1/wellbeing/journal/j1': { status: 204 },
    }));
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderApp('/patient/wellbeing');
    const item = (await screen.findByText('Had a nice walk')).closest('li');
    await userEvent.selectOptions(within(item).getByLabelText(/Who can read this/), 'care_team');
    await waitFor(() => expect(lastCall(fetch, '/journal/j1', 'PATCH')).toBeTruthy());
    expect(JSON.parse(lastCall(fetch, '/journal/j1', 'PATCH')[1].body)).toEqual({ visibility: 'care_team' });
    await userEvent.click(within(item).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(lastCall(fetch, '/journal/j1', 'DELETE')).toBeTruthy());
  });

  it('asks for help and shows the help numbers', async () => {
    const fetch = mockFetch(patientHandlers({
      'POST /api/patients/p1/wellbeing/help': ok({ message: 'Your caretaker will see your request.', help_contacts: TODAY.help_contacts }),
    }));
    renderApp('/patient/wellbeing');
    expect(await screen.findByRole('link', { name: '14416' })).toHaveAttribute('href', 'tel:14416');
    await userEvent.click(screen.getByRole('button', { name: 'I need to talk to someone' }));
    await userEvent.type(screen.getByLabelText(/Would you like to say anything/), 'Feeling lonely');
    await userEvent.click(screen.getByRole('button', { name: 'Tell my caretaker' }));
    expect(await screen.findByText(/Your caretaker will see your request/)).toBeInTheDocument();
    expect(JSON.parse(lastCall(fetch, '/wellbeing/help', 'POST')[1].body)).toEqual({ note: 'Feeling lonely' });
  });

  it('guides a breathing exercise and records it when finished', async () => {
    const fetch = mockFetch(patientHandlers());
    renderApp('/patient/wellbeing');
    const start = await screen.findByRole('button', { name: 'Start breathing' });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await userEvent.click(start);
    expect(screen.getByText(/Breathe in…/)).toBeInTheDocument();
    await act(async () => { vi.advanceTimersByTime(1100); });
    expect(screen.getByText(/Breathe out…/)).toBeInTheDocument();
    await act(async () => { vi.advanceTimersByTime(1100); });
    expect(screen.getByText(/Well done/)).toBeInTheDocument();
    await waitFor(() => expect(lastCall(fetch, '/wellbeing/activities', 'POST')).toBeTruthy());
    expect(JSON.parse(lastCall(fetch, '/wellbeing/activities', 'POST')[1].body).type).toBe('breathing');
  });
});

const DAYS = Array.from({ length: 14 }, (_, i) => ({
  local_date: new Date(Date.UTC(2026, 10, 24 + i)).toISOString().slice(0, 10), // 24 Nov .. 7 Dec
  mood: i >= 10 ? 2 : i % 3 === 0 ? null : 4,
}));

function overview(o = {}) {
  return {
    days: DAYS, average_7d: 2.8, checkins_7d: 5, last_checkin_date: '2026-12-07', breathing_7d: 2, messages_7d: 1,
    journal_shared_count: 1, flags_visible: true, disclaimer: TODAY.disclaimer,
    flags: [{
      id: 'f1', rule_id: 'W1', severity: 'attention', title: 'Several low moods',
      explanation: 'Radha chose a low mood in 3 of the last 5 check-ins. This is not a diagnosis.',
      evidence: [{ kind: 'mood', ref_id: 'm1', date: '2026-12-07', detail: 'Low (2/5)' }],
      status: 'open', created_at: '2026-12-07T05:00:00Z', updated_at: '2026-12-07T05:00:00Z', reviewed_at: null, review_note: null,
    }],
    ...o,
  };
}

function staffHandlers(role, patient, extra = {}) {
  return {
    ...dashboardHandlers(role, { patients: [patient] }),
    'GET /api/patients/p1': ok(patient),
    'GET /api/patients/p1/wellbeing/overview': ok(overview()),
    'GET /api/patients/p1/wellbeing/moods': ok([{ id: 'm1', local_date: '2026-12-07', mood: 2, label: 'Low',
      note: 'Knee hurts', created_at: '2026-12-07T05:00:00Z', updated_at: '2026-12-07T05:00:00Z' }]),
    'GET /api/patients/p1/wellbeing/journal': ok([entry({ visibility: 'caretaker', is_mine: false, text: 'Missing my sister' })]),
    ...extra,
  };
}

describe('Caretaker and guardian wellbeing view', () => {
  it('caretaker sees the trend, an explained prompt, notes and shared entries, and marks the prompt reviewed', async () => {
    const fetch = mockFetch(staffHandlers('caretaker', makePatient(), {
      'POST /api/patients/p1/wellbeing/flags/f1/review': ok({ ...overview().flags[0], status: 'reviewed' }),
    }));
    renderApp('/caretaker/patients/p1');
    const tabs = await screen.findByRole('navigation', { name: 'Patient sections' });
    await userEvent.click(within(tabs).getByRole('link', { name: 'Wellbeing' }));
    expect(await screen.findByText('Several low moods')).toBeInTheDocument();
    expect(screen.getByText('Worth a check-in')).toBeInTheDocument();
    expect(screen.getByText(/This is not a diagnosis/)).toBeInTheDocument();
    expect(screen.getByText(/not a medical assessment/)).toBeInTheDocument();
    expect(screen.getByText(/Low \(2\/5\)/)).toBeInTheDocument();
    expect(screen.getByRole('table', { name: /Mood check-ins, last 14 days/ })).toBeInTheDocument();
    expect(await screen.findByText(/Knee hurts/)).toBeInTheDocument();
    expect(await screen.findByText('Missing my sister')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/What did you do/), 'Called her');
    await userEvent.click(screen.getByRole('button', { name: 'Mark as reviewed' }));
    await waitFor(() => expect(lastCall(fetch, '/flags/f1/review', 'POST')).toBeTruthy());
    expect(JSON.parse(lastCall(fetch, '/flags/f1/review', 'POST')[1].body)).toEqual({ note: 'Called her' });
  });

  it('guardian with view_mood sees the trend but no prompts and no journal without view_journal', async () => {
    const patient = makePatient({}, 'guardian');
    patient.my_access.permissions.view_mood = true;
    const fetch = mockFetch(staffHandlers('guardian', patient, {
      'GET /api/patients/p1/wellbeing/overview': ok(overview({ flags: [], flags_visible: false })),
    }));
    renderApp('/guardian/patients/p1');
    await userEvent.click(await screen.findByRole('link', { name: 'See wellbeing' }));
    expect(await screen.findByText('Mood over the last 14 days')).toBeInTheDocument();
    expect(screen.queryByText(/Needs your attention/)).not.toBeInTheDocument();
    expect(screen.getByText(/do not have permission to read shared journal entries/)).toBeInTheDocument();
    expect(fetch.mock.calls.some(([u]) => u.endsWith('/wellbeing/journal'))).toBe(false);
  });

  it('guardian without wellbeing permissions sees no wellbeing card', async () => {
    const patient = makePatient({}, 'guardian');
    mockFetch(staffHandlers('guardian', patient));
    renderApp('/guardian/patients/p1');
    expect(await screen.findByRole('heading', { name: 'Radha Krishnan' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'See wellbeing' })).not.toBeInTheDocument();
  });
});
