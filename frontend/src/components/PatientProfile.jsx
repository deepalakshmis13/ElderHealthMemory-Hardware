import { formatDate } from './format';

function Row({ label, children }) {
  return (
    <div className="py-3 sm:grid sm:grid-cols-3 sm:gap-4">
      <dt className="text-base font-semibold text-slate-600">{label}</dt>
      <dd className="mt-1 text-lg text-slate-900 sm:col-span-2 sm:mt-0">{children || <span className="text-slate-500">Not provided</span>}</dd>
    </div>
  );
}

/** Read-only profile details. */
export default function PatientProfile({ patient }) {
  const ec = patient.emergency_contact;
  return (
    <dl className="divide-y divide-slate-100">
      <Row label="Full name">{patient.full_name}</Row>
      <Row label="Preferred name">{patient.preferred_name}</Row>
      <Row label="Date of birth">
        {formatDate(patient.date_of_birth)} <span className="text-slate-600">({patient.age} years)</span>
      </Row>
      <Row label="Phone">{patient.phone}</Row>
      <Row label="Address">{patient.address}</Row>
      <Row label="Language">{patient.language}</Row>
      <Row label="Time zone">{patient.timezone}</Row>
      <Row label="Emergency contact">
        {ec && (
          <>
            {ec.name}
            {ec.relationship && <span className="text-slate-600"> · {ec.relationship}</span>}
            <br />
            <a className="text-brand-700 underline" href={`tel:${ec.phone.replace(/\s/g, '')}`}>
              {ec.phone}
            </a>
          </>
        )}
      </Row>
    </dl>
  );
}
