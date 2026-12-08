import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { inviteLink } from '../api/invitations';
import { patientsApi } from '../api/patients';
import Alert from './Alert';
import Button from './Button';
import Card from './Card';
import { formatDate, PERMISSION_LABELS, ROLE_LABELS } from './format';
import QueryState from './QueryState';
import StatusBadge from './StatusBadge';
import TextField from './TextField';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const DEFAULT_GUARDIAN_PERMISSIONS = {
  view_medications: true,
  view_adherence: true,
  view_mood: false,
  view_journal: false,
  record_voice: true,
  receive_alerts: true,
};

function PermissionCheckboxes({ value, onChange, idPrefix }) {
  return (
    <fieldset>
      <legend className="mb-2 text-base font-semibold text-slate-800">What they can do</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {Object.entries(PERMISSION_LABELS).map(([key, label]) => (
          <label key={key} htmlFor={`${idPrefix}-${key}`} className="flex min-h-11 items-center gap-3 rounded-lg px-2 text-base">
            <input
              id={`${idPrefix}-${key}`}
              type="checkbox"
              className="h-5 w-5 accent-brand-600"
              checked={!!value[key]}
              onChange={(e) => onChange({ ...value, [key]: e.target.checked })}
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function CopyLink({ token, onDone }) {
  const link = inviteLink(token);
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <div className="space-y-3 rounded-xl border-2 border-brand-200 bg-brand-50 p-4" data-testid="invite-link-box">
      <p className="text-base font-semibold text-brand-900">Invitation created. No email was sent.</p>
      <p className="text-base text-slate-700">
        Email delivery isn’t set up yet. Copy this link and send it to the person yourself (for example by WhatsApp).
        They must sign in with the invited account to accept. <strong>This link is shown only once.</strong>
      </p>
      <input
        readOnly
        aria-label="Invitation link"
        value={link}
        onFocus={(e) => e.target.select()}
        className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-sm"
      />
      <div className="flex flex-wrap gap-3">
        <Button onClick={copy}>{copied ? 'Copied ✓' : 'Copy link'}</Button>
        <Button variant="secondary" onClick={onDone}>
          Done
        </Button>
      </div>
    </div>
  );
}

function InviteForm({ patient, onCreated }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({ email: '', role: 'guardian', relationship: '' });
  const [perms, setPerms] = useState(DEFAULT_GUARDIAN_PERMISSIONS);
  const [errors, setErrors] = useState({});

  const mutation = useMutation({
    mutationFn: (payload) => patientsApi.invite(patient.id, payload),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ['invitations', patient.id] });
      qc.invalidateQueries({ queryKey: ['patients'] });
      setForm({ email: '', role: 'guardian', relationship: '' });
      setPerms(DEFAULT_GUARDIAN_PERMISSIONS);
      onCreated(data.invite_token);
    },
    onError: (err) => {
      if (['invitee_not_found', 'wrong_account_type', 'already_member', 'invitation_pending', 'account_already_linked'].includes(err.code)) {
        setErrors({ email: err.message });
      }
    },
  });

  function submit(e) {
    e.preventDefault();
    const found = {};
    if (!EMAIL_RE.test(form.email.trim())) found.email = 'Enter the email address of their account';
    setErrors(found);
    if (Object.keys(found).length) return;
    mutation.mutate({
      email: form.email.trim(),
      role: form.role,
      relationship: form.role === 'guardian' ? form.relationship.trim() || null : null,
      ...(form.role === 'guardian' ? { permissions: perms } : {}),
    });
  }

  const set = (field) => (e) => {
    setForm((f) => ({ ...f, [field]: e.target.value }));
    setErrors({});
  };

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      {mutation.isError && !errors.email && <Alert>{mutation.error.message}</Alert>}
      <fieldset>
        <legend className="mb-2 text-base font-semibold text-slate-800">Who are you inviting?</legend>
        <div className="flex flex-wrap gap-3">
          <label className="flex min-h-11 items-center gap-2 text-base">
            <input type="radio" name="invite-role" value="guardian" checked={form.role === 'guardian'} onChange={set('role')} className="h-5 w-5 accent-brand-600" />
            A guardian / family member
          </label>
          {!patient.has_linked_account && (
            <label className="flex min-h-11 items-center gap-2 text-base">
              <input type="radio" name="invite-role" value="self" checked={form.role === 'self'} onChange={set('role')} className="h-5 w-5 accent-brand-600" />
              {patient.full_name}’s own patient account
            </label>
          )}
        </div>
      </fieldset>
      <TextField
        label={form.role === 'self' ? 'Email of the patient’s account' : 'Email of the guardian’s account'}
        type="email"
        value={form.email}
        onChange={set('email')}
        error={errors.email}
        hint={`They must already be registered as a ${form.role === 'self' ? 'Patient' : 'Guardian'}.`}
      />
      {form.role === 'guardian' && (
        <>
          <TextField label="Relationship (optional)" value={form.relationship} onChange={set('relationship')} hint="e.g. Son, Daughter, Neighbour" />
          <PermissionCheckboxes value={perms} onChange={setPerms} idPrefix="invite" />
        </>
      )}
      <Button type="submit" loading={mutation.isPending}>
        Create invitation
      </Button>
    </form>
  );
}

function MemberRow({ patientId, member }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [perms, setPerms] = useState(member.permissions);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['members', patientId] });
    qc.invalidateQueries({ queryKey: ['patients'] });
    qc.invalidateQueries({ queryKey: ['patient', patientId] });
  };
  const save = useMutation({
    mutationFn: () => {
      const { manage, ...grantable } = perms; // eslint-disable-line no-unused-vars
      return patientsApi.updateMember(patientId, member.user_id, { permissions: grantable });
    },
    onSuccess: () => {
      setEditing(false);
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: () => patientsApi.removeMember(patientId, member.user_id), onSuccess: refresh });
  const removable = member.role !== 'caretaker';

  return (
    <li className="py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-lg font-semibold text-slate-900">
            {member.name}
            {member.relationship && <span className="font-normal text-slate-600"> · {member.relationship}</span>}
          </p>
          <p className="break-all text-base text-slate-600">{member.email}</p>
          <p className="text-sm text-slate-600">{ROLE_LABELS[member.role]} · joined {formatDate(member.joined_at)}</p>
        </div>
        {removable && (
          <div className="flex flex-wrap gap-2">
            {member.role === 'guardian' && (
              <Button variant="ghost" onClick={() => setEditing((v) => !v)}>
                {editing ? 'Close' : 'Edit access'}
              </Button>
            )}
            <Button
              variant="ghost"
              className="text-red-700"
              loading={remove.isPending}
              onClick={() => {
                if (window.confirm(`Remove ${member.name} from the care team? They will immediately lose access.`)) remove.mutate();
              }}
            >
              Remove
            </Button>
          </div>
        )}
      </div>
      {member.role === 'guardian' && !editing && (
        <p className="mt-2 text-sm text-slate-700">
          Can: {Object.entries(member.permissions).filter(([k, v]) => v && PERMISSION_LABELS[k]).map(([k]) => PERMISSION_LABELS[k].toLowerCase()).join(', ') || 'view profile only'}
        </p>
      )}
      {editing && (
        <div className="mt-3 space-y-3 rounded-xl bg-slate-50 p-4">
          <PermissionCheckboxes value={perms} onChange={setPerms} idPrefix={`m-${member.user_id}`} />
          {save.isError && <Alert>{save.error.message}</Alert>}
          <Button onClick={() => save.mutate()} loading={save.isPending}>
            Save access
          </Button>
        </div>
      )}
      {remove.isError && <Alert>{remove.error.message}</Alert>}
    </li>
  );
}

function InvitationRow({ patientId, inv }) {
  const qc = useQueryClient();
  const revoke = useMutation({
    mutationFn: () => patientsApi.revokeInvitation(patientId, inv.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['invitations', patientId] });
      qc.invalidateQueries({ queryKey: ['patients'] });
    },
  });
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div>
        <p className="break-all text-base font-semibold text-slate-900">{inv.email}</p>
        <p className="text-sm text-slate-600">
          {ROLE_LABELS[inv.role]} · sent {formatDate(inv.created_at)} by {inv.invited_by}
          {inv.status === 'pending' && ` · expires ${formatDate(inv.expires_at)}`}
          {inv.status === 'accepted' && inv.accepted_at && ` · accepted ${formatDate(inv.accepted_at)}`}
        </p>
        {revoke.isError && <p className="text-sm text-red-700">{revoke.error.message}</p>}
      </div>
      <div className="flex items-center gap-3">
        <StatusBadge status={inv.status} />
        {inv.status === 'pending' && (
          <Button variant="ghost" onClick={() => revoke.mutate()} loading={revoke.isPending}>
            Revoke
          </Button>
        )}
      </div>
    </li>
  );
}

/** Caretaker-only panel: members, invitations and the invite form. */
export default function CareTeam({ patient }) {
  const [token, setToken] = useState(null);
  const [inviting, setInviting] = useState(false);
  const members = useQuery({ queryKey: ['members', patient.id], queryFn: () => patientsApi.members(patient.id) });
  const invitations = useQuery({ queryKey: ['invitations', patient.id], queryFn: () => patientsApi.invitations(patient.id) });

  return (
    <div className="space-y-6">
      <Card
        title="Care team"
        actions={!inviting && !token && <Button onClick={() => setInviting(true)}>Invite someone</Button>}
      >
        {token && <CopyLink token={token} onDone={() => setToken(null)} />}
        {inviting && !token && (
          <div className="mb-6 rounded-xl border border-slate-200 p-4">
            <InviteForm
              patient={patient}
              onCreated={(t) => {
                setToken(t);
                setInviting(false);
              }}
            />
            <Button variant="ghost" className="mt-2" onClick={() => setInviting(false)}>
              Cancel
            </Button>
          </div>
        )}
        <QueryState query={members} label="Loading care team…">
          {(list) => (
            <ul className="divide-y divide-slate-100">
              {list.map((m) => (
                <MemberRow key={`${m.user_id}-${JSON.stringify(m.permissions)}`} patientId={patient.id} member={m} />
              ))}
            </ul>
          )}
        </QueryState>
      </Card>

      <Card title="Invitations">
        <QueryState query={invitations} label="Loading invitations…">
          {(list) =>
            list.length === 0 ? (
              <p className="text-base text-slate-600">No invitations sent yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {list.map((inv) => (
                  <InvitationRow key={inv.id} patientId={patient.id} inv={inv} />
                ))}
              </ul>
            )
          }
        </QueryState>
      </Card>
    </div>
  );
}
