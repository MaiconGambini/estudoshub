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
  md: 17,
  lg: 22,
};

/**
 * Marca "Erro aparado" (V2 · corte paralelo 45°): um ✕ cuja metade de cima
 * vira ✓ lime; as duas pernas de baixo, cortadas, ficam cinza. Geometria em
 * prototype/brand-estudoshub/04-erro-aparado-refino.html.
 */
export function EstudosHubMark({ px, className }: { px: number; className?: string }) {
  return (
    <svg
      className={["eh-brand-mark", className].filter(Boolean).join(" ")}
      width={px}
      height={px}
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M31.4 41.4 L41.5 51.5 M20.6 41.4 L10.5 51.5"
        style={{ stroke: "var(--mu, #8d96a3)", strokeOpacity: 0.72 }}
        strokeWidth="8.5"
        strokeLinecap="butt"
      />
      <path
        d="M11.5 21.5 L26 36 L52.5 9.5"
        style={{ stroke: "var(--ac, #c8f25b)" }}
        strokeWidth="8.5"
        strokeLinecap="butt"
        strokeLinejoin="miter"
      />
    </svg>
  );
}

export function EstudosHubLogo({
  size = "md",
  showWordmark = true,
  className,
}: EstudosHubLogoProps) {
  const classes = ["eh-brand-lockup", `eh-brand-lockup--${size}`, className]
    .filter(Boolean)
    .join(" ");

  return (
    <span
      className={classes}
      {...(showWordmark ? {} : { role: "img", "aria-label": "EstudosHub" })}
    >
      <EstudosHubMark px={ICON_PX[size]} />
      {showWordmark && (
        <span className="eh-wordmark" style={{ fontSize: WORDMARK_PX[size] }}>
          EstudosHub
        </span>
      )}
    </span>
  );
}
