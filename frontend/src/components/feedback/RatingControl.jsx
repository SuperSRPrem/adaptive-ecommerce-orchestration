import React from 'react';

export const PER_SYSTEM_RATING_QUESTIONS = [
  { key: 'overallSatisfaction', label: 'How satisfied were you with these results?', anchors: ['Very dissatisfied','Dissatisfied','Neutral','Satisfied','Very satisfied'] },
  { key: 'perceivedRelevance', label: 'How closely did these results match your requirements?', anchors: ['Not at all','Slightly','Moderately','Very closely','Completely'] },
  { key: 'perceivedDiversity', label: 'How satisfied were you with the variety of suitable products?', anchors: ['Very dissatisfied','Dissatisfied','Neutral','Satisfied','Very satisfied'] },
  { key: 'easeOfFinding', label: 'How easy was it to find a suitable product?', anchors: ['Very difficult','Difficult','Neutral','Easy','Very easy'] },
  { key: 'purchaseIntention', label: 'How likely would you be to purchase a product at the displayed price?' },
  { key: 'returnIntention', label: 'How likely would you be to use this search system again?' },
  { key: 'repeatPurchaseIntention', label: 'If you made a purchase using this system, how likely would you be to use it for another purchase in the future?' },
];
const LIKELIHOOD = ['Very unlikely','Unlikely','Neither likely nor unlikely','Likely','Very likely'];

export default function RatingControl({
  columnSlot,
  ratings,
  onRateMetric,
  blindedMode = true,
  columnIndex = 0,
  searchType = "specific",
}) {
  const { displayLabel, variantLabel, conditionId } = columnSlot || {};
  const currentRatings = ratings || {
    overallSatisfaction: null,
    perceivedRelevance: null,
    easeOfFinding: null,
    returnIntention: null,
    repeatPurchaseIntention: null,
    targetRetrievalOutcome: null,
  };

  const letterBadge = String.fromCharCode(65 + columnIndex);

  return (
    <div className="flex flex-col rounded-2xl bg-slate-50 border border-slate-200 p-4 shadow-2xs space-y-3.5">
      <div className="flex items-center justify-between pb-3 border-b border-slate-200/80">
        <div className="flex items-center gap-2.5">
          <span className="w-7 h-7 rounded-lg bg-slate-900 text-white font-mono text-xs font-bold flex items-center justify-center shrink-0">
            {letterBadge}
          </span>
          <div>
            <h3 className="font-bold text-slate-900 text-sm">
              {variantLabel || `System ${letterBadge}`}
            </h3>
            <p className="text-[11px] font-mono text-slate-500">
              {blindedMode
                ? displayLabel || `Search Experience ${letterBadge}`
                : `${displayLabel} (${conditionId})`}
            </p>
          </div>
        </div>
      </div>

      <div className="space-y-3">
        {PER_SYSTEM_RATING_QUESTIONS.map((row) => {
          const anchors = row.anchors || LIKELIHOOD;
          const currentVal = currentRatings[row.key];
          return (
            <div
              key={row.key}
              className="bg-white rounded-xl border border-slate-200/90 p-3 space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-slate-800 leading-snug">
                  {row.label}
                </span>
                <span className="font-mono text-[11px] font-bold text-primary shrink-0 tabular-nums">
                  {currentVal ? `${currentVal} / 5` : 'Select 1–5'}
                </span>
              </div>

              <div
                className="grid grid-cols-5 gap-1.5"
                role="radiogroup"
                aria-label={`${variantLabel || displayLabel} — ${row.label}`}
              >
                {[1, 2, 3, 4, 5].map((scoreVal) => {
                  const isSelected = currentVal === scoreVal;
                  return (
                    <button
                      key={scoreVal}
                      type="button"
                      aria-pressed={isSelected}
                      aria-label={scoreVal + ": " + anchors[scoreVal - 1]}
                      onClick={() => onRateMetric(conditionId, row.key, scoreVal)}
                      className={`min-w-0 py-2 rounded-lg font-mono text-xs font-bold transition-all ${
                        isSelected
                          ? 'bg-primary text-white shadow-2xs ring-2 ring-primary/30'
                          : 'bg-slate-100 hover:bg-slate-200/80 text-slate-700'
                      }`}
                    >
                      <span className="block">{scoreVal}</span><span className="block break-words text-[10px] font-normal font-sans leading-tight mt-1">{anchors[scoreVal - 1]}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      <div className="bg-white rounded-xl border border-slate-200/90 p-3 space-y-2">
        <p className="text-xs font-semibold text-slate-800">Did you find the product you wanted?</p>
        {[
          ['exact', searchType === 'specific' ? 'Yes, the exact product' : 'Yes, all my selected requirements'],
          ['alternative', 'I found a suitable alternative'],
          ['none', 'No suitable product'],
        ].map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-xs text-slate-700">
            <input type="radio" name={`outcome-${conditionId}`} checked={currentRatings.targetRetrievalOutcome === value}
              onChange={() => onRateMetric(conditionId, 'targetRetrievalOutcome', value)} />
            {label}
          </label>
        ))}
      </div>


    </div>
  );
}
