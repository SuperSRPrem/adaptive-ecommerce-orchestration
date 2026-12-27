import React from 'react';
import { formatINR } from '../../data/categories';

const LABELS = {
  min_price: 'Minimum price', max_price: 'Maximum price', min_ram_gb: 'Minimum RAM',
  min_storage_gb: 'Minimum storage', min_screen_size: 'Minimum screen size', max_screen_size: 'Maximum screen size',
  min_capacity_cu_ft: 'Minimum capacity', max_capacity_cu_ft: 'Maximum capacity',
  color: 'Color', brand: 'Brand', feature: 'Feature',
};

export default function TargetBrief({ session, compact = false }) {
  const target = session.activeScenario;
  if (target?.task_title) {
    if (compact) return <div className="text-sm text-slate-700">
      <h2 className="font-bold text-slate-900">{target.task_title}</h2>
      <p className="text-xs mt-0.5">{target.task_requirements.join(' · ')}</p>
    </div>;
    return <div className="text-sm text-slate-700 space-y-2">
      <h2 className="text-lg sm:text-xl font-bold text-slate-900">{target.task_title}</h2>
      <ul className="space-y-1">
        {target.task_requirements.map(requirement => <li key={requirement}>{requirement}</li>)}
      </ul>
    </div>;
  }
  const requirements = Object.entries(target?.target_constraints || {}).filter(([k, v]) => LABELS[k] && v != null);
  return <div className="text-sm text-slate-700">
    <strong className="text-slate-900">Your target: </strong>
    {target?.target_product_title || session.category}
    {requirements.length > 0 && <span> — {requirements.map(([key, value]) => {
      const formatted = key.includes('price') ? formatINR(value) : key.endsWith('_gb') ? value + ' GB' : key.includes('screen_size') ? value + '"' : key.includes('capacity') ? value + ' cu. ft.' : value;
      return LABELS[key] + ': ' + formatted;
    }).join(' · ')}</span>}
  </div>;
}
