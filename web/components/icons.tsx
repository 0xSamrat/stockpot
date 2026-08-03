/**
 * Every icon in the app, drawn inline.
 *
 * ⚠️ NOTHING IS LOADED FROM ANYWHERE. Same rule as the fonts: a demo that
 * dies because an icon host is slow is a demo that dies for no reason. These
 * are a few hundred bytes of SVG each and they ship with the page.
 *
 * All of them inherit `currentColor` and size themselves from the class you
 * pass, so an icon always matches the text beside it.
 */

type P = { className?: string };

const base = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.75,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

export const Sun = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

export const Moon = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z" />
  </svg>
);

export const Menu = ({ className = "h-5 w-5" }: P) => (
  <svg {...base} className={className}>
    <path d="M4 7h16M4 12h16M4 17h16" />
  </svg>
);

export const Close = ({ className = "h-5 w-5" }: P) => (
  <svg {...base} className={className}>
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);

export const ArrowRight = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const ArrowLeft = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M19 12H5M11 18l-6-6 6-6" />
  </svg>
);

export const Check = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M4 12.5l5 5L20 6.5" />
  </svg>
);

export const Spark = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3Z" />
  </svg>
);

export const Bolt = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M13 2L4 14h6l-1 8 9-12h-6l1-8Z" />
  </svg>
);

export const Leaf = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M4 20c0-8 5-13 16-13 0 9-5 14-13 14H4v-1Z" />
    <path d="M9 15c2-3 5-5 8-6" />
  </svg>
);

export const Chart = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
  </svg>
);

export const Card = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <rect x="2.5" y="5" width="19" height="14" rx="3" />
    <path d="M2.5 10h19M6.5 15h3" />
  </svg>
);

export const Phone = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <rect x="6" y="2.5" width="12" height="19" rx="3" />
    <path d="M11 18.5h2" />
  </svg>
);

export const Box = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3Z" />
    <path d="M4 7.5l8 4.5 8-4.5M12 12v9" />
  </svg>
);

export const Clock = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);

export const Shield = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M12 3l7.5 3v6c0 4.6-3.1 7.9-7.5 9-4.4-1.1-7.5-4.4-7.5-9V6L12 3Z" />
    <path d="M9 12l2 2 4-4" />
  </svg>
);

export const Truck = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M2 7h11v9H2zM13 10h4l3 3v3h-7" />
    <circle cx="6" cy="18" r="1.8" />
    <circle cx="17" cy="18" r="1.8" />
  </svg>
);

export const Chat = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5Z" />
  </svg>
);

export const Store = ({ className = "h-4 w-4" }: P) => (
  <svg {...base} className={className}>
    <path d="M4 9h16v11H4zM3 9l1.5-5h15L21 9M9 20v-6h6v6" />
  </svg>
);

export const Dot = ({ className = "h-2 w-2" }: P) => (
  <svg viewBox="0 0 8 8" className={className} aria-hidden fill="currentColor">
    <circle cx="4" cy="4" r="4" />
  </svg>
);

/** The wordmark: a soft indigo tile plus the name. */
export const Mark = ({ className = "h-7 w-7" }: P) => (
  <svg viewBox="0 0 32 32" className={className} aria-hidden>
    <rect width="32" height="32" rx="10" fill="var(--c-accent)" />
    <path
      d="M9 13h14M11 13v7a3 3 0 0 0 3 3h4a3 3 0 0 0 3-3v-7M21 15h1.5a2 2 0 0 1 0 4H21M13.5 10c0-1.5 1-2 1-3M17.5 10c0-1.5 1-2 1-3"
      stroke="var(--c-on-accent)"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      fill="none"
    />
  </svg>
);
