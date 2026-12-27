import React, { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useExperimentSession } from '../hooks/useExperimentSession';
import { formatINR } from '../data/categories';
import { compactProduct, technicalModelNumbers } from '../data/compactProduct.js';
import { hasResultChoice, hasSystemFeedback, initialResultIndex, nextResultIndex } from '../data/resultSequence.js';
import { ProductVisual, ArrowRight, AlertTriangle } from '../components/common/CategoryIcon';
import RatingControl from '../components/feedback/RatingControl';
import TargetBrief from '../components/experiment/TargetBrief';
import StageInstructionModal from '../components/common/StageInstructionModal';

function ResultCard({ product, rank, category, selected, disabled, onSelect }) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const { name, specs } = compactProduct(product);
  const fullTitle = product.product_title || '';
  const originalColour = product.product_color || '';
  const models = technicalModelNumbers(fullTitle);
  return (
    <article className={`relative rounded-xl border px-3 py-2 h-[144px] transition-colors ${selected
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
      <p className="line-clamp-2 text-xs text-slate-600 min-h-4" title={specs.join(' · ')}>{specs.join(' · ')}</p>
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
        <p className="font-semibold">{fullTitle}</p>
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
  const columns = resultsData?.orderedColumns || [];
  const ratings = session.feedback.condition_ratings;
  const [currentIndex, setCurrentIndex] = useState(() => initialResultIndex(columns, ratings));
  const [ratingOpen, setRatingOpen] = useState(false);

  if (session.feedback.submitted) return <div className="p-8 text-center"><Link to="/feedback" className="text-primary">View submitted response</Link></div>;
  if (!session.consentGiven || !columns.length) {
    return (
      <div className="w-full max-w-[800px] mx-auto px-4 py-16 text-center space-y-4">
        <AlertTriangle size={36} className="text-amber-500 mx-auto" />
        <h2 className="text-xl font-bold text-slate-900">No Search Results Available</h2>
        <p className="text-sm text-slate-500">Run a search to see the results.</p>
        <Link to="/query" className="inline-flex px-5 py-2.5 rounded-xl bg-primary text-white text-sm font-semibold">Go to search →</Link>
      </div>
    );
  }

  const index = Math.min(currentIndex, columns.length - 1);
  const current = columns[index];
  const { variantLabel, data, conditionId } = current;
  const selected = ratings[conditionId]?.selectedProductId;
  const results = data?.results || [];
  const canContinue = hasResultChoice(current, ratings);
  const canAdvance = hasSystemFeedback(current, ratings);
  const chosenProduct = results.find(product => product.product_id === selected);

  function moveTo(next) {
    setCurrentIndex(next);
    setRatingOpen(false);
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function showRating(open) {
    setRatingOpen(open);
    window.scrollTo({ top: 0, behavior: 'auto' });
  }

  function advance() {
    const next = nextResultIndex(index, columns, ratings);
    if (next === null) navigate('/feedback');
    else if (next !== index) moveTo(next);
  }
  return (
    <div className="w-full max-w-[1360px] mx-auto px-3 sm:px-6 py-5 flex flex-col gap-3">
      <StageInstructionModal sessionId={session.sessionId} stageKey="comparison" title="What to do"
        message="Choose a product you’d buy, or none. Rate each set before moving to the next. Hover or tap Details for more."
      />
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl sm:text-2xl font-bold text-slate-950">Compare the search results</h1>
        <Link to="/query" className="text-xs font-medium text-primary shrink-0">Edit search →</Link>
      </div>
      <p className="text-xs text-slate-600 break-words">Your search: {resultsData.query}</p>
      <div className="sticky top-[98px] z-40 bg-white border border-slate-200 rounded-xl px-3 py-2 shadow-sm">
        <TargetBrief session={session} compact />
      </div>

      {ratingOpen ? <section className="bg-white rounded-2xl border border-slate-200 p-4 sm:p-5 max-w-3xl w-full mx-auto space-y-4">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-bold text-slate-900">Rate {variantLabel}</h2>
          <span className="text-sm text-slate-600">Results {index + 1} of {columns.length}</span>
        </div>
        <p className="text-sm text-slate-600">Your choice: {chosenProduct ? compactProduct(chosenProduct).name : 'No close match'}</p>
        <RatingControl columnSlot={current} ratings={ratings[conditionId]} onRateMetric={updateConditionRating}
          columnIndex={index} searchType={session.searchType} />
        <div className="flex items-center justify-between gap-3">
          <button type="button" onClick={() => showRating(false)} className="px-4 py-2 rounded-xl border border-slate-200 text-sm font-medium">← Back to results</button>
          <button type="button" disabled={!canAdvance} onClick={advance}
            className="px-6 py-3 rounded-xl bg-primary hover:bg-blue-800 disabled:opacity-50 text-white font-semibold text-sm flex items-center gap-2">
            {index === columns.length - 1 ? 'Continue to Feedback' : 'Next results'} <ArrowRight size={16}/>
          </button>
        </div>
      </section> : <section key={conditionId} className="bg-white rounded-2xl border border-slate-200 p-4 sm:p-5 flex flex-col gap-4">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-bold text-slate-900">{variantLabel}</h2>
          <span className="text-sm font-medium text-slate-600" aria-live="polite">Results {index + 1} of {columns.length}</span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5 gap-3">
          {results.map((product, rankIdx) => <ResultCard
            key={product.product_id || rankIdx} product={product} rank={rankIdx + 1}
            category={session.category} selected={selected === product.product_id}
            disabled={session.feedback.submitted}
            onSelect={() => updateConditionRating(conditionId, 'selectedProductId', product.product_id)}
          />)}
        </div>
        <button type="button" aria-pressed={selected === null} disabled={session.feedback.submitted}
          onClick={() => updateConditionRating(conditionId, 'selectedProductId', null)}
          className={`self-start rounded-xl border px-4 py-2 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-default ${selected === null
            ? 'bg-blue-50 text-primary border-primary ring-2 ring-primary/30'
            : 'bg-white text-slate-600 border-slate-200 hover:border-slate-400 hover:bg-slate-50'}`}>
          {selected === null && '✓ '}None of these match closely
        </button>
        <div className="flex items-center justify-between gap-3 pt-2 border-t border-slate-100">
          <button type="button" disabled={index === 0} onClick={() => moveTo(index - 1)}
            className="px-4 py-2 rounded-xl border border-slate-200 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:invisible">
            ← Previous
          </button>
          <button type="button" disabled={!canContinue} onClick={() => showRating(true)}
            className="px-6 py-3 rounded-xl bg-primary hover:bg-blue-800 disabled:opacity-50 text-white font-semibold text-sm flex items-center gap-2">
            Rate this system <ArrowRight size={16} />
          </button>
        </div>
      </section>}
    </div>
  );
}
