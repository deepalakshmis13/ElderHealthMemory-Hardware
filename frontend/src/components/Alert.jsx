const STYLES = {
  error: 'border-red-200 bg-red-50 text-red-800',
  info: 'border-brand-200 bg-brand-50 text-brand-900',
  success: 'border-green-200 bg-green-50 text-green-800',
};

export default function Alert({ kind = 'error', children }) {
  if (!children) return null;
  return (
    <div role={kind === 'error' ? 'alert' : 'status'} className={`rounded-xl border-2 px-4 py-3 text-base ${STYLES[kind]}`}>
      {children}
    </div>
  );
}
