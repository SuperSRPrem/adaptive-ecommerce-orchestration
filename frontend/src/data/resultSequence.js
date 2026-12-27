import { CONDITION_RATING_KEYS } from '../hooks/useExperimentSession.js';

// The server already assigns the randomized order. Never shuffle it in the UI.
export function hasResultChoice(column, ratings) {
  const selected = ratings?.[column.conditionId]?.selectedProductId;
  // An explicit "none" is a valid choice; undefined means not yet answered.
  return selected === null || (selected !== undefined &&
    (column.data?.results || []).some(product => product.product_id === selected));
}

export function hasSystemFeedback(column, ratings) {
  if (!column || !hasResultChoice(column, ratings)) return false;
  const entry = ratings?.[column.conditionId] || {};
  return CONDITION_RATING_KEYS.every(key => Number.isInteger(entry[key]) && entry[key] >= 1 && entry[key] <= 5) &&
    ['exact', 'alternative', 'none'].includes(entry.targetRetrievalOutcome);
}

export function firstUnansweredResult(columns, ratings) {
  return columns.findIndex(column => !hasSystemFeedback(column, ratings));
}

export function initialResultIndex(columns, ratings) {
  const pending = firstUnansweredResult(columns, ratings);
  return pending < 0 ? 0 : pending;
}

export function nextResultIndex(index, columns, ratings) {
  if (!columns[index] || !hasSystemFeedback(columns[index], ratings)) return index;
  if (index < columns.length - 1) return index + 1;
  const pending = firstUnansweredResult(columns, ratings);
  return pending < 0 ? null : pending;
}
