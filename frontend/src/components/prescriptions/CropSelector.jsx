import { useRef, useState } from 'react';

/**
 * Shows the prescription image and lets the caretaker drag a box around ONE medicine
 * name. Reports the box in the image's own pixels (what the server crops).
 * Boxes from earlier suggestions are outlined so it is clear what was already read.
 */
export default function CropSelector({ src, naturalWidth, naturalHeight, box, onChange, marks = [] }) {
  const wrapRef = useRef(null);
  const [drag, setDrag] = useState(null);

  function toImage(clientX, clientY) {
    const r = wrapRef.current.getBoundingClientRect();
    const sx = naturalWidth / r.width;
    const sy = naturalHeight / r.height;
    return {
      x: Math.min(naturalWidth, Math.max(0, Math.round((clientX - r.left) * sx))),
      y: Math.min(naturalHeight, Math.max(0, Math.round((clientY - r.top) * sy))),
    };
  }

  function onPointerDown(e) {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    wrapRef.current.setPointerCapture?.(e.pointerId);
    const p = toImage(e.clientX, e.clientY);
    setDrag({ start: p });
    onChange(null);
  }

  function onPointerMove(e) {
    if (!drag) return;
    const p = toImage(e.clientX, e.clientY);
    const x = Math.min(drag.start.x, p.x);
    const y = Math.min(drag.start.y, p.y);
    onChange({ x, y, width: Math.abs(p.x - drag.start.x), height: Math.abs(p.y - drag.start.y) });
  }

  function onPointerUp() {
    setDrag(null);
  }

  const pct = (b) => ({
    left: `${(b.x / naturalWidth) * 100}%`,
    top: `${(b.y / naturalHeight) * 100}%`,
    width: `${(b.width / naturalWidth) * 100}%`,
    height: `${(b.height / naturalHeight) * 100}%`,
  });

  return (
    <div
      ref={wrapRef}
      className="relative inline-block max-w-full cursor-crosshair touch-none select-none rounded-xl border-2 border-slate-300"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      data-testid="crop-area"
    >
      <img src={src} alt="Uploaded prescription" draggable={false} className="block max-h-[70vh] max-w-full" />
      {marks.map((m) => (
        <div key={m.id} className="pointer-events-none absolute border-2 border-dashed border-slate-500/70" style={pct(m.crop)} />
      ))}
      {box && box.width > 0 && box.height > 0 && (
        <div className="pointer-events-none absolute border-4 border-brand-600 bg-brand-500/10" style={pct(box)} />
      )}
    </div>
  );
}

/** Small picture of one selected area, so the caretaker can compare it with the suggestion. */
export function CropPreview({ src, crop, label }) {
  const ref = useRef(null);
  const scale = Math.min(1, 240 / crop.width, 90 / crop.height);
  const w = Math.max(1, Math.round(crop.width * scale));
  const h = Math.max(1, Math.round(crop.height * scale));

  function draw(img) {
    const ctx = ref.current?.getContext?.('2d');
    if (ctx) ctx.drawImage(img, crop.x, crop.y, crop.width, crop.height, 0, 0, w, h);
  }

  return (
    <span className="inline-block overflow-hidden rounded-lg border border-slate-300 bg-white">
      <canvas ref={ref} width={w} height={h} role="img" aria-label={label} className="block" />
      <img src={src} alt="" hidden onLoad={(e) => draw(e.currentTarget)} />
    </span>
  );
}
