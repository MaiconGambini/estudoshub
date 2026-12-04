export interface EstudosHubLogoProps {
  size?: "sm" | "md" | "lg";
  showWordmark?: boolean;
  className?: string;
}

const ICON_PX: Record<NonNullable<EstudosHubLogoProps["size"]>, number> = {
  sm: 20,
  md: 24,
  lg: 32,
};

const WORDMARK_PX: Record<NonNullable<EstudosHubLogoProps["size"]>, number> = {
  sm: 15,
  md: 18,
  lg: 24,
};

export function EstudosHubLogo({
  size = "md",
  showWordmark = true,
  className,
}: EstudosHubLogoProps) {
  const px = ICON_PX[size];
  const classes = ["eh-brand-lockup", `eh-brand-lockup--${size}`, className]
    .filter(Boolean)
    .join(" ");

  return (
    <span
      className={classes}
      {...(showWordmark ? {} : { role: "img", "aria-label": "EstudosHub" })}
    >
      <svg
        className="eh-brand-mark"
        width={px}
        height={px}
        viewBox="0 0 32 32"
        aria-hidden="true"
        focusable="false"
      >
        <path
          d="M16 5 25.5 10.5V21.5L16 27 6.5 21.5V10.5Z"
          fill="none"
          stroke="#5a6472"
          strokeWidth="1.5"
          strokeLinejoin="round"
        />
        <path
          d="M16 16V5M16 16 25.5 21.5M16 16 6.5 21.5"
          fill="none"
          stroke="#c8f25b"
          strokeWidth="2"
          strokeLinecap="round"
        />
        <circle cx="16" cy="5" r="2.5" fill="#e9ecf0" />
        <circle cx="25.5" cy="10.5" r="2.5" fill="#e9ecf0" />
        <circle cx="25.5" cy="21.5" r="2.5" fill="#e9ecf0" />
        <circle cx="16" cy="27" r="2.5" fill="#e9ecf0" />
        <circle cx="6.5" cy="21.5" r="2.5" fill="#e9ecf0" />
        <circle cx="6.5" cy="10.5" r="2.5" fill="#e9ecf0" />
        <circle cx="16" cy="16" r="4.5" fill="#c8f25b" />
      </svg>
      {showWordmark && (
        <span
          className="eh-wordmark"
          style={{
            color: "#e9ecf0",
            fontFamily: '"Hanken Grotesk", system-ui, sans-serif',
            fontWeight: 700,
            letterSpacing: "-0.04em",
            fontSize: WORDMARK_PX[size],
            lineHeight: 1,
          }}
        >
          Estudos<span style={{ color: "#c8f25b" }}>Hub</span>
        </span>
      )}
    </span>
  );
}
