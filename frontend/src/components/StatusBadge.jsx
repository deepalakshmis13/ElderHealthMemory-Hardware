const STYLES = {
  pending: 'bg-amber-100 text-amber-900',
  accepted: 'bg-green-100 text-green-900',
  active: 'bg-green-100 text-green-900',
  declined: 'bg-slate-200 text-slate-800',
  revoked: 'bg-slate-200 text-slate-800',
  expired: 'bg-red-100 text-red-900',
};

export default function StatusBadge({ status }) {
  return (
    <span className={`inline-block rounded-full px-3 py-1 text-sm font-semibold capitalize ${STYLES[status] || STYLES.revoked}`}>
      {status}
    </span>
  );
}
