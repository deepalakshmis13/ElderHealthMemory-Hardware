import Alert from './Alert';
import Button from './Button';
import { Spinner } from './Spinner';

/** Standard loading / error rendering for a TanStack Query result. */
export default function QueryState({ query, label = 'Loading…', children }) {
  if (query.isPending) {
    return (
      <div className="flex items-center gap-3 py-4 text-brand-700" role="status">
        <Spinner /> <span className="text-lg">{label}</span>
      </div>
    );
  }
  if (query.isError) {
    return (
      <div className="space-y-3">
        <Alert>{query.error.message}</Alert>
        <Button variant="secondary" onClick={() => query.refetch()} loading={query.isFetching}>
          Try again
        </Button>
      </div>
    );
  }
  return children(query.data);
}
