export interface PieceRow {
  name: string;
}

export interface PiecePanelProps {
  pieces: readonly PieceRow[];
  visibility: Readonly<Record<string, boolean>>;
  isolated: string | null;
  onVisibilityChange: (name: string, visible: boolean) => void;
  onIsolateChange: (name: string | null) => void;
  /** True when there is no 3D view to act on: the buttons would change a state nobody can see. */
  disabled?: boolean;
}

/**
 * One row per piece from the mesh manifest, with show/hide and isolate controls.
 *
 * The manifest carries no piece dimension, so the dimensions field always reads `none`: this
 * panel never fabricates a size the exporter did not write. Visibility and isolation state are
 * owned by the caller (`App.tsx`), so the panel and the 3D scene share one source of truth.
 */
export function PiecePanel({
  pieces,
  visibility,
  isolated,
  onVisibilityChange,
  onIsolateChange,
  disabled = false,
}: PiecePanelProps) {
  return (
    <ul className="piece-panel">
      {pieces.map((piece) => {
        const visible = visibility[piece.name] ?? true;
        const isThisIsolated = isolated === piece.name;
        return (
          <li key={piece.name} className="piece-row">
            <span className="piece-name">{piece.name}</span>
            <span className="piece-dimensions">Dimensions: none</span>
            <button
              type="button"
              aria-pressed={visible}
              disabled={disabled}
              onClick={() => onVisibilityChange(piece.name, !visible)}
            >
              {visible ? `Hide ${piece.name}` : `Show ${piece.name}`}
            </button>
            <button
              type="button"
              aria-pressed={isThisIsolated}
              disabled={disabled}
              onClick={() => onIsolateChange(isThisIsolated ? null : piece.name)}
            >
              {`Isolate ${piece.name}`}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
