import { Link } from 'react-router-dom';

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 px-4 text-center">
      <h1 className="text-3xl font-bold text-slate-900">Page not found</h1>
      <p className="text-lg text-slate-600">The page you are looking for does not exist.</p>
      <Link to="/" className="rounded-xl bg-brand-600 px-5 py-3 text-lg font-semibold text-white hover:bg-brand-700">
        Go home
      </Link>
    </div>
  );
}
