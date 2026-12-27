import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useExperimentSession } from '../hooks/useExperimentSession';
import TargetBrief from '../components/experiment/TargetBrief';
import StageInstructionModal from '../components/common/StageInstructionModal';
import {
  CategoryIcon,
  ArrowRight,
} from '../components/common/CategoryIcon';

export default function ExperimentWorkflowPage() {
  const navigate = useNavigate();
  const {
    session,
    grantConsent,
    showToast,
  } = useExperimentSession();

  const [hasConsented, setHasConsented] = useState(session.consentGiven);
  const [consentPending, setConsentPending] = useState(false);

  useEffect(() => {
    setHasConsented(session.consentGiven);
  }, [session.consentGiven]);


  const handleConsentSubmit = async () => {
    setConsentPending(true);
    try {
      await grantConsent();
      setHasConsented(true);
      showToast('Consent recorded. You can begin the study.', 'success');
    } catch (err) {
      showToast(err.message || 'Unable to record consent. Please try again.', 'error');
    } finally {
      setConsentPending(false);
    }
  };

  const handleProceedWithScenario = () => {
    if (!session.activeScenario) {
      showToast('Please wait for the target product to load.', 'error');
      return;
    }
    navigate('/query');
  };

  // STEP 1: Participant Information and Informed Consent Screen
  if (!hasConsented) {
    return (
      <div className="w-full max-w-xl mx-auto px-4 py-8">
        <div className="bg-white rounded-2xl p-6 border border-slate-200 space-y-4">
          <h1 className="text-2xl font-bold text-slate-950">Shopping search study</h1>
          <p className="text-sm text-slate-700">Compare three shopping search experiences and give your feedback. This is a simulation; no payment or real purchase is involved.</p>
          <ul className="text-sm text-slate-600 list-disc pl-5 space-y-1">
            <li>For participants aged 18 and above.</li>
            <li>Voluntary; your decision will not affect your marks.</li>
            <li>Your search, choices and ratings are recorded for academic research. Do not enter personal details.</li>
            <li>You may stop at any time by closing the page.</li>
          </ul>
          <details className="text-sm text-slate-600">
            <summary className="cursor-pointer font-medium text-primary">More about the study and your data</summary>
            <p className="mt-2">Prices, stock and fulfillment are simulated. Responses are associated with a randomly generated session ID, not a name or student number. Researcher access to responses is restricted. Closing the page does not delete information already recorded. Contact the study organizers with questions about participation or withdrawal.</p>
          </details>
          <button type="button" onClick={handleConsentSubmit} disabled={consentPending}
            className="w-full px-5 py-3 rounded-xl bg-primary text-white font-semibold disabled:opacity-50">
            {consentPending ? 'Starting…' : 'I am 18+ and agree to participate'}
          </button>
          <p className="text-xs text-slate-500 text-center">If you do not wish to participate, simply close this page.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="w-full max-w-[1360px] mx-auto px-4 sm:px-8 py-8 flex flex-col gap-8">
      <StageInstructionModal
        sessionId={session.sessionId}
        stageKey="setup"
        title="What to do"
        message="Review your shopping task. On the next screen, write the search you would normally use to find it."
      />
      <h1 className="text-2xl sm:text-3xl font-bold text-slate-950 pb-2 border-b border-slate-200/80">Your shopping task</h1>
      <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200 shadow-xs space-y-6">
        <div className="flex items-start gap-4 p-5 rounded-2xl bg-slate-50 border border-slate-200">
          <div className="w-11 h-11 rounded-2xl bg-blue-50 text-primary flex items-center justify-center border border-blue-100 shrink-0">
            <CategoryIcon category={session.category} size={22} />
          </div>
          {session.activeScenario ? <TargetBrief session={session} /> : <p>Loading your shopping task…</p>}
        </div>
        <button type="button" disabled={!session.activeScenario} onClick={handleProceedWithScenario}
          className="px-7 py-3.5 rounded-xl bg-primary hover:bg-blue-800 disabled:opacity-50 text-white font-semibold text-sm shadow-sm flex items-center justify-center gap-2">
          Continue to Search Query <ArrowRight size={16} />
        </button>
      </div>
    </div>
  );
}
