import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useExperimentSession } from '../hooks/useExperimentSession';
import { getCategoryById, CATEGORIES } from '../data/categories';
import ProductSpecificationBuilder from '../components/experiment/ProductSpecificationBuilder';
import StageInstructionModal from '../components/common/StageInstructionModal';
import {
  CategoryIcon,
  FlaskConical,
  ShieldCheck,
  CheckCircle2,
  ArrowRight,
  Info,
} from '../components/common/CategoryIcon';

export default function ExperimentWorkflowPage() {
  const navigate = useNavigate();
  const {
    session,
    grantConsent,
    setDynamicSpecification,
    showToast,
  } = useExperimentSession();

  const [hasConsented, setHasConsented] = useState(session.consentGiven);
  const [consentPending, setConsentPending] = useState(false);
  const [generalCategory, setGeneralCategory] = useState(session.activeScenario?.isDynamic ? session.category : null);

  useEffect(() => {
    setHasConsented(session.consentGiven);
  }, [session.consentGiven]);

  const activeCategoryObj = getCategoryById(session.category);
  const isSpecificTask = session.searchType === 'specific';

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

  const handleConfirmSpecification = (specs) => {
    setDynamicSpecification(specs);
    showToast('Requirements saved. Proceeding to query entry.', 'success');
    navigate('/query');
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

  // STEP 2: Task Setup Screen (Specific Product Search Task OR General Product Requirements Task)
  return (
    <div className="w-full max-w-[1360px] mx-auto px-4 sm:px-8 py-8 flex flex-col gap-8">
      <StageInstructionModal
        sessionId={session.sessionId}
        stageKey="setup"
        title="What to do"
        message={
          isSpecificTask
            ? 'Review the product you have been asked to find. On the next screen, write the search query you would normally use to look for this product.'
            : 'Choose the type of product and the specifications you would be looking to buy. On the next screen, you’ll write a search query just as you would on a shopping website like Amazon.'
        }
      />

      {/* Step Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 pb-2 border-b border-slate-200/80">
        <div>
          <h1 className="text-2xl sm:text-3xl font-bold text-slate-950">
            {isSpecificTask ? 'Your target product' : 'Choose your product requirements'}
          </h1>
        </div>
      </div>

      {/* Task Body: Specific Target Review OR General Specification Builder */}
      {isSpecificTask ? (
        <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200 shadow-xs space-y-6">
          <div className="flex items-center gap-3 pb-4 border-b border-slate-100">
            <div className="w-11 h-11 rounded-2xl bg-blue-50 text-primary flex items-center justify-center border border-blue-100 shrink-0">
              <CategoryIcon category={session.category} size={22} />
            </div>
            <div>
              <div className="text-xs font-mono font-bold uppercase tracking-wider text-primary">
                Assigned Target Product
              </div>
              <div className="text-xs text-slate-500 font-mono capitalize mt-0.5">
                Category: {activeCategoryObj?.name || session.category}
              </div>
            </div>
          </div>

          {session.activeScenario ? (
            <div className="p-5 rounded-2xl bg-slate-50 border border-slate-200 space-y-3">
              <div className="text-xs font-mono uppercase text-slate-500 font-bold">
                Product to Search For:
              </div>
              <h2 className="text-lg sm:text-xl font-bold text-slate-900 leading-snug">
                {session.activeScenario.target_product_title}
              </h2>
              {session.activeScenario.target_brand && (
                <div className="text-xs font-mono text-slate-600">
                  Brand:{' '}
                  <strong className="text-slate-900">
                    {session.activeScenario.target_brand}
                  </strong>
                </div>
              )}
            </div>
          ) : (
            <div className="p-6 rounded-2xl bg-slate-50 border border-slate-200 text-center text-xs text-slate-500">
              Loading your assigned product target...
            </div>
          )}

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pt-2">
            <button
              type="button"
              disabled={!session.activeScenario}
              onClick={handleProceedWithScenario}
              className="px-7 py-3.5 rounded-xl bg-primary hover:bg-blue-800 disabled:opacity-50 text-white font-semibold text-sm shadow-sm hover:shadow transition-all flex items-center justify-center gap-2 shrink-0"
            >
              <span>Continue to Search Query</span>
              <ArrowRight size={16} />
            </button>
          </div>
        </div>
      ) : (
        generalCategory ? <ProductSpecificationBuilder
          initialCategory={generalCategory}
          initialSpecification={session.activeScenario?.isDynamic ? session.hiddenTargetConstraints : null}
          onConfirmSpecification={handleConfirmSpecification}
        /> : <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {CATEGORIES.map(cat => <button type="button" key={cat.id} onClick={() => setGeneralCategory(cat.id)}
            className="bg-white p-5 rounded-xl border border-slate-200 hover:border-primary flex flex-col items-center gap-2 font-semibold">
            <CategoryIcon category={cat.id} size={26}/>{cat.name}
          </button>)}
        </div>
      )}

    </div>
  );
}
