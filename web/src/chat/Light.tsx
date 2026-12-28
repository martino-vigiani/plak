import { memo } from "react";
import { cx } from "../ui/ui.tsx";

/** In quanti pezzetti è divisa la luce, e quanto è lunga: centesimi del contorno. */
const PIECES = 96, LONG = 17;

/** La luce che corre sul bordo della riga. È il bordo stesso, disegnato a pezzetti in fila lungo il contorno: negli angoli si piega con lui.
    `once`: un giro solo; altrimenti sono due, una di fronte all'altra, e girano finché `on`. */
export const Light = memo(function Light({ colors, on, once }: { colors: string[]; on?: boolean; once?: boolean }) {
  const step = LONG / PIECES, lap = once ? 100 : 50, last = colors.length + 1;
  return (
    <svg className={cx("light", once && "once", on && "working")} aria-hidden>
      {Array.from({ length: PIECES }, (_, i) => {
        // Le tinte sfumano una nell'altra e agli estremi spariscono.
        const at = ((i + 0.5) / PIECES) * last, k = Math.min(colors.length - 1, Math.max(1, Math.floor(at))), mix = Math.min(1, Math.max(0, at - k));
        const color = colors.length < 2 ? colors[0] : `color-mix(in oklab, ${colors[k]} ${Math.round(mix * 100)}%, ${colors[k - 1]})`;
        const over = at >= 1 && last - at >= 1 ? 0.05 : 0;      // un filo di sovrapposizione, dove è piena, perché non si veda la giunta
        return <rect key={i} width="100%" height="100%" rx="24.5" pathLength="100" stroke={color} strokeOpacity={Math.min(1, at, last - at)} strokeDasharray={`0 ${i * step} ${step + over} ${lap - (i + 1) * step - over}`} />;
      })}
    </svg>
  );
});
