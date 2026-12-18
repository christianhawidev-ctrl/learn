import type { BrainStructure } from './BrainViewer';

type Shape = { path: string; label: string; x: number; y: number; color: string };

/** A lightweight, accessible 2D fallback and lesson diagram (not a model substitute). */
export default function BrainSchematic({ structures, selectedId, onSelect }: { structures: BrainStructure[]; selectedId: string; onSelect: (id: string) => void }) {
  // These deliberately simple paths are educational diagrams, not diagnostic images.
  const diagram: Record<string, Shape> = {
    'frontal-lobe': { path: 'M42 105 Q35 45 105 28 Q157 28 170 75 L158 126 Q100 145 42 105Z', label: 'Frontal', x: 70, y: 70, color: '#fbbf24' },
    'parietal-lobe': { path: 'M158 42 Q205 40 215 90 L202 139 Q174 132 158 126Z', label: 'Parietal', x: 174, y: 70, color: '#a78bfa' },
    'temporal-lobe': { path: 'M70 128 Q120 155 174 132 L190 168 Q135 202 82 172Z', label: 'Temporal', x: 105, y: 165, color: '#34d399' },
    'occipital-lobe': { path: 'M202 90 Q235 110 218 151 L190 168 L202 139Z', label: 'Occipital', x: 202, y: 125, color: '#60a5fa' },
    cerebellum: { path: 'M120 177 Q160 160 190 178 Q181 215 145 218 Q115 207 120 177Z', label: 'Cerebellum', x: 135, y: 195, color: '#fb7185' },
    brainstem: { path: 'M139 151 L163 151 L169 202 L151 220 L135 202Z', label: 'Brainstem', x: 143, y: 183, color: '#f97316' },
    hippocampus: { path: 'M105 112 Q130 90 151 112 Q135 139 108 132Z', label: 'Hippocampus', x: 110, y: 117, color: '#2dd4bf' },
    amygdala: { path: 'M90 105 Q108 90 122 105 Q110 124 92 119Z', label: 'Amygdala', x: 94, y: 108, color: '#e879f9' },
    thalamus: { path: 'M125 90 L151 90 L157 115 L130 119Z', label: 'Thalamus', x: 132, y: 105, color: '#38bdf8' },
    hypothalamus: { path: 'M130 119 L153 117 L157 137 L137 143Z', label: 'Hypothalamus', x: 135, y: 130, color: '#facc15' },
  };
  return <svg viewBox="0 0 250 235" className="h-full max-h-[430px] w-full" role="img" aria-label="2D brain learning diagram">
    <rect x="1" y="1" width="248" height="233" rx="18" fill="#f8fafc" />
    {structures.map((structure) => {
      const shape = diagram[structure.id];
      if (!shape) return null;
      const selected = structure.id === selectedId;
      return <g key={structure.id} role="button" tabIndex={0} aria-label={`Select ${structure.name}`} onClick={() => onSelect(structure.id)} onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') onSelect(structure.id); }} className="cursor-pointer focus:outline-none">
        <path d={shape.path} fill={shape.color} fillOpacity={selected ? 0.98 : 0.55} stroke={selected ? '#0f172a' : '#ffffff'} strokeWidth={selected ? 3 : 1.5} />
        <text x={shape.x} y={shape.y} textAnchor="middle" fontSize="8" fontWeight="700" fill="#0f172a" pointerEvents="none">{shape.label}</text>
      </g>;
    })}
    <text x="125" y="228" textAnchor="middle" fontSize="8" fill="#64748b">Select a region · 2D fallback / lesson diagram</text>
  </svg>;
}
