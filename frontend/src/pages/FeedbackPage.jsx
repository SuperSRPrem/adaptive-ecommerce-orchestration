import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useExperimentSession } from '../hooks/useExperimentSession';
import { hasSystemFeedback } from '../data/resultSequence.js';
import TargetBrief from '../components/experiment/TargetBrief';
import { compactProduct } from '../data/compactProduct.js';
import { formatINR } from '../data/categories';
import StageInstructionModal from '../components/common/StageInstructionModal';

const BACKGROUND = [
  ['age_group', 'Age group', [['18-20','18–20'],['21-24','21–24'],['25-34','25–34'],['35+','35 or above']]],
  ['shopping_frequency', 'How often do you shop online?', [['weekly','Weekly or more'],['monthly','Monthly'],['few_times_year','A few times a year'],['rarely_never','Rarely or never']]],
  ['electronics_experience', 'Have you purchased electronics online before?', [['yes','Yes'],['no','No']]],
  ['search_familiarity', 'How familiar are you with online shopping search?', [['very','Very familiar'],['somewhat','Somewhat familiar'],['not_very','Not very familiar']]],
];

export default function FeedbackPage() {
  const { session, updateFeedbackField, submitQuestionnaire } = useExperimentSession();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const feedback = session.feedback;
  const columns = session.searchResults?.orderedColumns || [];
  const ratings = feedback.condition_ratings;
  if (feedback.submitted) return <div className="max-w-xl mx-auto px-4 py-12 text-center space-y-3">
    <h1 className="text-3xl font-bold">Thank you for participating!</h1>
    <p>Your response has been recorded. You can close this page.</p>
  </div>;
  if (!session.consentGiven || !columns.length) return <div className="p-8 text-center"><Link to="/experiment" className="text-primary">Start the study</Link></div>;

  if (!columns.every(col => hasSystemFeedback(col, ratings))) return <div className="p-8 text-center">
    <Link to="/comparison" className="text-primary">Continue rating the search results</Link>
  </div>;
  const required = BACKGROUND.length + 1;
  const answered = BACKGROUND.filter(([k]) => feedback.background?.[k]).length + (columns.some(col => col.conditionId === feedback.preferred_condition) ? 1 : 0);
  const complete = answered === required;
  const submit = async (e) => {
    e.preventDefault();
    if (!complete || busy) return;
    setBusy(true); setError('');
    try { await submitQuestionnaire(); } catch (err) { setError(err.message || 'Unable to submit. Please try again.'); }
    finally { setBusy(false); }
  };
  return <div className="w-full max-w-5xl mx-auto px-4 py-6 space-y-5">
    <StageInstructionModal sessionId={session.sessionId} stageKey="feedback" title="What to do"
      message="Choose the system you liked best and answer a few questions about your shopping habits."/>
    <div className="flex items-center justify-between gap-3">
      <h1 className="text-2xl font-bold">Final feedback</h1>
      <span className="text-sm text-slate-600">{answered}/{required} answered</span>
    </div>
    <div className="bg-white p-4 rounded-xl border border-slate-200 text-sm">
      <TargetBrief session={session}/>
      <Link to="/comparison" className="block mt-1 text-primary font-medium">View or change your choices</Link>
    </div>
    <form onSubmit={submit} className="space-y-5">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
        {columns.map(col => {
          const selected = ratings[col.conditionId]?.selectedProductId;
          const product = col.data.results.find(p => p.product_id === selected);
          return <div key={col.conditionId} className="rounded-xl border bg-white p-3 text-sm">
            <h3 className="font-semibold">{col.variantLabel}</h3>
            <p className="text-slate-600">Your choice: {product ? compactProduct(product).name : 'No close match'}</p>
            <details className="mt-2 text-xs">
              <summary className="cursor-pointer text-primary">View results</summary>
              <ol className="list-decimal pl-4 mt-2 space-y-1">
                {col.data.results.map(p => <li key={p.product_id}>{compactProduct(p).name} — {formatINR(p.final_price ?? p.price)}</li>)}
              </ol>
            </details>
          </div>;
        })}
      </div>
      <section className="rounded-xl border bg-white p-4 space-y-3">
        <h2 className="font-bold">Which system did you prefer?</h2>
        {columns.map(col => [col.conditionId, col.variantLabel]).map(([value,label]) =>
          <label key={value} className="flex gap-2 items-center text-sm">
            <input type="radio" name="preference" checked={feedback.preferred_condition === value} onChange={() => updateFeedbackField({ preferred_condition: value })}/>{label}
          </label>)}
      </section>
      <section className="rounded-xl border bg-white p-4 space-y-3">
        <h2 className="font-bold">About you</h2>
        {BACKGROUND.map(([key,label,options]) => <label key={key} className="block text-sm font-medium">
          {label}
          <select value={feedback.background?.[key] || ''} className="block w-full p-2 border rounded-lg mt-1"
            onChange={e => updateFeedbackField({ background: {...feedback.background, [key]: e.target.value} })}>
            <option value="">Select an answer</option>
            {[...options,['prefer_not_to_say','Prefer not to say']].map(([v,l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>)}
        <label className="block text-sm font-medium">What influenced your preference? (Optional)
          <textarea className="block w-full rounded-lg border p-2 mt-1" rows={3} maxLength={500} value={feedback.comments}
            onChange={e => updateFeedbackField({ comments: e.target.value })}/>
        </label>
      </section>
      {error && <p role="alert" className="text-red-700 text-sm">{error}</p>}
      <button type="submit" disabled={!complete || busy} className="w-full bg-primary rounded-xl text-white font-semibold py-3 disabled:opacity-50">
        {busy ? 'Submitting…' : 'Submit response'}
      </button>
      {!complete && <p className="text-sm text-slate-500 text-center">Please answer all questions before submitting.</p>}
    </form>
  </div>;
}
