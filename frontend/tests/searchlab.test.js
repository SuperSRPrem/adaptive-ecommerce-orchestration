import test from 'node:test';
import { hasResultChoice, hasSystemFeedback, initialResultIndex, nextResultIndex } from '../src/data/resultSequence.js';
import { compactProduct, simpleProductColour, technicalModelNumbers, withoutTechnicalModels } from '../src/data/compactProduct.js';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { MOCK_PRODUCTS, formatINR, getProductsByCategory, getProductById } from '../src/data/mockProducts.js';
import { CATEGORIES, getCategoryById } from '../src/data/categories.js';
import {
  parseQueryConstraints,
  evaluateGeneralSearchCandidates,
  runBaselineSearch,
  runOptimizedSearch,
  runOrchestratedSearch,
  executeThreeWayComparison,
} from '../src/services/searchService.js';
import {
  sessionReducer,
  createInitialSessionState,
  createAssignment,
  ALL_PERMUTATIONS,
  CONDITION_RATING_KEYS,
  assignParticipantTaskType,
  pickRandomSpecificScenario,
  loadSavedState,
  STORAGE_KEY,
} from '../src/hooks/useExperimentSession.js';
import {
  submitFeedbackPayload,
  getDemoFeedbackLog,
  resolveApiBaseUrl,
  PRODUCTION_API_BASE_URL,
  DEVELOPMENT_API_BASE_URL,
  getApiBaseUrl,
  getAdapterStatus,
  getExperimentCsvExportUrl,
  checkBackendHealth,
} from '../src/services/api.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

test('Catalog integrity & duplicate SKU check: all products have unique IDs, unique SKUs, and valid categories', () => {
  assert.ok(MOCK_PRODUCTS.length >= 16, 'Catalog should contain realistic sample items');
  const validCategories = new Set(CATEGORIES.map((c) => c.id));
  const seenIds = new Set();
  const seenSkus = new Set();

  for (const p of MOCK_PRODUCTS) {
    assert.ok(p.id && p.sku && p.name && p.brand, `Missing core identity fields on ${p.id}`);
    assert.ok(!seenIds.has(p.id), `Duplicate product ID detected: ${p.id}`);
    assert.ok(!seenSkus.has(p.sku), `Duplicate product SKU detected: ${p.sku}`);
    seenIds.add(p.id);
    seenSkus.add(p.sku);

    assert.ok(validCategories.has(p.category), `Invalid category ${p.category} on ${p.id}`);
    assert.equal(typeof p.price, 'number', `Price must be numeric on ${p.id}`);
    assert.ok(formatINR(p.price).startsWith('₹'), 'INR formatting must start with ₹');
  }
});

test('Category isolation across all 4 categories: searches never leak products from other categories', async () => {
  for (const catObj of CATEGORIES) {
    const categoryId = catObj.id;
    const target = getProductById(catObj.defaultTargetId);
    const query = catObj.suggestedQueries[0];
    const comparison = await executeThreeWayComparison({
      query,
      category: categoryId,
      targetProduct: target,
      selectedAttributes: catObj.defaultAttributes,
      searchType: 'general',
    });

    for (const condKey of ['baseline', 'optimized', 'orchestrated']) {
      const cond = comparison.byCondition[condKey];
      assert.ok(cond.results.length > 0, `${condKey} should return results for ${categoryId}`);
      for (const item of cond.results) {
        assert.equal(
          item.product.category,
          categoryId,
          `${condKey} in category ${categoryId} returned foreign product: ${item.product.name} (${item.product.category})`
        );
      }
    }
  }
});

test('Constraint parser extracts color, budget, capacity, and handles non-price numeric ranges (e.g., 2-3 people, 5-in-1)', () => {
  const parsed1 = parseQueryConstraints(
    'Samsung double door white frost free 458L under 80000',
    'refrigerator'
  );
  assert.equal(parsed1.parsedColor, 'White');
  assert.ok(parsed1.parsedBrands.includes('Samsung'));
  assert.equal(parsed1.parsedBudget.max, 80000);
  assert.ok(parsed1.constraintCount >= 4);
  assert.equal(parsed1.hasContradictions, false);

  // Regression test for Bug #3: "2-3 people" or "5-in-1" must not block "under ₹80,000" or "within my budget"
  const parsedWithSmallRangeAndUnder = parseQueryConstraints(
    '5-in-1 convertible refrigerator for 2-3 people under ₹78,000',
    'refrigerator'
  );
  assert.ok(parsedWithSmallRangeAndUnder.parsedBudget, 'Budget should be extracted despite 5-in-1 and 2-3 people');
  assert.equal(parsedWithSmallRangeAndUnder.parsedBudget.max, 78000);

  const parsedWithSmallRangeAndGenericBudget = parseQueryConstraints(
    'White fridge for 2-3 members within my budget',
    'refrigerator',
    { minPrice: 15000, maxPrice: 75000 }
  );
  assert.ok(parsedWithSmallRangeAndGenericBudget.parsedBudget, 'Generic budget phrase should resolve when preceded by 2-3 members');
  assert.equal(parsedWithSmallRangeAndGenericBudget.parsedBudget.max, 75000);
});

test('Contradictory constraints are detected in natural-language queries and General Search attributes', () => {
  // 1. Inverted price range in query
  const invertedBudget = parseQueryConstraints(
    'Samsung refrigerator between ₹80,000 and ₹30,000',
    'refrigerator'
  );
  assert.equal(invertedBudget.hasContradictions, true);
  assert.ok(
    invertedBudget.contradictions.some((c) => c.includes('exceeds maximum')),
    'Should flag inverted price range in query'
  );

  // 2. Conflicting door configuration & frost modes
  const conflictingSpecs = parseQueryConstraints(
    'Single door double door refrigerator with frost free direct cool',
    'refrigerator'
  );
  assert.equal(conflictingSpecs.hasContradictions, true);
  assert.ok(conflictingSpecs.contradictions.length >= 2, 'Should flag both door and cooling contradictions');

  // 3. Impossible capacity vs budget (>400L under ₹25,000)
  const impossibleCombo = parseQueryConstraints(
    '458L frost free refrigerator under ₹15,000',
    'refrigerator'
  );
  assert.equal(impossibleCombo.hasContradictions, true);
  assert.ok(
    impossibleCombo.contradictions.some((c) => c.includes('458L capacity')),
    'Should flag 458L under ₹15,000 contradiction'
  );

  // 4. Inverted budget in General Search attribute configuration
  const evalInverted = evaluateGeneralSearchCandidates('refrigerator', {
    minPrice: 60000,
    maxPrice: 20000,
    color: 'White',
    primarySpec: '400 – 500 L',
    brands: ['Samsung'],
  });
  assert.equal(evalInverted.isBudgetInverted, true);
  assert.equal(evalInverted.exactMatches.length, 0);
  assert.ok(
    evalInverted.allEvaluated[0].relaxedConstraints.some((r) => r.includes('Contradictory budget range')),
    'General search should explicitly record contradictory min > max budget'
  );
});

test('Empty queries and unmatched product queries return 0 scores and null targetRank (no fabricated hits)', async () => {
  const target = getProductById('ref-sam-458');

  // Empty / whitespace query
  const emptyComparison = await executeThreeWayComparison({
    query: '   ',
    category: 'refrigerator',
    targetProduct: target,
    selectedAttributes: getCategoryById('refrigerator').defaultAttributes,
    searchType: 'specific',
  });

  for (const condKey of ['baseline', 'optimized', 'orchestrated']) {
    const cond = emptyComparison.byCondition[condKey];
    assert.equal(cond.metrics.targetRank, null, `${condKey} targetRank must be null for empty query`);
    assert.equal(cond.metrics.reciprocalRank, 0, `${condKey} MRR must be 0 for empty query`);
    assert.equal(cond.metrics.attributeMatchRate, 0, `${condKey} attributeMatchRate must be 0 for empty query`);
    for (const r of cond.results) {
      assert.equal(r.score, 0, `${condKey} item score must be 0 for empty query`);
    }
  }

  // Unmatched gibberish / out-of-domain query in Specific Product mode
  const unmatchedComparison = await executeThreeWayComparison({
    query: 'quantum ultrasonic dishwasher toaster xyz999',
    category: 'refrigerator',
    targetProduct: target,
    selectedAttributes: getCategoryById('refrigerator').defaultAttributes,
    searchType: 'specific',
  });

  for (const condKey of ['baseline', 'optimized', 'orchestrated']) {
    const cond = unmatchedComparison.byCondition[condKey];
    assert.equal(cond.metrics.targetRank, null, `${condKey} targetRank must be null when no product matches query`);
    assert.equal(cond.metrics.reciprocalRank, 0, `${condKey} MRR must be 0 when no product matches query`);
    assert.equal(cond.metrics.attributeMatchRate, 0, `${condKey} attributeMatchRate must be 0 when no product matches query`);
    for (const r of cond.results) {
      assert.equal(r.score, 0, `${condKey} item score must be 0 when no product matches query`);
    }
  }
});

test('Whole-word boundary matching prevents false substring matches (e.g., "ai" inside "stainless")', async () => {
  const target = getProductById('ref-sam-458');
  const baseline = await runBaselineSearch({
    query: 'ai',
    category: 'refrigerator',
    targetProduct: target,
  });

  // Only Samsung Bespoke 458L has "AI" as a standalone word ("AI Energy Mode"); stainless steel models must not match "ai"
  const matchedIds = baseline.results.filter((r) => r.score > 0).map((r) => r.product.id);
  assert.deepEqual(matchedIds, ['ref-sam-458'], 'Only ref-sam-458 contains standalone word "AI"');
});

test('No ground-truth target leakage: querying for LG 242L while target is Samsung 458L ranks LG #1 across all pipelines', async () => {
  const targetSamsung = getProductById('ref-sam-458');
  const queryForLG = 'LG 242L shiny steel double door refrigerator under ₹30,000';

  const comparison = await executeThreeWayComparison({
    query: queryForLG,
    category: 'refrigerator',
    targetProduct: targetSamsung,
    selectedAttributes: getCategoryById('refrigerator').defaultAttributes,
    searchType: 'specific',
  });

  for (const condKey of ['baseline', 'optimized', 'orchestrated']) {
    const topProduct = comparison.byCondition[condKey].results[0].product;
    assert.equal(
      topProduct.id,
      'ref-lg-242',
      `${condKey} must rank the queried LG 242L #1 without leaking ground-truth targetProduct (Samsung 458L)`
    );
  }
});

test('General search candidate evaluation flags relaxed constraints when target violates budget', () => {
  const evalResult = evaluateGeneralSearchCandidates('refrigerator', {
    minPrice: 10000,
    maxPrice: 20000,
    color: 'White',
    primarySpec: '200 – 300 L',
    brands: ['Samsung', 'LG'],
    secondarySpec: '3 Star & Above',
    tertiarySpec: 'Small Family (2–3 members)',
  });

  assert.ok(evalResult.exactMatches.length >= 2, 'Should find exact matches in ₹10k-₹20k');
  const bespokeEntry = evalResult.allEvaluated.find((e) => e.product.id === 'ref-sam-458');
  assert.ok(bespokeEntry, 'Bespoke 458L should be evaluated');
  assert.equal(bespokeEntry.isExactMatch, false);
  assert.ok(
    bespokeEntry.relaxedConstraints.some((r) => r.includes('exceeds max budget')),
    'Should explicitly flag budget violation for ₹74,990 refrigerator against ₹20,000 max'
  );
});

test('Three search conditions operate as distinct service interfaces and rank target accurately on realistic query', async () => {
  const target = getProductById('ref-sam-458');
  const query = 'Find me a reliable white refrigerator for a small family within my budget';
  const selectedAttributes = { color: 'White', minPrice: 10000, maxPrice: 80000 };
  const parsedConstraints = parseQueryConstraints(query, 'refrigerator', selectedAttributes);

  const baseline = await runBaselineSearch({ query, category: 'refrigerator', targetProduct: target });
  const optimized = await runOptimizedSearch({
    query,
    category: 'refrigerator',
    targetProduct: target,
    parsedConstraints,
  });
  const orchestrated = await runOrchestratedSearch({
    query,
    category: 'refrigerator',
    targetProduct: target,
    parsedConstraints,
    selectedAttributes,
    searchType: 'general',
  });

  assert.equal(baseline.conditionId, 'baseline');
  assert.equal(optimized.conditionId, 'optimized');
  assert.equal(orchestrated.conditionId, 'orchestrated');
  assert.equal(orchestrated.metrics.targetRank, 1, 'Orchestrated search should rank target #1');
  assert.ok(
    orchestrated.metrics.targetRank <= baseline.metrics.targetRank,
    'Orchestrated search should rank target at least as well as baseline'
  );
});

test('Fixed per-session column blinding covers all 6 permutations, preserves assignment across reloads, and exposes no participant shuffle button', async () => {
  assert.equal(ALL_PERMUTATIONS.length, 6, 'Must define all 6 permutations of the 3 conditions');

  const observedPermutations = new Set();
  for (let i = 0; i < 6; i++) {
    const assignment = createAssignment(true, () => (i + 0.1) / 6);
    assert.equal(assignment.randomized, true);
    const ids = assignment.columns.map((c) => c.conditionId);
    assert.deepEqual([...ids].sort(), ['baseline', 'optimized', 'orchestrated']);
    observedPermutations.add(ids.join(','));
  }
  assert.equal(observedPermutations.size, 6, 'All 6 permutations in ALL_PERMUTATIONS must be reachable');

  // Verify session state preserves the same experimentAssignment across reload without reshuffling
  const sessionStore = new Map();
  globalThis.window = {
    sessionStorage: {
      getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
      setItem: (k, v) => sessionStore.set(k, String(v)),
      removeItem: (k) => sessionStore.delete(k),
    },
    localStorage: {
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
    },
  };

  let state = createInitialSessionState();
  const originalColumns = state.experimentAssignment.columns.map((c) => c.conditionId);
  window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));

  const reloaded = loadSavedState();
  assert.deepEqual(
    reloaded.experimentAssignment.columns.map((c) => c.conditionId),
    originalColumns,
    'experimentAssignment must remain fixed across session reloads'
  );

  // Verify per-system ratings store all 4 required dimensions under both condition_ratings and ratings
  for (const condId of ['baseline', 'optimized', 'orchestrated']) {
    for (const metricKey of CONDITION_RATING_KEYS) {
      state = sessionReducer(state, {
        type: 'UPDATE_CONDITION_RATING',
        payload: { conditionId: condId, metricKey, value: 4 },
      });
      assert.equal(state.feedback.condition_ratings[condId][metricKey], 4);
      assert.equal(state.feedback.ratings[condId][metricKey], 4);
    }
  }

  // Verify ComparisonPage.jsx has no participant-facing Randomize Columns control
  const comparisonSource = fs.readFileSync(
    path.join(__dirname, '../src/pages/ComparisonPage.jsx'),
    'utf8'
  );
  assert.equal(
    comparisonSource.includes('Randomize Columns'),
    false,
    'ComparisonPage.jsx must not render a Randomize Columns button'
  );

  delete globalThis.window;
});

test('Task setup never prefills reference_query and per-system ratings use five labeled options', () => {
  // 1. 50/50 assignment function can produce both specific and general
  assert.equal(assignParticipantTaskType(() => 0.2), 'specific');
  assert.equal(assignParticipantTaskType(() => 0.8), 'general');

  // 2. Specific session starts with empty userQuery, valid activeScenario with target_product_title, and never prefills reference_query
  const specificState = createInitialSessionState({ taskType: 'specific' });
  assert.equal(specificState.searchType, 'specific');
  assert.equal(specificState.userQuery, '', 'Specific task must start with an empty userQuery');
  assert.ok(specificState.activeScenario, 'Specific task must have an activeScenario');
  assert.ok(
    specificState.activeScenario.target_product_title,
    'Specific task activeScenario must include target_product_title'
  );

  const selectedScenarioState = sessionReducer(specificState, {
    type: 'SELECT_SCENARIO',
    payload: {
      id: 'spec_test_1',
      type: 'specific',
      category: 'phone',
      title: 'Specific Phone Target',
      description: 'Find this specific phone',
      target_product_id: 'B0TEST123',
      target_product_title: 'Samsung Galaxy S23 Ultra 5G',
      target_brand: 'Samsung',
      reference_query: 'samsung galaxy s23 ultra 5g phantom black',
    },
  });
  assert.equal(
    selectedScenarioState.userQuery,
    '',
    'Selecting a specific scenario must never prefill reference_query into userQuery'
  );

  // 3. General session uses SET_DYNAMIC_SPECIFICATION to create a general hidden target
  const generalState = createInitialSessionState({ taskType: 'general' });
  assert.equal(generalState.searchType, 'general');
  const afterSpec = sessionReducer(generalState, {
    type: 'SET_DYNAMIC_SPECIFICATION',
    payload: {
      category: 'laptop',
      constraints: { brand: 'Dell', ram_gb: 16, max_price: 85000 },
      title: 'Custom Laptop Target',
      description: 'Participants must retrieve a laptop matching: Brand: Dell · 16GB RAM.',
    },
  });
  assert.equal(afterSpec.searchType, 'general');
  assert.equal(afterSpec.category, 'laptop');
  assert.deepEqual(afterSpec.hiddenTargetConstraints, { brand: 'Dell', ram_gb: 16, max_price: 85000 });
  assert.equal(afterSpec.userQuery, '');

  // Current questionnaire asks the same seven questions separately for all systems.
  const ratingSource = fs.readFileSync(path.join(__dirname, '../src/components/feedback/RatingControl.jsx'), 'utf8');
  assert.ok(ratingSource.includes('If you made a purchase using this system, how likely would you be to use it for another purchase in the future?'));
  assert.ok(ratingSource.includes("'Very unlikely'") && ratingSource.includes("'Very likely'"));
  assert.ok(ratingSource.includes("key: 'perceivedDiversity'") && ratingSource.includes("key: 'purchaseIntention'"));
  const generalScenario = {id: 'study_phone_general_1', search_type: 'general', category: 'phone', target_constraints: {category: 'phone', color: 'black'}, task_title: 'Find a phone', task_requirements: ['Colour: Black']};
  const allocated = sessionReducer(specificState, {type: 'ALLOCATE_STUDY', payload: {scenario: generalScenario, phase: 'pilot', assignment: createAssignment(), consent_at: 'test'}});
  assert.equal(allocated.searchType, 'general');
  assert.equal(allocated.activeScenario, generalScenario);
  assert.deepEqual(allocated.hiddenTargetConstraints, generalScenario.target_constraints);
  assert.equal(allocated.hiddenTargetProductId, null);
  assert.equal(sessionReducer(allocated, {type:"SET_DYNAMIC_SPECIFICATION", payload:{category:"watch"}}), allocated);
  assert.equal(sessionReducer(allocated, {type:"SET_CATEGORY", payload:"watch"}), allocated);
  assert.equal(sessionReducer(allocated, {type:'SET_SEARCH_TYPE',payload:'specific'}).searchType, 'general');

});

test('Session state persistence, cross-category target selection, and full session reset work cleanly', () => {
  // Mock window.sessionStorage and window.localStorage in Node environment
  const sessionStore = new Map();
  const localStore = new Map();
  globalThis.window = {
    sessionStorage: {
      getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
      setItem: (k, v) => sessionStore.set(k, String(v)),
      removeItem: (k) => sessionStore.delete(k),
    },
    localStorage: {
      getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
      setItem: (k, v) => localStore.set(k, String(v)),
      removeItem: (k) => localStore.delete(k),
    },
  };

  let state = createInitialSessionState({ taskType: 'specific' });
  // Start from a known different category so this tests cross-category selection.
  state = sessionReducer(state, { type: 'SELECT_SCENARIO', payload: {
    id: 'test_phone', search_type: 'specific', category: 'phone',
    target_product_id: 'test-phone-id', target_product_title: 'Test phone',
  } });
  // Select a laptop from Specific Product catalog
  const macbook = getProductById('lap-apl-mba15');
  state = sessionReducer(state, {
    type: 'SET_TARGET_PRODUCT',
    payload: { product: macbook, relaxedConstraints: [] },
  });

  assert.equal(state.category, 'laptop', 'Category should update to laptop');
  assert.equal(
    state.selectedAttributes.primarySpec,
    getCategoryById('laptop').defaultAttributes.primarySpec,
    'Selected attributes should sync to laptop defaults when switching category via product selection'
  );

  // Grant consent and verify task type is preserved
  state = sessionReducer(state, { type: 'GRANT_CONSENT' });
  assert.equal(state.searchType, 'specific');

  // Persist to sessionStorage and reload
  window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  const reloaded = loadSavedState();
  assert.equal(reloaded.selectedTargetProduct.id, 'lap-apl-mba15');
  assert.equal(reloaded.category, 'laptop');
  assert.equal(reloaded.searchType, 'specific');

  // Reset session and confirm fresh state
  const resetState = sessionReducer(reloaded, {
    type: 'RESET_SESSION',
    payload: { preserveDefaultId: false },
  });
  assert.ok(['specific', 'general'].includes(resetState.searchType));
  assert.equal(resetState.userQuery, '');
  assert.equal(resetState.searchResults, null);
  assert.notEqual(resetState.sessionId, '#SL-8821');

  delete globalThis.window;
});

test('Feedback submission adapter stores records in localStorage in demo mode without fabricating missing ratings', async () => {
  const localStore = new Map();
  globalThis.window = {
    localStorage: {
      getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
      setItem: (k, v) => localStore.set(k, String(v)),
      removeItem: (k) => localStore.delete(k),
    },
  };

  const response = await submitFeedbackPayload({
    sessionId: '#SL-TEST',
    category: 'refrigerator',
    targetProduct: { id: 'ref-sam-458', sku: 'RF458BESP-WH' },
    userQuery: 'white fridge under 80000',
  });

  assert.ok(response.recordedAt, 'Should include ISO timestamp');
  assert.equal(response.adapterMode, 'demo');
  assert.equal(response.status, 'recorded_locally');

  const log = getDemoFeedbackLog();
  assert.equal(log.length, 1);
  assert.equal(log[0].sessionId, '#SL-TEST');
  assert.equal(log[0].targetProduct.sku, 'RF458BESP-WH');

  delete globalThis.window;
});

test('API base URL resolution uses Render in production, localhost in development, and preserves baseUrl on health checks', async () => {
  assert.equal(
    resolveApiBaseUrl({ PROD: true, MODE: 'production' }),
    PRODUCTION_API_BASE_URL,
    'Production builds without VITE_API_BASE_URL must resolve to the Render production URL'
  );
  assert.equal(
    resolveApiBaseUrl({ PROD: true, VITE_API_BASE_URL: '   ' }),
    PRODUCTION_API_BASE_URL,
    'Blank VITE_API_BASE_URL in production must fall back to Render production URL'
  );
  assert.equal(
    resolveApiBaseUrl({ PROD: false, MODE: 'development' }),
    DEVELOPMENT_API_BASE_URL,
    'Local development without VITE_API_BASE_URL must resolve to http://localhost:8000'
  );
  assert.equal(
    resolveApiBaseUrl({
      PROD: true,
      VITE_API_BASE_URL: 'https://adaptive-ecommerce-orchestration.onrender.com///',
    }),
    'https://adaptive-ecommerce-orchestration.onrender.com',
    'Trailing slashes must be stripped from VITE_API_BASE_URL'
  );

  assert.equal(
    getAdapterStatus().baseUrl,
    getApiBaseUrl(),
    'Adapter status must report the shared resolved API base URL'
  );
  assert.equal(
    getExperimentCsvExportUrl(),
    `${getApiBaseUrl()}/experiments/export.csv`,
    'CSV export endpoint must use the shared resolved API base URL'
  );

  // Verify failed health check preserves getApiBaseUrl() and never resets to localhost
  const originalFetch = globalThis.fetch;
  const requestedUrls = [];
  globalThis.fetch = async (url) => {
    requestedUrls.push(url);
    throw new Error('Simulated network timeout');
  };
  try {
    const health = await checkBackendHealth({ retryOnColdStart: false });
    assert.equal(health.connected, false);
    assert.equal(health.baseUrl, getApiBaseUrl());
    assert.deepEqual(requestedUrls, [`${getApiBaseUrl()}/health`]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('Category defaults and submitted specifications match on first render, reset, and edit', async () => {
  const { SPEC_OPTIONS, getDefaults, buildTarget } = await import('../src/data/specifications.js');
  const expected = {
    laptop: { min_price: 40000, max_price: 80000, min_ram_gb: 16, min_storage_gb: 512, min_screen_size: 15, max_screen_size: 17.5 },
    phone: { min_price: 20000, max_price: 60000, min_ram_gb: 4, min_storage_gb: 64, min_screen_size: 5.5, max_screen_size: 6.7 },
    watch: { min_price: 5000, max_price: 35000, feature: 'gps' },
    refrigerator: { min_price: 25000, max_price: 80000, min_capacity_cu_ft: 3, max_capacity_cu_ft: 4.5 },
  };
  for (const category of Object.keys(expected)) {
    const defaults = getDefaults(category);
    const target = buildTarget(category, defaults);
    assert.deepEqual(target, { category, ...expected[category], color: category === 'phone' ? null : 'black', brand: null });
    assert.deepEqual(buildTarget(category, getDefaults(category, target)), target);
    const cfg = SPEC_OPTIONS[category];
    const unrestricted = buildTarget(category, {
      ...defaults, minPrice: cfg.budget.min, maxPrice: cfg.budget.max,
      minScreen: cfg.screen?.min ?? null, maxScreen: cfg.screen?.max ?? null,
      ram: null, storage: null, color: 'any', brand: 'Any', feature: null, capacity: null,
    });
    assert.deepEqual(unrestricted, { category, color: null, brand: null });
  }
  const small = buildTarget('refrigerator', { ...getDefaults('refrigerator'), capacity: 1.7 });
  assert.equal(small.max_capacity_cu_ft, 2.5);
  assert.equal(small.min_capacity_cu_ft, undefined);
  for (const wrong of ['min_ram_gb', 'min_storage_gb', 'min_screen_size', 'feature']) {
    assert.equal(small[wrong], undefined);
  }
});

test('Changing a query or task clears its ratings and results without changing blinded assignment', () => {
  const state = createInitialSessionState({ taskType: 'general' });
  const original = sessionReducer(state, { type: 'SET_DYNAMIC_SPECIFICATION', payload: { category: 'phone', min_ram_gb: 8 } });
  const withFeedback = {
    ...original, userQuery: 'phone query', searchResults: { query: 'phone query' },
    evaluationMetrics: { baseline: {} }, feedback: { ...original.feedback, overall_satisfaction: 5, preferred_condition: 'baseline' },
  };
  const changed = sessionReducer(withFeedback, { type: 'SET_USER_QUERY', payload: 'another phone query' });
  assert.equal(changed.searchResults, null);
  assert.equal(changed.evaluationMetrics, null);
  assert.equal(changed.feedback.overall_satisfaction, null);
  assert.equal(changed.feedback.preferred_condition, '');
  assert.deepEqual(changed.experimentAssignment, state.experimentAssignment);
  const newTask = sessionReducer(withFeedback, { type: 'SET_DYNAMIC_SPECIFICATION', payload: { category: 'laptop', min_ram_gb: 16 } });
  assert.equal(newTask.searchResults, null);
  assert.equal(newTask.feedback.overall_satisfaction, null);
  assert.equal(newTask.hiddenTargetProductId, null);
  const lateResult = sessionReducer(newTask, {
    type: 'SET_SEARCH_RESULTS', payload: {
      comparisonOutput: { query: 'phone query' },
      taskRecord: { query: 'phone query', scenario_id: original.activeScenario.id },
    },
  });
  assert.equal(lateResult, newTask);
});

test('Initial specific assignment uses the current backend scenario pool upon consent', () => {
  const initial = createInitialSessionState({ taskType: 'specific' });
  const scenario = { id: 'new_case', search_type: 'specific', category: 'phone', target_product_id: 'B01CR1FQMG', target_product_title: 'Apple iPhone 6S' };
  const consented = sessionReducer(initial, { type: 'GRANT_CONSENT', payload: { specificPool: [scenario] } });
  assert.equal(consented.activeScenario.id, scenario.id);
  assert.equal(consented.hiddenTargetProductId, scenario.target_product_id);
  assert.equal(consented.selectedTargetProduct.id, scenario.target_product_id);
  assert.equal(consented.category, scenario.category);
  assert.equal(consented.userQuery, '');
  assert.equal(createInitialSessionState({ taskType: 'general' }).hiddenTargetProductId, null);
});

test('Health uses an uncached GET without a JSON header; POST still sends JSON', async (t) => {
  const { upsertExperimentSession } = await import('../src/services/api.js');
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    requests.push({ url, options });
    return new Response(JSON.stringify({ status: 'ok', products: 1145 }));
  });
  const result = await checkBackendHealth();
  assert.equal(result.connected, true);
  assert.equal(result.products, 1145);
  assert.equal(requests[0].options.method, 'GET');
  assert.equal(requests[0].options.cache, 'no-store');
  assert.equal(requests[0].options.headers['Content-Type'], undefined);
  await upsertExperimentSession({ session_id: 'test-only' });
  assert.equal(requests[1].options.method, 'POST');
  assert.equal(requests[1].options.headers['Content-Type'], 'application/json');
  assert.equal(JSON.parse(requests[1].options.body).session_id, 'test-only');
});

test('Transient HTTP failure retries and recovers; healthy responses do not retry', async (t) => {
  let attempts = 0;
  const retries = [];
  t.mock.method(globalThis, 'fetch', async () => {
    attempts += 1;
    return attempts === 1
      ? new Response('Starting', { status: 503 })
      : new Response(JSON.stringify({ status: 'ok', products: 1145 }));
  });
  const result = await checkBackendHealth({ onRetry: (info) => retries.push(info) });
  assert.equal(result.connected, true);
  assert.equal(attempts, 2);
  assert.deepEqual(retries, [{ attempt: 2, maxAttempts: 3 }]);
});

test('Permanent HTTP failure is not retried and malformed health responses cannot report online', async (t) => {
  const fetchMock = t.mock.method(globalThis, 'fetch', async () =>
    new Response('Not found', { status: 404 })
  );
  const result = await checkBackendHealth();
  assert.equal(result.connected, false);
  assert.equal(result.failureKind, 'http');
  assert.equal(fetchMock.mock.callCount(), 1);
  fetchMock.mock.mockImplementation(async () =>
    new Response(JSON.stringify({ status: 'error', products: 1145 }))
  );
  const invalid = await checkBackendHealth({ retryOnColdStart: false });
  assert.equal(invalid.connected, false);
  assert.equal(invalid.failureKind, 'invalid');
});

test('Network failures stop after three attempts and retain the configured API URL', async (t) => {
  const fetchMock = t.mock.method(globalThis, 'fetch', async () => {
    throw new TypeError('Failed to fetch');
  });
  const retries = [];
  const result = await checkBackendHealth({ onRetry: (info) => retries.push(info.attempt) });
  assert.equal(result.connected, false);
  assert.equal(result.failureKind, 'network');
  assert.equal(result.baseUrl, getApiBaseUrl());
  assert.deepEqual(retries, [2, 3]);
  assert.equal(fetchMock.mock.callCount(), 3);
});

test('Health timeout covers the response body rather than only the response headers', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  let bodyStarted;
  const started = new Promise((resolve) => { bodyStarted = resolve; });
  t.mock.method(globalThis, 'fetch', async (_url, { signal }) => ({
    ok: true,
    status: 200,
    json: () => new Promise((_resolve, reject) => {
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true });
      bodyStarted();
    }),
  }));
  const resultPromise = checkBackendHealth({ retryOnColdStart: false });
  await started;
  t.mock.timers.tick(25000);
  const result = await resultPromise;
  assert.equal(result.connected, false);
  assert.equal(result.failureKind, 'timeout');
});

test('Compact comparison cards use only catalog title details and simplify colour', () => {
  const product = { product_title: 'Apple MacBook Air (13-inch, 8GB RAM, 256GB Storage) - Gold (Renewed)', product_color: 'Space Gray' };
  const original = {...product};
  assert.deepEqual(compactProduct(product), { name: 'Apple MacBook Air', specs: ['8 GB RAM', '256 GB storage', 'Grey'] });
  assert.deepEqual(product, original);
  assert.equal(simpleProductColour('Phantom Black'), 'Black');
  assert.equal(simpleProductColour('White/Silver'), 'White / Silver');
  assert.equal(simpleProductColour('Stainless Steel'), 'Stainless steel');
  assert.deepEqual(compactProduct({product_title: 'Midea compact refrigerator, 3.3 Cubic Feet', product_color: ''}).specs, ['3.3 cu. ft.']);
  assert.deepEqual(compactProduct({product_title: 'A phone without known specifications', product_color: ''}).specs, []);
});

test('Technical model numbers are separated from results and target names', () => {
  const fridge = {category: 'refrigerator', product_brand: 'Magic Chef', product_title: 'Magic Chef MCBR440B2 4.4 Cubic Feet Compact Mini Refrigerator & Freezer with Adjustable Temperature Control, Black', product_color: 'Black'};
  assert.deepEqual(compactProduct(fridge), {name: 'Magic Chef Mini Fridge', specs: ['4.4 cu. ft.', 'Black']});
  assert.deepEqual(technicalModelNumbers(fridge.product_title), ['MCBR440B2']);
  assert.equal(withoutTechnicalModels('Find the Midea WHS-65LB1 mini fridge'), 'Find the Midea mini fridge');
  assert.equal(withoutTechnicalModels('Find the Danby DAR044A4BDD-6 mini fridge'), 'Find the Danby mini fridge');
  assert.equal(withoutTechnicalModels('Find the Samsung Galaxy A51'), 'Find the Samsung Galaxy A51');
  assert.equal(withoutTechnicalModels('Find the Apple MacBook Pro M1 (13-inch)'), 'Find the Apple MacBook Pro M1 (13-inch)');
  assert.equal(withoutTechnicalModels('Find the Lenovo IdeaPad L340 Gaming laptop'), 'Find the Lenovo IdeaPad L340 Gaming laptop');
  assert.deepEqual(compactProduct({category:'refrigerator', product_brand:'Plumiss', product_title:'BCRK17B Compact Refrigerator Energy Star Single Door Mini Fridge with Freezer, 1.7 Cubic Feet, Black', product_color:''}), {name:'Mini Fridge', specs:['1.7 cu. ft.', 'Black']});
});

test('Result sequence keeps randomized order, preserves choices and requires an answer before advancing', () => {
  const columns = ['orchestrated', 'baseline', 'optimized'].map(conditionId => ({
    conditionId, data: { results: [{product_id: conditionId + '-product'}] },
  }));
  const ratings = {};
  assert.equal(initialResultIndex(columns, ratings), 0);
  assert.equal(nextResultIndex(0, columns, ratings), 0);
  const fullRating = Object.fromEntries(CONDITION_RATING_KEYS.map(key => [key, 4]));
  ratings.orchestrated = {selectedProductId: null};
  assert.equal(hasResultChoice(columns[0], ratings), true);
  assert.equal(hasSystemFeedback(columns[0], ratings), false);
  assert.equal(nextResultIndex(0, columns, ratings), 0);
  assert.equal(initialResultIndex(columns, ratings), 0);
  Object.assign(ratings.orchestrated, fullRating, {targetRetrievalOutcome: 'none'});
  assert.equal(hasResultChoice(columns[0], ratings), true);
  assert.equal(nextResultIndex(0, columns, ratings), 1);
  assert.equal(initialResultIndex(columns, ratings), 1);
  ratings.baseline = {selectedProductId: 'not-in-this-system'};
  assert.equal(nextResultIndex(1, columns, ratings), 1);
  ratings.baseline = {...fullRating, selectedProductId: 'baseline-product', targetRetrievalOutcome: 'exact'};
  assert.equal(nextResultIndex(1, columns, ratings), 2);
  ratings.optimized = {...fullRating, selectedProductId: 'optimized-product', targetRetrievalOutcome: 'alternative'};
  ratings.optimized.repeatPurchaseIntention = 6;
  assert.equal(nextResultIndex(2, columns, ratings), 2);
  ratings.optimized.repeatPurchaseIntention = 4;
  assert.equal(nextResultIndex(2, columns, ratings), null);
  assert.equal(initialResultIndex(columns, ratings), 0);
  // Back navigation can revisit choices; a missing earlier choice cannot bypass the study.
  delete ratings.baseline;
  assert.equal(nextResultIndex(2, columns, ratings), 1);
  assert.deepEqual(columns.map(c => c.conditionId), ['orchestrated','baseline','optimized']);
});


test('Phone headings consistently separate model names from listing details', () => {
  const examples = [
    ['Samsung Galaxy A51 Factory Unlocked Cell Phone | 128GB of Storage | Long Lasting Battery | Single SIM | US Version | Black', 'Samsung Galaxy A51', '128 GB storage'],
    ['SAMSUNG Galaxy S21 Ultra G998U 5G | Fully Unlocked Android Smartphone | US Version | 128GB - Phantom Black (Renewed)', 'Samsung Galaxy S21 Ultra 5G', '128 GB storage'],
    ['ASUS ROG Gaming Phone 3-6.59” FHD+ 2340x1080 HDR 144Hz Display - 6000mAh Battery - 512GB Storage', 'ASUS ROG Gaming Phone 3', '512 GB storage'],
    ['Apple iPhone 12 Pro Max, 128GB, Silver - Fully Unlocked (Renewed)', 'Apple iPhone 12 Pro Max', '128 GB storage'],
    ['Ushining 3G Unlocked Flip Phone SOS Big Button T Mobile Flip Phones Unlocked Large Volume', 'Ushining 3G Flip Phone', null],
  ];
  for (const [product_title, name, storage] of examples) {
    const product = {category: 'phone', product_title, product_color: 'Black'};
    assert.deepEqual(compactProduct(product), {name, specs: [...(storage ? [storage] : []), 'Black']});
    assert.equal(product.product_title, product_title);
  }
  assert.deepEqual(compactProduct({category: 'phone', product_title: 'Example phone 128GB or 256GB'}).specs, []);
  assert.deepEqual(compactProduct({category: 'phone', product_title: 'Example phone supports up to 128GB microSD'}).specs, []);
});
