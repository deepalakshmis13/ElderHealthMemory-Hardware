import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '../api/client';
import { dashboardHandlers, fail, makePatient, mockFetch, ok, renderApp } from '../test/utils';

beforeEach(() => {
  setAccessToken(null);
  URL.createObjectURL = vi.fn(() => 'blob:rx');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.restoreAllMocks());

const ROUTE = '/caretaker/patients/p1/prescriptions';

function makeExtraction(overrides = {}) {
  return {
    id: 'e1', prescription_id: 'r1', crop: { x: 40, y: 150, width: 380, height: 380 },
    suggested_name: 'Neurolin', confidence: 0.96, mean_confidence: 0.98, low_confidence: false,
    status: 'pending', created_at: '2026-12-07T10:00:00Z', confirmed_name: null, name_corrected: null,
    total_doses: null, medication_id: null, confirmed_at: null,
    notice: 'This is a computer suggestion from handwriting recognition.', ...overrides,
  };
}

function makeRx(extractions = [makeExtraction()], overrides = {}) {
  return {
    id: 'r1', patient_id: 'p1', original_filename: 'rx.jpg', content_type: 'image/jpeg', size_bytes: 1000,
    width: 900, height: 700, expected_medicine_count: null,
    confirmed_count: extractions.filter((e) => e.status === 'confirmed').length,
    status: 'active', created_at: '2026-12-07T10:00:00Z', extractions, ...overrides,
  };
}

function handlers(rx, extra = {}) {
  return {
    ...dashboardHandlers('caretaker', { patients: [makePatient()] }),
    'GET /api/patients/p1': ok(makePatient()),
    'GET /api/patients/p1/prescriptions': ok(rx ? [rx] : []),
    'GET /api/patients/p1/prescriptions/r1/image': ok('img'),
    ...extra,
  };
}

async function openFirst() {
  await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
}

async function fillMedicine(form) {
  await userEvent.selectOptions(within(form).getByLabelText('Form'), 'tablet');
  await userEvent.selectOptions(within(form).getByLabelText('How it is taken'), 'oral');
  await userEvent.type(within(form).getByLabelText('Amount per dose'), '1');
  await userEvent.selectOptions(within(form).getByLabelText('Unit'), 'tablet');
  await userEvent.type(within(form).getByLabelText('Start date'), '2026-12-01');
}

describe('Prescription OCR page', () => {
  it('explains uncertainty and shows suggestions as unverified', async () => {
    mockFetch(handlers(makeRx([makeExtraction(), makeExtraction({ id: 'e2', suggested_name: 'Cbx', low_confidence: true })])));
    renderApp(ROUTE);
    expect(await screen.findByText(/read about 3 in 10 names/)).toBeInTheDocument();
    await openFirst();
    expect(await screen.findByText('Unverified suggestion – check every letter')).toBeInTheDocument();
    expect(screen.getByText('Low confidence – probably wrong')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Read selected name' })).toBeDisabled();
  });

  it('requires every field and every confirmation before saving', async () => {
    const fetch = mockFetch(handlers(makeRx(), {
      'POST /api/patients/p1/prescriptions/r1/extractions/e1/confirm': ok({ medication: { name: 'Neurolin' } }, 201),
    }));
    renderApp(ROUTE);
    await openFirst();
    await userEvent.click(await screen.findByRole('button', { name: 'Review and add medicine' }));
    const form = screen.getByRole('form', { name: 'Medicine details' });
    expect(within(form).getByLabelText('Medicine name')).toHaveValue('Neurolin');
    // Nothing else is filled in for the caretaker
    expect(within(form).getByLabelText('Amount per dose')).toHaveValue(null);
    await userEvent.click(within(form).getByRole('button', { name: 'Next: dose times' }));
    expect(await within(form).findByText('Choose the form')).toBeInTheDocument();

    await fillMedicine(form);
    await userEvent.click(within(form).getByRole('button', { name: 'Next: dose times' }));
    const sched = await screen.findByRole('form', { name: 'Schedule for Neurolin' });
    await userEvent.click(within(sched).getByRole('button', { name: 'Next: check and confirm' }));

    const save = await screen.findByRole('button', { name: 'Confirm and save medicine' });
    expect(save).toBeDisabled();
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes).toHaveLength(8);
    for (const b of boxes.slice(0, 7)) await userEvent.click(b);
    expect(save).toBeDisabled();
    await userEvent.click(boxes[7]);
    expect(save).toBeEnabled();
    await userEvent.click(save);

    await waitFor(() => expect(fetch.mock.calls.some(([u, i]) => u.includes('/confirm') && i.method === 'POST')).toBe(true));
    const [, init] = fetch.mock.calls.find(([u]) => u.includes('/confirm'));
    const body = JSON.parse(init.body);
    expect(body.medication).toMatchObject({ name: 'Neurolin', form: 'tablet', dose_amount: 1, dose_unit: 'tablet', route: 'oral', start_date: '2026-12-01' });
    expect(body.schedule.times).toEqual(['08:00']);
    expect(body.total_doses).toBeNull();
    expect(Object.values(body.confirmations).every((v) => v === true)).toBe(true);
    expect(await screen.findByText(/Neurolin was added/)).toBeInTheDocument();
  });

  it('does not pre-fill a low-confidence suggestion', async () => {
    mockFetch(handlers(makeRx([makeExtraction({ suggested_name: 'Cbx', low_confidence: true })])));
    renderApp(ROUTE);
    await openFirst();
    await userEvent.click(await screen.findByRole('button', { name: 'Review and add medicine' }));
    const form = screen.getByRole('form', { name: 'Medicine details' });
    expect(within(form).getByLabelText('Medicine name')).toHaveValue('');
    await userEvent.click(screen.getByRole('button', { name: /Use the uncertain suggestion/ }));
    expect(within(screen.getByRole('form', { name: 'Medicine details' })).getByLabelText('Medicine name')).toHaveValue('Cbx');
  });

  it('shows server errors from confirmation and keeps the form', async () => {
    mockFetch(handlers(makeRx(), {
      'POST /api/patients/p1/prescriptions/r1/extractions/e1/confirm':
        fail(409, 'duplicate_medication', 'This patient already has an active medication with this name and strength.'),
    }));
    renderApp(ROUTE);
    await openFirst();
    await userEvent.click(await screen.findByRole('button', { name: 'Review and add medicine' }));
    await fillMedicine(screen.getByRole('form', { name: 'Medicine details' }));
    await userEvent.click(screen.getByRole('button', { name: 'Next: dose times' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Next: check and confirm' }));
    for (const b of screen.getAllByRole('checkbox')) await userEvent.click(b);
    await userEvent.click(screen.getByRole('button', { name: 'Confirm and save medicine' }));
    expect(await screen.findByText(/already has an active medication/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Confirm and save medicine' })).toBeInTheDocument();
  });

  it('rejects unsupported files before uploading', async () => {
    const fetch = mockFetch(handlers(null));
    renderApp(ROUTE);
    const input = await screen.findByLabelText('Prescription photo or scan');
    await userEvent.upload(input, new File(['%PDF'], 'rx.pdf', { type: 'application/pdf' }), { applyAccept: false });
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByText('Use a JPEG, PNG or WebP image.')).toBeInTheDocument();
    expect(fetch.mock.calls.some(([u, i]) => u.endsWith('/prescriptions') && i?.method === 'POST')).toBe(false);
  });

  it('uploads an image as multipart form data', async () => {
    const fetch = mockFetch(handlers(null, { 'POST /api/patients/p1/prescriptions': ok(makeRx([]), 201) }));
    renderApp(ROUTE);
    const input = await screen.findByLabelText('Prescription photo or scan');
    await userEvent.upload(input, new File(['x'], 'rx.png', { type: 'image/png' }));
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(fetch.mock.calls.some(([u, i]) => u.endsWith('/prescriptions') && i?.method === 'POST')).toBe(true));
    const [, init] = fetch.mock.calls.find(([u, i]) => u.endsWith('/prescriptions') && i?.method === 'POST');
    expect(init.body).toBeInstanceOf(FormData);
    expect(init.headers['Content-Type']).toBeUndefined();
    expect(await screen.findByText(/Prescription uploaded/)).toBeInTheDocument();
  });

  it('is not usable by a guardian', async () => {
    mockFetch({
      ...dashboardHandlers('guardian', { patients: [makePatient({}, 'guardian')] }),
      'GET /api/patients/p1': ok(makePatient({}, 'guardian')),
    });
    renderApp(ROUTE);
    // Caretaker-only route: guardians are sent to the forbidden page
    expect(await screen.findByText('You don’t have access to this page')).toBeInTheDocument();
  });
});
