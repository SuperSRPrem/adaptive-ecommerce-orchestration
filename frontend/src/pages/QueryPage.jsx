import React, { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useExperimentSession } from '../hooks/useExperimentSession';
import TargetBrief from '../components/experiment/TargetBrief';
import StageInstructionModal from '../components/common/StageInstructionModal';
import {
  CategoryIcon,
  RefreshCw,
  AlertTriangle,
  ArrowRight,
} from '../components/common/CategoryIcon';

export default function QueryPage() {
  const navigate = useNavigate();
  const {
    session,
    setUserQuery,
    runComparisonExperiment,
    showToast,
  } = useExperimentSession();

  const [isRunning, setIsRunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const activeScenario = session.activeScenario;

  // If user arrived without selecting a scenario or defining specs, redirect to /experiment
  if (!session.consentGiven || !activeScenario) {
    return (
      <div className="w-full max-w-[800px] mx-auto px-4 py-16 text-center space-y-4">
        <AlertTriangle size={36} className="text-amber-500 mx-auto" />
        <h2 className="text-xl font-bold text-slate-900">No Target Task Configured</h2>
        <p className="text-sm text-slate-500 max-w-md mx-auto">
          Please review your shopping task before entering a search query.
        </p>
        <Link
          to="/experiment"
          className="inline-flex px-5 py-2.5 rounded-xl bg-primary text-white text-sm font-semibold hover:bg-blue-800 transition-colors"
        >
          Go to Task Setup →
        </Link>
      </div>
    );
  }


  const handleQueryChange = (val) => {
    if (errorMsg) setErrorMsg('');
    setUserQuery(val);
  };

  const handleRunSearch = async (e) => {
    if (e) e.preventDefault();
    const trimmed = (session.userQuery || '').trim();
    if (!trimmed) {
      setErrorMsg('Please enter your own natural-language search query.');
      showToast('Please type a search query.', 'error');
      return;
    }

    setErrorMsg('');
    setIsRunning(true);

    try {
      await runComparisonExperiment(trimmed);
      showToast('Search completed. Compare the three sets of results.', 'success');
      navigate('/comparison');
    } catch (err) {
      setErrorMsg(err.message || 'Search execution failed.');
    } finally {
      setIsRunning(false);
    }
  };

  return (
    <div className="w-full max-w-[1100px] mx-auto px-4 sm:px-8 py-8 flex flex-col gap-6">
      <StageInstructionModal
        sessionId={session.sessionId}
        stageKey="query"
        title="What to do"
        message="Type the search you would normally use to find your assigned shopping task. Do not include personal information."
      />

      {/* Step Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <nav className="flex items-center gap-1.5 text-xs text-slate-500 font-mono mb-1">
            <Link to="/experiment" className="hover:text-primary transition-colors">
              Task Setup
            </Link>
            <span>/</span>
            <span className="text-slate-800 font-semibold">Stage 02 · Query Entry</span>
          </nav>
          <h1 className="text-2xl sm:text-3xl font-bold text-slate-950 tracking-tight">
            Write Your Search Query
          </h1>
        </div>
      </div>

      <div className="bg-white p-6 rounded-3xl border border-slate-200 shadow-xs space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-3">
            <CategoryIcon category={session.category} size={22} />
            <TargetBrief session={session} />
          </div>
          <Link to="/experiment" className="text-xs text-primary font-semibold shrink-0">Review Task →</Link>
        </div>
      </div>

      {/* Query Formulation Input Box */}
      <form
        onSubmit={handleRunSearch}
        className="bg-white p-6 rounded-3xl border border-slate-200 shadow-xs space-y-4"
      >
        <div className="flex items-center justify-between">
          <label htmlFor="participant-query-input" className="text-sm font-bold text-slate-900">
            Enter your search query:
          </label>
          <span className="text-xs font-mono text-slate-400">
            {session.userQuery?.length || 0} characters
          </span>
        </div>

        <div className="relative">
          <textarea
            id="participant-query-input"
            rows={3}
            maxLength={500}
            disabled={isRunning}
            value={session.userQuery || ''}
            onChange={(e) => handleQueryChange(e.target.value)}
            placeholder="Type your search query in your own words..."
            className="w-full p-4 rounded-2xl bg-slate-50 focus:bg-white text-slate-900 placeholder:text-slate-400 border border-slate-200 focus:border-primary focus:ring-2 focus:ring-blue-100 text-base font-medium transition-all outline-none resize-none"
          />
        </div>

        {errorMsg && (
          <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-center gap-2">
            <AlertTriangle size={15} className="shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        <div className="pt-2 flex items-center justify-between">
          <Link
            to="/experiment"
            className="text-xs font-medium text-slate-500 hover:text-slate-800 transition-colors"
          >
            ← Back to Task Setup
          </Link>

          <button
            type="submit"
            disabled={isRunning}
            className="px-8 py-3.5 rounded-xl bg-primary hover:bg-blue-800 disabled:opacity-60 text-white font-semibold text-sm shadow-sm hover:shadow transition-all flex items-center gap-2"
          >
            {isRunning ? (
              <>
                <RefreshCw size={16} className="animate-spin" />
                <span>Running search...</span>
              </>
            ) : (
              <>
                <span>Search &amp; Compare Results</span>
                <ArrowRight size={16} />
              </>
            )}
          </button>
        </div>
      </form>
    </div>
  );
}
