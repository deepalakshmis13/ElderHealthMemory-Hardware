import { describe, expect, it } from 'vitest';
import { EMPTY_PATIENT, formToPayload, validatePatient } from './PatientForm';

const valid = { ...EMPTY_PATIENT, full_name: 'Radha Krishnan', date_of_birth: '1952-04-10' };

describe('validatePatient', () => {
  it('accepts a minimal valid patient', () => {
    expect(validatePatient(valid)).toEqual({});
  });
  it('requires a name and a sensible date of birth', () => {
    expect(validatePatient({ ...valid, full_name: '  ' }).full_name).toBeTruthy();
    expect(validatePatient({ ...valid, date_of_birth: '' }).date_of_birth).toBeTruthy();
    expect(validatePatient({ ...valid, date_of_birth: '2999-01-01' }).date_of_birth).toMatch(/future/);
    expect(validatePatient({ ...valid, date_of_birth: '1850-01-01' }).date_of_birth).toMatch(/1900/);
  });
  it('checks phone numbers and emergency contact completeness', () => {
    expect(validatePatient({ ...valid, phone: 'call me' }).phone).toBeTruthy();
    const e = validatePatient({ ...valid, ec_relationship: 'Son' });
    expect(e['emergency_contact.name']).toBeTruthy();
    expect(e['emergency_contact.phone']).toBeTruthy();
  });
});

describe('formToPayload', () => {
  it('trims values, sends null for empty optional fields and omits a blank contact', () => {
    expect(formToPayload({ ...valid, full_name: ' Radha ', phone: '  ' })).toEqual({
      full_name: 'Radha',
      preferred_name: null,
      date_of_birth: '1952-04-10',
      phone: null,
      address: null,
      timezone: 'Asia/Kolkata',
      language: 'English',
      emergency_contact: null,
    });
  });
  it('builds the emergency contact object', () => {
    const p = formToPayload({ ...valid, ec_name: 'Vijay', ec_phone: '+91 98406 12345' });
    expect(p.emergency_contact).toEqual({ name: 'Vijay', relationship: null, phone: '+91 98406 12345' });
  });
});
