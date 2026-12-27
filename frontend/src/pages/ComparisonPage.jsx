import React, { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useExperimentSession } from '../hooks/useExperimentSession';
import { formatINR } from '../data/categories';
import { compactProduct, technicalModelNumbers, withoutTechnicalModels } from '../data/compactProduct.js';
import { ProductVisual, ArrowRight, AlertTriangle } from '../components/common/CategoryIcon';
import TargetBrief from '../components/experiment/TargetBrief';
import StageInstructionModal from '../components/common/StageInstructionModal';

function ResultCard({ product, rank, category, selected, disabled, onSelect }) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const { name, specs } = compactProduct(product);
  const fullTitle = product.product_title || '';
  const originalColour = product.product_color || '';
  const models = technicalModelNumbers(fullTitle);
  return (
    <article className={`relative rounded-xl border px-3 py-2 h-[120px] transition-colors ${selected
      ? 'bg-blue-50 border-primary ring-2 ring-primary/30'
      : 'bg-slate-50 border-slate-200 hover:border-primary hover:bg-blue-50/40'}`}>
      <button type="button"
        title={fullTitle + (originalColour ? '\nColour: ' + originalColour : '')}
        aria-label={`Choose ${name}, ${specs.join(", ")}, ${formatINR(product.final_price ?? product.price)}`}
        aria-pressed={selected}
        disabled={disabled}
        onClick={onSelect}
        className="absolute inset-0 z-10 rounded-xl cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary disabled:cursor-default"
      />
      <div className="flex items-center gap-2">
        <div className="w-10 h-10 shrink-0">
          <ProductVisual product={product} category={category} size="sm"
            className="w-full h-full" showBrandBadge={false} showColorSwatch={false}/>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex justify-between items-center gap-1 text-[11px] text-slate-500">
            <span>#{rank}</span>
            {selected && <span className="font-semibold text-primary">✓ Selected</span>}
          </div>
          <h3 className="font-semibold text-sm leading-tight line-clamp-2 min-h-[2.5em]">{name}</h3>
        </div>
      </div>
      <p className="truncate text-xs text-slate-600 h-4" title={specs.join(' · ')}>{specs.join(' · ')}</p>
      <div className="flex items-center gap-2 justify-between mt-1">
        <div className="min-w-0 flex flex-wrap items-baseline gap-x-2">
          <span className="font-bold text-sm text-slate-900">{formatINR(product.final_price ?? product.price)}</span>
          {product.partner_delivery_days != null ? <span className="text-[11px] text-emerald-700">Delivery: {product.partner_delivery_days}d</span> : <span className="text-[11px] text-slate-500">Standard</span>}
        </div>
        <button type="button" aria-expanded={detailsOpen}
          aria-label={`Details for ${name}`}
          onClick={() => setDetailsOpen(open => !open)}
          className="relative z-20 shrink-0 px-1 py-0.5 text-xs font-medium text-slate-600 hover:text-primary underline focus-visible:ring-2 focus-visible:ring-primary rounded">
          {detailsOpen ? 'Close' : 'Details'}
        </button>
      </div>
      {detailsOpen && <div role="region" aria-label="Product details" className="absolute z-30 top-[calc(100%+4px)] left-0 right-0 rounded-xl border border-slate-200 shadow-lg bg-white p-3 text-sm text-slate-800 break-words">
        <p className="font-semibold">{withoutTechnicalModels(fullTitle)}</p>
        {models.length > 0 && <p className="text-xs text-slate-600 mt-1">Model number: {models.join(", ")}</p>}
        {originalColour && <p className="text-xs text-slate-600 mt-1">Colour: {originalColour}</p>}
      </div>}
    </article>
  );
}

export default function ComparisonPage() {
  const navigate = useNavigate();
  const { session, updateConditionRating } = useExperimentSession();
  const resultsData = session.searchResults;

  if (!session.consentGiven || !resultsData || !resultsData.orderedColumns) {
    return (
      <div className="w-full max-w-[800px] mx-auto px-4 py-16 text-center space-y-4">
        <AlertTriangle size={36} className="text-amber-500 mx-auto" />
        <h2 className="text-xl font-bold text-slate-900">No Search Results Available</h2>
        <p className="text-sm text-slate-500">Run a search to see the results.</p>
        <Link to="/query" className="inline-flex px-5 py-2.5 rounded-xl bg-primary text-white text-sm font-semibold">Go to search →</Link>
      </div>
    );
  }

  const ratings = session.feedback.condition_ratings;
  const allChosen = resultsData.orderedColumns.every(col => ratings[col.conditionId]?.selectedProductId !== undefined);
  return (
    <div className="w-full max-w-[1360px] mx-auto px-3 sm:px-6 py-5 flex flex-col gap-3">
      <StageInstructionModal sessionId={session.sessionId} stageKey="comparison" title="What to do"
        message="Choose the closest match in each set of results, or choose none. Hover over a product or tap Details to see the full description."
      />
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl sm:text-2xl font-bold text-slate-950">Compare the search results</h1>
        <Link to="/query" className="text-xs font-medium text-primary shrink-0">Edit search →</Link>
      </div>
      <p className="text-xs text-slate-600 break-words">Your search: {resultsData.query}</p>
      <div className="sticky top-[98px] z-40 bg-white border border-slate-200 rounded-xl px-3 py-2 shadow-sm">
        <TargetBrief session={session} compact />
      </div>

      {/* Keep each system's original ranking, randomized order and selections. */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 items-stretch">
        {resultsData.orderedColumns.map((colSlot, colIdx) => {
          const { variantLabel, data, conditionId } = colSlot;
          const selected = ratings[conditionId]?.selectedProductId;
          const results = data?.results || [];
          return (
            <section key={colSlot.shortCode || colIdx} className="bg-white rounded-2xl border border-slate-200 p-3 flex flex-col gap-2">
              <h2 className="text-sm font-bold text-slate-900 pb-1">{variantLabel}</h2>
              <div className="flex flex-col gap-2">
                {results.map((product, rankIdx) => <ResultCard
                  key={product.product_id || rankIdx} product={product} rank={rankIdx + 1}
                  category={session.category} selected={selected === product.product_id}
                  disabled={session.feedback.submitted}
                  onSelect={() => updateConditionRating(conditionId, 'selectedProductId', product.product_id)}
                />)}
              </div>
              <button type="button" aria-pressed={selected === null} disabled={session.feedback.submitted}
                onClick={() => updateConditionRating(conditionId, 'selectedProductId', null)}
                className={`mt-auto w-full rounded-xl border px-3 py-2 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-default ${selected === null
                  ? 'bg-blue-50 text-primary border-primary ring-2 ring-primary/30'
                  : 'bg-white text-slate-600 border-slate-200 hover:border-slate-400 hover:bg-slate-50'}`}>
                {selected === null && '✓ '}None of these match closely
              </button>
            </section>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3 pb-5">
        <button type="button" disabled={!allChosen} onClick={() => navigate('/feedback')}
          className="px-6 py-3 rounded-xl bg-primary hover:bg-blue-800 disabled:opacity-50 text-white font-semibold text-sm flex items-center gap-2">
          Continue to Feedback <ArrowRight size={16} />
        </button>
      </div>
    </div>
  );
}
