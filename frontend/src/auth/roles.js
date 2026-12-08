export const ROLES = {
  caretaker: {
    value: 'caretaker',
    label: 'Caretaker',
    home: '/caretaker',
    description: 'I look after one or more patients and manage their care.',
  },
  guardian: {
    value: 'guardian',
    label: 'Guardian / Family',
    home: '/guardian',
    description: 'I am a family member who wants to stay informed and help.',
  },
  patient: {
    value: 'patient',
    label: 'Patient',
    home: '/patient',
    description: 'I receive medicine reminders and support.',
  },
};

export function homeFor(role) {
  return ROLES[role] ? ROLES[role].home : '/login';
}
