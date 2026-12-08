export default function BrandMark({ className = 'h-10 w-10' }) {
  return (
    <svg className={className} viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="16" fill="#245B4B" />
      <path d="M32 50s-16-9.6-16-21a9 9 0 0 1 16-5.6A9 9 0 0 1 48 29c0 11.4-16 21-16 21z" fill="#fff" />
      <circle cx="47" cy="17" r="5" fill="#A9A0D5" />
    </svg>
  );
}
