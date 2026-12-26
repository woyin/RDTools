import { useId } from 'react';

type BrandMarkProps = {
  /** Rendered square size in CSS pixels. */
  size?: number;
  className?: string;
  /** Accessible name; pass an empty string when the mark is decorative. */
  title?: string;
};

/**
 * Inline RDTools brand mark (same geometry as docs/assets/brand/rdtools-mark.svg).
 * The tile carries its own dark backdrop, so it reads on both light and dark surfaces.
 */
export default function BrandMark({ size = 32, className, title = 'RDTools' }: BrandMarkProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const tileId = `rdtools-tile-${uid}`;
  const legId = `rdtools-leg-${uid}`;
  const decorative = title === '';

  return (
    <svg
      viewBox="0 0 64 64"
      width={size}
      height={size}
      className={className}
      role={decorative ? undefined : 'img'}
      aria-label={decorative ? undefined : title}
      aria-hidden={decorative ? true : undefined}
      focusable="false"
    >
      <defs>
        <linearGradient id={tileId} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#111C3A" />
          <stop offset="1" stopColor="#1E3A8A" />
        </linearGradient>
        <linearGradient id={legId} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#38BDF8" />
          <stop offset="1" stopColor="#22D3EE" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="60" height="60" rx="16" fill={`url(#${tileId})`} />
      <path d="M23 48V17" fill="none" stroke="#F8FAFC" strokeWidth="7" strokeLinecap="round" />
      <path
        d="M23 17h13a9 9 0 0 1 0 18H23"
        fill="none"
        stroke="#F8FAFC"
        strokeWidth="7"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      <path d="M32 35l12 13" fill="none" stroke={`url(#${legId})`} strokeWidth="7" strokeLinecap="round" />
      <rect x="41.5" y="45.5" width="7" height="7" rx="1.5" transform="rotate(45 45 49)" fill="#FBBF24" />
    </svg>
  );
}
