import { useRef } from "react";
import { fr } from "../../i18n/fr";

export const MIN_ASSISTANT_WIDTH = 264;
export const MAX_ASSISTANT_WIDTH = 480;

export function AssistantResize({ width, change }: { width: number; change: (width: number) => void }) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  return (
    <div
      className="assistant-resize print:hidden"
      role="separator"
      aria-orientation="vertical"
      aria-label={fr.assistant.resize}
      aria-valuemin={MIN_ASSISTANT_WIDTH}
      aria-valuemax={MAX_ASSISTANT_WIDTH}
      aria-valuenow={width}
      tabIndex={0}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { x: event.clientX, width: event.currentTarget.parentElement?.clientWidth ?? width };
      }}
      onPointerMove={(event) => {
        if (drag.current) change(drag.current.width + drag.current.x - event.clientX);
      }}
      onLostPointerCapture={() => { drag.current = null; }}
      onKeyDown={(event) => {
        const values: Record<string, number> = {
          ArrowLeft: width + 24,
          ArrowRight: width - 24,
          Home: MIN_ASSISTANT_WIDTH,
          End: MAX_ASSISTANT_WIDTH,
        };
        if (values[event.key] !== undefined) {
          event.preventDefault();
          change(values[event.key]);
        }
      }}
    />
  );
}
